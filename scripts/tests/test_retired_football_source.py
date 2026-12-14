"""Enforce the retired supplier policy on the default-branch scheduled jobs."""
import re
import unittest
from pathlib import Path


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
NON_FOOTBALL = {"pinnradar-tennis", "tennis-sharp-feed", "desk-reference-pilot", "supabase-schema-maintenance",
                "tennis-daily-signal-digest", "tennis-props-bet365-refresh", "ops-alert-check"}
HOSTS = "0.0.0.0 fotmob.com www.fotmob.com images.fotmob.com"


class WorkflowSourceTests(unittest.TestCase):
    def test_no_live_legacy_collector_and_football_jobs_block_retired_hosts_first(self):
        for path in WORKFLOWS.glob("*.yml"):
            workflow = path.read_text(encoding="utf-8")
            with self.subTest(workflow=path.name):
                self.assertNotRegex(workflow, r"python[3 ]+[^\n]*(?:fouls-fotmob-definition-agreement|fotmob-fetch-match-detail|refresh-football-count-inputs\.py[^\n]*--refresh)")
                if path.stem in NON_FOOTBALL:
                    continue
                jobs = re.split(r"(?m)^    steps:\s*\n", workflow)[1:]
                self.assertTrue(jobs)
                for job in jobs:
                    first = job.split("      - ", 2)[1]
                    self.assertIn(HOSTS, first)
                    self.assertIn("sudo tee -a /etc/hosts", first)
