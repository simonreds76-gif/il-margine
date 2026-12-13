"""The event fallback shares one admitted-refresh cooldown with the backup cron."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab_prematch_gate as gate

REPO = "owner/repo"
ACTIONS = f"/repos/{REPO}/actions"
NOW = datetime(2026, 12, 13, 18, 50, tzinfo=timezone.utc)


def receipt(minute, *, run_id=9, repository=1, branch="main"):
    return {"name": gate.MARKER, "expired": False, "created_at": f"2026-12-13T18:{minute}Z",
            "workflow_run": {"id": run_id, "head_branch": branch, "head_repository_id": repository,
                             "repository_id": 1}}


def api(markers=(), history=(), paths=None):
    def get(url):
        if url == f"{ACTIONS}/artifacts?name={gate.MARKER}&per_page=100":
            return {"artifacts": list(markers)}
        if url == f"{ACTIONS}/workflows/{gate.WORKFLOW_FILE}/runs?branch=main&per_page=100":
            return {"workflow_runs": list(history)}
        run_id = int(url.split("/")[-1])
        return {"path": (paths or {}).get(run_id, f".github/workflows/{gate.WORKFLOW_FILE}")}
    return get


class LabPrematchGate(unittest.TestCase):
    def test_nine_minutes_exactly_admits_both_trigger_types(self):
        for minute, result in [("41:01", False), ("41:00", True), ("40:59", True)]:
            with self.subTest(minute=minute):
                self.assertEqual(gate.may_refresh(REPO, api([receipt(minute)]), NOW, 10)[0], result)

    def test_skipped_and_throttled_runs_are_not_refreshes(self):
        history = [
            {"id": 11, "run_started_at": "2026-12-13T18:48:00Z", "run_attempt": 1,
             "status": "completed", "conclusion": "success", "display_title": gate.GATED_TITLE + "schedule"},
            {"id": 12, "run_started_at": "2026-12-13T18:49:00Z", "run_attempt": 1,
             "status": "completed", "conclusion": "skipped"},
        ]
        self.assertTrue(gate.may_refresh(REPO, api(history=history), NOW, 10)[0])

    def test_old_same_repository_live_refresh_counts_when_rolling_out(self):
        history = [{"id": 11, "run_started_at": "2026-12-13T18:48:00Z", "run_attempt": 1,
                    "status": "completed", "conclusion": "success", "display_title": "Fair Odds Lab Pre-kickoff Line-ups"}]
        self.assertFalse(gate.may_refresh(REPO, api(history=history), NOW, 10)[0])

    def test_current_rerun_receipt_counts_but_other_workflows_and_forks_do_not(self):
        markers = [receipt("49:00", run_id=7, repository=2),
                   receipt("48:00", run_id=8, branch="feature"),
                   receipt("47:00", run_id=9), receipt("46:00", run_id=10)]
        proceed, last = gate.may_refresh(REPO, api(markers, paths={9: ".github/workflows/ops-alert-check.yml"}), NOW, 10)
        self.assertFalse(proceed)
        self.assertEqual(last.run_id, 10)

    def test_workflow_trusts_only_named_main_completions_and_gates_provider_steps(self):
        root = Path(__file__).resolve().parents[2]
        workflow = (root / ".github/workflows/goalscorer-prematch-refresh.yml").read_text(encoding="utf-8")
        trigger, jobs = workflow.split("\njobs:\n")
        due, refresh = jobs.split("\n  refresh:\n")
        self.assertIn('cron: "5,15,25,35,45,55 * * * *"', trigger)
        self.assertIn('types: [completed]', trigger)
        self.assertIn('branches: [main]', trigger)
        self.assertNotIn('- Fair Odds Lab Pre-kickoff Line-ups', trigger)
        self.assertIn("head_repository.full_name == github.repository", due)
        self.assertIn("vars.FAIR_ODDS_LAB_PREMATCH_ENABLED == '1'", due)
        self.assertIn("needs.due.outputs.due == 'true'", refresh)
        self.assertIn("if: steps.admission.outputs.proceed == 'true'", refresh)
        self.assertLess(refresh.index("actions/upload-artifact"), refresh.index("run: python scripts/goalscorer_prematch.py"))
