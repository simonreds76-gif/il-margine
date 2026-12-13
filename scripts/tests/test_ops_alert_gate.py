from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops_alert_gate import MIN_GAP, eligible, last_alert_start

REPO = "owner/repo"
ACTIONS = f"/repos/{REPO}/actions"
HISTORY = f"{ACTIONS}/workflows/ops-alert-check.yml/runs?branch=main&per_page=100"
MARKERS = f"{ACTIONS}/artifacts?name=ops-alert-check-start&per_page=100"
CHECK_PATH = ".github/workflows/ops-alert-check.yml"
NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def run(hour, *, run_id=17, title="Ops Alert Check", status="completed", conclusion="success"):
    return {"id": run_id, "run_started_at": f"2026-12-13T{hour}Z", "run_attempt": 1,
            "status": status, "conclusion": conclusion, "display_title": title}


def marker(hour, *, run_id=18, expired=False, branch="main", head_repo=5):
    return {"name": "ops-alert-check-start", "expired": expired, "created_at": f"2026-12-13T{hour}Z",
            "workflow_run": {"id": run_id, "head_branch": branch, "repository_id": 5,
                             "head_repository_id": head_repo}}


def read(markers=(), runs=(), source_paths=None):
    def get(path):
        if path == MARKERS:
            return {"artifacts": list(markers)}
        if path == HISTORY:
            return {"workflow_runs": list(runs)}
        run_id = int(path.split("/")[-1])
        return {"path": (source_paths or {}).get(run_id, CHECK_PATH)}
    return get


class Cooldown(unittest.TestCase):
    def test_fifty_minute_boundary_applies_to_each_admission(self):
        for start, allowed in [("11:10:01", False), ("11:10:00", True), ("11:09:59", True)]:
            with self.subTest(start=start):
                self.assertEqual(eligible(last_alert_start(REPO, read([marker(start)])), NOW), allowed)
        self.assertEqual(MIN_GAP.total_seconds(), 3000)
        self.assertTrue(eligible(last_alert_start(REPO, read()), NOW))

    def test_existing_manual_or_scheduled_check_counts_during_rollout(self):
        start = last_alert_start(REPO, read(runs=[run("11:20:00", conclusion="failure")]))
        self.assertFalse(eligible(start, NOW))
        self.assertEqual(start.run_id, 17)

    def test_throttled_runs_do_not_advance_the_cooldown(self):
        skipped = run("11:59:00", title="Ops Alert Check / workflow_run", run_id=19)
        for markers in ([], [marker("11:05:00")]):
            start = last_alert_start(REPO, read(markers, [skipped, run("11:04:00")]))
            self.assertTrue(eligible(start, NOW))

    def test_marker_requires_own_workflow_on_main_in_same_repository(self):
        rows = [
            marker("11:59:00", run_id=22, branch="feature"),
            marker("11:57:00", run_id=21, head_repo=99),
            marker("11:56:00", run_id=20, expired=True),
            marker("11:55:00", run_id=19),
            marker("11:05:00"),
        ]
        found = last_alert_start(REPO, read(rows, source_paths={19: ".github/workflows/other.yml"}))
        self.assertEqual(found.run_id, 18)

    def test_restore_error_never_reads_as_no_history(self):
        def unavailable(_path):
            raise OSError("GitHub API unavailable")
        with self.assertRaises(OSError):
            last_alert_start(REPO, unavailable)

    def test_current_eligible_run_is_not_counted_as_its_legacy_predecessor(self):
        start = last_alert_start(REPO, read(runs=[run("11:59:00", status="in_progress"), run("11:00:00", run_id=16)]), current_run=17)
        self.assertEqual(start.run_id, 16)

    def test_full_rerun_respects_its_previous_attempt_marker(self):
        start = last_alert_start(REPO, read([marker("11:30:00")]), current_run=18)
        self.assertFalse(eligible(start, NOW))
