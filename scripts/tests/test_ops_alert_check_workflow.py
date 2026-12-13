from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


class OpsAlertCheckWorkflow(unittest.TestCase):
    def test_event_sources_match_watchdog_and_cron_and_dispatch_remain(self):
        flow = load("ops-alert-check.yml")
        triggers = flow.get("on", flow.get(True))
        watchdog = load("ops-alert-watchdog.yml")
        watchdog_triggers = watchdog.get("on", watchdog.get(True))
        self.assertEqual(triggers["workflow_run"], watchdog_triggers["workflow_run"])
        self.assertEqual(triggers["schedule"], [{"cron": "15 * * * *"}])
        self.assertIn("workflow_dispatch", triggers)

    def test_whole_run_is_serial_and_only_same_repository_main_completions_are_eligible(self):
        flow = load("ops-alert-check.yml")
        self.assertFalse(flow["concurrency"]["cancel-in-progress"])
        jobs = flow["jobs"]
        guard = jobs["eligibility"]["if"]
        self.assertIn("refs/heads/main", guard)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", guard)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", guard)
        self.assertEqual(jobs["eligibility"]["permissions"]["actions"], "read")
        self.assertNotIn("secrets.", str(jobs["eligibility"]))
        for name in ("alert-check", "identity-review"):
            self.assertEqual(jobs[name]["needs"], "eligibility")
            self.assertIn("needs.eligibility.outputs.proceed == 'true'", jobs[name]["if"])
            self.assertIn("needs.eligibility.outputs.attempt == github.run_attempt", jobs[name]["if"])
        self.assertNotIn("concurrency", jobs["alert-check"])

    def test_only_an_admitted_run_writes_the_lock_receipt(self):
        flow = load("ops-alert-check.yml")
        steps = flow["jobs"]["eligibility"]["steps"]
        receipt = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact"))
        self.assertEqual(receipt["with"]["name"], "ops-alert-check-start")
        self.assertEqual(receipt["if"], "steps.gate.outputs.proceed == 'true'")
        self.assertEqual(receipt["with"]["if-no-files-found"], "error")
