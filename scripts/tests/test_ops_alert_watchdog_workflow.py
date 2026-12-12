"""Check the watchdog's independent trigger and receipt wiring."""
from pathlib import Path
import unittest

import yaml

FLOW = Path(__file__).resolve().parents[2] / ".github/workflows/ops-alert-watchdog.yml"


class Workflow(unittest.TestCase):
    def setUp(self):
        self.flow = yaml.safe_load(FLOW.read_text(encoding="utf-8"))
        self.on = self.flow.get("on", self.flow.get(True))

    def test_watchdog_follows_frequent_main_workflows_without_a_new_cron(self):
        names = set(self.on["workflow_run"]["workflows"])
        self.assertNotIn("schedule", self.on)
        self.assertEqual(self.on["workflow_run"]["branches"], ["main"])
        self.assertTrue({"Fair Odds Lab Pre-kickoff Line-ups", "Football book prices",
                         "Pinnacle Capture History", "Live data to golden"} <= names)
        watchdog = self.flow["jobs"]["ops-alert-watchdog"]
        self.assertIn("refs/heads/main", watchdog["if"])
        self.assertIn("github.event.workflow_run.head_repository.full_name", watchdog["if"])
        self.assertIn("github.event.workflow_run.head_branch", watchdog["if"])
        steps = watchdog["steps"]
        send = next(s for s in steps if "ops_alert_watchdog.py" in s.get("run", ""))
        self.assertEqual(send["env"]["OPS_ALERT_TELEGRAM_CHAT_ID"], "${{ secrets.OPS_ALERT_TELEGRAM_CHAT_ID }}")
        save = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact"))
        self.assertIn("steps.check.outputs.receipt", save["if"])
