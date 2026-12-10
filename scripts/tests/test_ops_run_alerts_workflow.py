"""The ops run alerts job: follows the watched jobs, keeps its memory in the cache, reads only."""
import unittest
from pathlib import Path

import yaml

FLOW = Path(__file__).resolve().parents[2] / ".github/workflows/ops-run-alerts.yml"


class Workflow(unittest.TestCase):
    def setUp(self):
        self.flow = yaml.safe_load(FLOW.read_text())
        self.on = self.flow.get("on", self.flow.get(True))
        self.steps = self.flow["jobs"]["alerts"]["steps"]

    def test_it_follows_the_watched_jobs_and_has_a_backup_timer(self):
        self.assertEqual(sorted(self.on["workflow_run"]["workflows"]), ["Goalscorer Hot Live Poll", "Private tennis price moves", "Prop price history"])
        self.assertTrue(self.on["schedule"])

    def test_it_can_only_read(self):
        self.assertEqual(self.flow["permissions"], {"actions": "read", "checks": "read", "contents": "read"})

    def test_skipped_runs_do_not_start_it(self):
        self.assertIn("skipped", self.flow["jobs"]["alerts"]["if"])

    def test_its_memory_is_saved_as_an_artifact_not_the_cache(self):
        uses = [s.get("uses", "") for s in self.steps]
        self.assertFalse(any(u.startswith("actions/cache") for u in uses))
        save = next(s for s in self.steps if s.get("uses", "").startswith("actions/upload-artifact"))
        self.assertEqual(save["with"]["name"], "ops-run-alerts-state")
        self.assertEqual(save["if"], "always()")
        run = next(s for s in self.steps if "ops_run_alerts.py" in s.get("run", ""))
        self.assertEqual(run["env"]["OPS_ALERT_TELEGRAM_CHAT_ID"], "${{ secrets.OPS_ALERT_TELEGRAM_CHAT_ID }}")


if __name__ == "__main__":
    unittest.main()
