"""Every failed job wakes the Claude failure triage task once (15 Dec 2026)."""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
FLOWS = ROOT / ".github" / "workflows"
FILE = "wake-claude-on-failure.yml"


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class WakeClaudeOnFailure(unittest.TestCase):
    def setUp(self):
        self.flow = load(FLOWS / FILE)
        self.on = self.flow.get("on", self.flow.get(True))
        self.job = self.flow["jobs"]["wake"]
        self.text = (FLOWS / FILE).read_text(encoding="utf-8")

    def test_it_listens_to_every_other_workflow(self):
        others = {load(p)["name"] for p in FLOWS.glob("*.y*ml") if p.name != FILE}
        self.assertEqual(set(self.on["workflow_run"]["workflows"]), others)
        self.assertEqual(self.on["workflow_run"]["types"], ["completed"])
        self.assertNotIn(self.flow["name"], self.on["workflow_run"]["workflows"])

    def test_only_failed_runs_outside_pull_requests_wake_it(self):
        guard = self.job["if"]
        self.assertIn("github.event.workflow_run.conclusion == 'failure'", guard)
        self.assertIn("github.event.workflow_run.event != 'pull_request'", guard)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", guard)

    def test_first_step_blocks_the_retired_football_feed(self):
        self.assertIn("fotmob.com", self.job["steps"][0]["run"])

    def test_the_token_is_only_used_as_a_header_and_never_printed(self):
        self.assertIn("anthropic-beta: experimental-cc-routine-2026-04-01", self.text)
        self.assertIn('Authorization: Bearer $ROUTINE_FIRE_TOKEN', self.text)
        self.assertNotIn("set -x", self.text)
        for line in self.text.splitlines():
            if "echo" in line or "printf" in line:
                self.assertNotIn("ROUTINE_FIRE_TOKEN", line)

    def test_least_privilege_and_one_wake_at_a_time(self):
        self.assertEqual(self.flow["permissions"], {"actions": "read", "contents": "read"})
        self.assertFalse(self.flow["concurrency"]["cancel-in-progress"])

    def test_every_pull_request_touching_workflows_checks_this(self):
        verify = (FLOWS / "penalty-evidence-regression.yml").read_text(encoding="utf-8")
        self.assertIn("'.github/workflows/**'", verify)
        self.assertIn("scripts/tests/test_wake_claude_on_failure_workflow.py", verify)
        self.assertIn("-p test_wake_claude_on_failure_workflow.py", verify)

    def test_a_manual_test_job_exists_that_only_fails_on_purpose(self):
        test = load(FLOWS / "wake-triage-test.yml")
        on = test.get("on", test.get(True))
        self.assertEqual(list(on), ["workflow_dispatch"])
        self.assertEqual(test["permissions"], {})
        steps = test["jobs"]["fail"]["steps"]
        self.assertIn("fotmob.com", steps[0]["run"])
        self.assertIn("Deliberate test failure", steps[-1]["run"])
        self.assertIn("exit 1", steps[-1]["run"])

    def test_without_the_secrets_it_skips_quietly(self):
        self.assertIn('if [[ -z "$ROUTINE_FIRE_URL" || -z "$ROUTINE_FIRE_TOKEN" ]]', self.text)


if __name__ == "__main__":
    unittest.main()
