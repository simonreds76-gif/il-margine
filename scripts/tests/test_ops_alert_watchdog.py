from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops_alert_watchdog import check

NOW = datetime(2026, 12, 12, 19, 49, tzinfo=timezone.utc)
REPO = "owner/repo"
RUNS = f"/repos/{REPO}/actions/workflows/ops-alert-check.yml/runs?branch=main&per_page=100"
RECEIPT = "ops-alert-check-outage-17-1"

def run(start, status="completed", conclusion="success", run_id=17):
    return {
        "id": run_id,
        "run_attempt": 1,
        "run_started_at": start,
        "status": status,
        "conclusion": conclusion,
    }


class Watchdog(unittest.TestCase):
    def run_check(self, runs, artifacts=(), send_ok=True):
        get = Mock(side_effect=[{"artifacts": []}, {"workflow_runs": runs}, {"artifacts": artifacts}])
        send = Mock(return_value=send_ok)
        name = check(REPO, get, send, NOW)
        self.assertEqual(get.call_args_list[1].args, (RUNS,))
        return name, send

    def test_at_two_hours_send_once_for_that_outage(self):
        rows = [run("2026-12-12T17:49:00Z")]
        receipt, send = self.run_check(rows)
        self.assertEqual(receipt, RECEIPT)
        send.assert_called_once()
        self.assertIn("Ops Alert Check has not run for 2h 00m", send.call_args.args[0])
        artifact = {"name": RECEIPT, "expired": False,
                    "workflow_run": {"head_branch": "main", "head_repository_id": 5, "repository_id": 5}}
        receipt, send = self.run_check(rows, [artifact])
        self.assertIsNone(receipt)
        send.assert_not_called()

    def test_receipts_from_other_branches_do_not_silence_the_alert(self):
        artifact = {"name": RECEIPT, "expired": False,
                    "workflow_run": {"head_branch": "test", "head_repository_id": 5, "repository_id": 5}}
        receipt, send = self.run_check([run("2026-12-12T04:14:00Z")], [artifact])
        self.assertEqual(receipt, RECEIPT)
        send.assert_called_once()

    def test_active_and_recent_failed_runs_count_as_running(self):
        fresh = [
            run("2026-12-12T17:49:01Z", status="in_progress", conclusion=None),
            run("2026-12-12T17:49:01Z", conclusion="failure"),
        ]
        for row in fresh:
            with self.subTest(row=row):
                receipt, send = self.run_check([row])
                self.assertIsNone(receipt)
                send.assert_not_called()

    def test_queued_cancelled_and_skipped_runs_do_not_mask_gap(self):
        rows = [
            run("2026-12-12T19:48:00Z", status="queued", conclusion=None, run_id=20),
            run("2026-12-12T19:30:00Z", conclusion="cancelled", run_id=19),
            run("2026-12-12T19:00:00Z", conclusion="skipped", run_id=18),
            run("2026-12-12T04:14:00Z"),
        ]
        receipt, send = self.run_check(rows)
        self.assertEqual(receipt, RECEIPT)
        self.assertIn("15h 35m", send.call_args.args[0])

    def test_successful_cooldown_skips_do_not_hide_an_outage(self):
        skipped = run("2026-12-12T19:48:00Z", run_id=20)
        skipped["display_title"] = "Ops Alert Check / workflow_run"
        receipt, send = self.run_check([skipped, run("2026-12-12T04:14:00Z")])
        self.assertEqual(receipt, RECEIPT)
        self.assertIn("15h 35m", send.call_args.args[0])

    def test_new_outage_can_alert_and_failed_send_does_not_create_receipt(self):
        rows = [run("2026-12-12T17:30:00Z", run_id=21)]
        old = [{"name": RECEIPT, "expired": False}]
        receipt, send = self.run_check(rows, old)
        self.assertEqual(receipt, "ops-alert-check-outage-21-1")
        send.assert_called_once()
        receipt, send = self.run_check(rows, old, send_ok=False)
        self.assertIsNone(receipt)
        send.assert_called_once()

    def test_missing_history_and_failed_state_lookup(self):
        receipt, send = self.run_check([])
        self.assertEqual(receipt, "ops-alert-check-outage-no-run")
        self.assertIn("no recorded run", send.call_args.args[0])
        get = Mock(side_effect=[{"artifacts": []}, {"workflow_runs": [run("2026-12-12T04:14:00Z")]}, OSError()])
        send = Mock()
        with self.assertRaises(OSError):
            check(REPO, get, send, NOW)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
