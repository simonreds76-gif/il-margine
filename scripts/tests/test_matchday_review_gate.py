"""Exercise daily Matchday admission and preserve the existing review wiring."""
from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import matchday_review_gate as gate

REPO = "owner/repo"
RECEIPT = "matchday-review-start-2026-12-14"
WORKFLOW_PATH = f".github/workflows/{gate.WORKFLOW}"


def at(clock):
    return datetime.fromisoformat(f"2026-12-14T{clock}:00+00:00")


def artifact(run_id=2, *, head_repo=5, expired=False):
    return {
        "name": RECEIPT,
        "expired": expired,
        "workflow_run": {"id": run_id, "head_branch": "main", "repository_id": 5, "head_repository_id": head_repo},
    }


def api(artifacts=(), paths=None, scheduled=()):
    routes = {
        f"artifacts?name={RECEIPT}&per_page=100": {"artifacts": artifacts},
        f"workflows/{gate.WORKFLOW}/runs?branch=main&event=schedule&created=%3E%3D2026-12-14": {
            "workflow_runs": scheduled,
        },
    }
    routes.update({f"runs/{run}": {"path": path} for run, path in (paths or {}).items()})
    prefix = f"/repos/{REPO}/actions/"
    return lambda path: routes[path.removeprefix(prefix)]


class MatchdayReviewGateTests(unittest.TestCase):
    def test_cron_keeps_its_slot_and_fallback_waits_for_a_new_completion(self):
        get = Mock(side_effect=AssertionError("no GitHub call before the fallback window"))
        self.assertEqual(gate.admission(REPO, get, at("10:43"), "workflow_run", 1, at("10:41")), (False, ""))
        self.assertEqual(gate.admission(REPO, api(), at("10:12"), "schedule", 1), (True, RECEIPT))
        self.assertEqual(gate.admission(REPO, api(), at("10:42"), "workflow_run", 1, at("10:42")), (True, RECEIPT))

    def test_automatic_receipt_blocks_either_trigger_and_same_run_retries(self):
        get = api([artifact(1)], {1: WORKFLOW_PATH + "@refs/heads/main"})
        self.assertEqual(gate.admission(REPO, get, at("11:00"), "schedule", 3), (False, ""))
        self.assertEqual(gate.admission(REPO, get, at("11:00"), "workflow_run", 1, at("10:59")), (False, ""))

    def test_fork_unrelated_and_expired_receipts_do_not_block(self):
        get = api([artifact(2, head_repo=6), artifact(3), artifact(4, expired=True)], {3: ".github/workflows/unrelated.yml"})
        self.assertEqual(gate.admission(REPO, get, at("11:01"), "schedule", 1), (True, RECEIPT))

    def test_legacy_scheduled_run_already_started_today(self):
        old = {"id": 2, "display_title": gate.LEGACY_TITLE, "run_started_at": at("10:25").isoformat(),
               "status": "completed", "conclusion": "success"}
        get = api(scheduled=[old])
        self.assertEqual(gate.admission(REPO, get, at("11:00"), "workflow_run", 1, at("10:58")), (False, ""))
        get = api(scheduled=[{**old, "conclusion": "cancelled"}])
        self.assertEqual(gate.admission(REPO, get, at("11:00"), "workflow_run", 1, at("10:58")), (True, RECEIPT))

    def test_manual_preview_still_runs_without_receipt(self):
        get = Mock(side_effect=AssertionError("manual preview does not use the receipt"))
        self.assertEqual(gate.admission(REPO, get, at("09:00"), "workflow_dispatch", 1), (True, ""))

    def test_workflow_only_accepts_main_completions_and_admits_both_jobs(self):
        workflow = (ROOT / WORKFLOW_PATH).read_text(encoding="utf-8")
        trigger, jobs = workflow.split("\njobs:\n")
        self.assertIn("cron: '12 10 * * *'", trigger)
        self.assertIn("types: [completed]", trigger)
        self.assertIn("branches: [main]", trigger)
        self.assertIn("cancel-in-progress: false", trigger)
        gate_job, checks = jobs.split("\n  coaches:\n")
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", gate_job)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", gate_job)
        self.assertLess(gate_job.index("0.0.0.0"), gate_job.index("actions/checkout@"))
        self.assertIn("actions/upload-artifact", gate_job)
        self.assertEqual(checks.count("needs: admission"), 2)
        self.assertEqual(checks.count("needs.admission.outputs.attempt == github.run_attempt"), 2)
        self.assertIn("['schedule', 'workflow_run'].includes(context.eventName)", checks)
        self.assertIn("github.event_name == 'workflow_run' && 'schedule' || github.event_name", checks)


if __name__ == "__main__":
    unittest.main()
