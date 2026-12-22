import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop_clock as clock
import odds_drop_worker as w


def uk(hour, minute=0, month=12):
    return datetime(2026, month, 21, hour, minute, tzinfo=w.UK).timestamp()


class ClockTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.queue.return_value = []
        self.api.last_scan.return_value = uk(11, 49)

    def test_stale_empty_recovers_once_and_alerts(self):
        clock.tick(self.api, uk(12))
        self.api.dispatch.assert_called_once_with()
        self.api.alert.assert_called_once_with()

    def test_healthy_restart_or_queue_one(self):
        for states in [[], ["in_progress"]]:
            self.api.reset_mock()
            self.api.last_scan.return_value = uk(11, 50)
            self.api.queue.return_value = states
            clock.tick(self.api, uk(12))
            self.api.dispatch.assert_called_once_with()
            self.api.alert.assert_not_called()

    def test_any_successor_blocks_dispatch_even_if_it_appears_late(self):
        for state in [
            "pending",
            "queued",
            "requested",
            "waiting",
            "unknown",
            "in_progress",
        ]:
            self.api.queue.side_effect = [["in_progress"], ["in_progress", state]]
            clock.tick(self.api, uk(12))
        self.api.dispatch.assert_not_called()
        self.api.alert.assert_not_called()

    def test_lone_pending_and_final_worker(self):
        for state in ["pending", "queued", "requested", "waiting"]:
            self.api.queue.return_value = [state]
            clock.tick(self.api, uk(12))
        self.api.queue.return_value = ["in_progress"]
        clock.tick(self.api, uk(22, 50))
        self.api.dispatch.assert_not_called()

    def test_uk_boundaries(self):
        for month in (6, 12):
            self.api.reset_mock()
            for h, m in [(6, 39), (3, 30), (4, 0)]:
                clock.tick(self.api, uk(h, m, month))
            self.api.queue.assert_not_called()
            clock.tick(self.api, uk(6, 46, month))
            self.api.dispatch.assert_called_once_with()
            self.api.alert.assert_not_called()

    def test_night_window_starts_a_basketball_worker_without_a_false_alarm(self):
        # The day worker stopped at 23:00, so the last scan is a few minutes old.
        self.api.last_scan.return_value = uk(22, 58)
        for h, m in [(23, 2), (0, 1)]:
            self.api.reset_mock()
            clock.tick(self.api, uk(h, m))
            self.api.dispatch.assert_called_once_with()
        self.api.alert.assert_not_called()
        # Twenty minutes into the night with nothing running is a real gap.
        self.api.reset_mock()
        self.api.last_scan.return_value = uk(22, 58)
        clock.tick(self.api, uk(23, 17))
        self.api.alert.assert_called_once_with()

    def test_storage_failure_cannot_block_recovery(self):
        self.api.last_scan.side_effect = RuntimeError()
        clock.tick(self.api, uk(12))
        self.api.dispatch.assert_called_once_with()
        self.api.alert.assert_called_once_with()

    def test_gate_never_counts_itself_or_pr_tests(self):
        api = clock.Github()
        with patch.object(
            api,
            "request",
            return_value={
                "workflow_runs": [
                    {"status": "completed"},
                    {"status": "pending"},
                    {"status": "in_progress"},
                ]
            },
        ) as get:
            self.assertEqual(["pending", "in_progress"], api.queue())
            self.assertEqual(
                "workflow_dispatch", get.call_args.kwargs["params"]["event"]
            )
            self.assertEqual("main", get.call_args.kwargs["params"]["branch"])
            self.assertTrue(get.call_args.kwargs["params"]["created"].startswith(">="))

    def test_gate_reads_a_bounded_number_of_pages(self):
        api = clock.Github()
        full = {"workflow_runs": [{"status": "completed"}] * 100}
        with patch.object(api, "request", return_value=full) as get:
            self.assertEqual([], api.queue())
            self.assertEqual(3, get.call_count)

    def test_worker_deadline(self):
        self.assertEqual(uk(15, 30), w.deadline(uk(10)))
        self.assertEqual(uk(23), w.deadline(uk(20)))
