import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history_timing
import ops_run_alerts


class ProviderRunOutcomeTests(unittest.TestCase):
    def test_mixed_workflow_warning_links_to_provider_step(self):
        now = datetime(2026, 12, 12, 18, 29, tzinfo=timezone.utc)
        run = {
            "id": 49009571193, "workflow": "goalscorer-hot-live.yml", "status": "completed",
            "conclusion": "success", "updated_at": now.isoformat(),
            "html_url": "https://github.com/example/repo/actions/runs/49009571193",
        }
        direct = run["html_url"] + "/job/150745375319#step:19:1"
        note = {"annotation_level": "warning", "step_url": direct, "message": "MoviOdds daily cap reached"}
        messages, _ = ops_run_alerts.find_alerts([run], {run["id"]: [note]}, now, {})
        self.assertEqual(len(messages), 1)
        self.assertIn("Bet365 scorer odds refresh", messages[0])
        self.assertTrue(messages[0].endswith(direct))

    def test_thin_history_with_no_source_error_is_success(self):
        reader = SimpleNamespace(failed=0, calls=0, counted=0, codes={}, decode_failures={})
        report = {"incomplete_books": 7}
        with patch.object(history_timing, "Reader", return_value=reader), patch.object(history_timing, "collect", return_value=report), patch.object(history_timing, "print", create=True) as output:
            self.assertEqual(history_timing.main(), 0)
        self.assertTrue(any("INSUFFICIENT DATA" in str(call) for call in output.call_args_list))

    def test_rate_limit_still_fails_history_probe(self):
        reader = SimpleNamespace(failed=1, calls=1, counted=1, codes={"list": {"429": 1}}, decode_failures={})
        report = {"incomplete_books": 7}
        with patch.object(history_timing, "Reader", return_value=reader), patch.object(history_timing, "collect", return_value=report), patch.object(history_timing, "print", create=True):
            self.assertEqual(history_timing.main(), 1)


    def test_annotation_resolves_the_step_number_from_the_job(self):
        run = {"workflow": "goalscorer-hot-live.yml", "html_url": "https://github.com/test/actions/runs/1"}
        job = {"html_url": run["html_url"] + "/job/2",
               "steps": [{"name": "Refresh Bet365 scorer prices from MoviOdds", "number": 21}]}
        self.assertTrue(ops_run_alerts.annotation_link(run, job, {"message": "MoviOdds refused"}).endswith("#step:21:1"))

    def test_budget_ops_warning_is_attributed_and_once_per_day(self):
        clock = datetime(2026, 12, 12, 19, 0, tzinfo=timezone.utc)
        store = SimpleNamespace(read=lambda key: {"used": 80, "users": {"keeper": 30, "scorer": 50}})
        state = {}
        policy = {"moviodds": SimpleNamespace(daily=100)}
        first = ops_run_alerts.daily_budget_alerts(store, policy, state, clock)
        self.assertEqual(len(first), 1)
        self.assertIn("keeper=30, scorer=50", first[0])
        self.assertEqual(ops_run_alerts.daily_budget_alerts(store, policy, state, clock), [])

    def test_keeper_capture_precedes_research_in_the_scheduled_step(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/football-counts-vnext-shadow.yml"
        block = path.read_text(encoding="utf-8").split("      - name: Capture paired market prices", 1)[1]
        self.assertLess(block.index("scripts/goalkeeper-saves-capture.py"), block.index("scripts/team-shots-scrape-odds.py"))
        self.assertIn("steps.paired.outputs.research_failed", block)
