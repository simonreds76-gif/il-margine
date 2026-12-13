"""The 10-minute Lab workflow can reuse StatsHub's hosted connection."""
import unittest
from pathlib import Path


class StatsHubPrematchWorkflow(unittest.TestCase):
    def test_stats_hub_uses_existing_client_and_secret_in_the_due_job_only(self):
        root = Path(__file__).resolve().parents[2]
        workflow = (root / ".github/workflows/goalscorer-prematch-refresh.yml").read_text(encoding="utf-8")
        gate, refresh = workflow.split("\n  refresh:\n")
        self.assertNotIn("STATSHUB_DAILY_AUTH", gate)
        self.assertIn("needs.due.outputs.due == 'true'", refresh)
        self.assertIn("/scripts/statshub_daily_io.py", refresh)
        self.assertIn("pip install requests cryptography", refresh)
        self.assertIn("STATSHUB_DAILY_AUTH: " + '$' + '{{ secrets.STATSHUB_DAILY_AUTH }}', refresh)
        self.assertIn("SUPABASE_URL: " + '$' + '{{ secrets.NEXT_PUBLIC_SUPABASE_URL }}', refresh)
        self.assertIn("data/goalscorer/statshub-upcoming-lineups.json", refresh)
        self.assertIn('cron: "5,15,25,35,45,55 * * * *"', gate)
