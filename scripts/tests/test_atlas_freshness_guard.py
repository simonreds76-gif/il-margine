"""The weekly Atlas job must fail loudly when Manager Atlas falls behind, or when a scheduled run starts late."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import atlas_freshness_guard as guard  # noqa: E402

FLOW = ROOT / ".github/workflows/football-atlas-weekly.yml"
UTC = timezone.utc


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


class Checkout:
    def __init__(self, clubs, managers):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / "src/data").mkdir(parents=True)
        for name, through in (("football-atlas-release.json", clubs), ("manager-atlas-release.json", managers)):
            (self.root / "src/data" / name).write_text(json.dumps({"version": "v", "through": through}))

    def __enter__(self):
        return self.root

    def __exit__(self, *exc):
        self.folder.cleanup()


class ClockRun(unittest.TestCase):
    def test_a_late_backup_run_is_quiet_when_the_clock_already_refreshed(self):
        late = at("2026-12-23T03:53:00")
        self.assertEqual(len(guard.late_start_alerts("schedule", "35 8 * * 2", late)), 1)
        self.assertEqual(guard.late_start_alerts("schedule", "35 8 * * 2", late, clock_runs="1"), [])
        for unknown in ("", "0", None, "error"):
            self.assertEqual(len(guard.late_start_alerts("schedule", "35 8 * * 2", late, clock_runs=unknown)), 1)


class ManagerLag(unittest.TestCase):
    def test_fourteen_days_behind_is_allowed(self):
        with Checkout("2026-12-14", "2026-11-30") as root:
            self.assertEqual(guard.manager_lag_alerts(root), [])

    def test_fifteen_days_behind_alerts(self):
        with Checkout("2026-12-14", "2026-11-29") as root:
            alerts = guard.manager_lag_alerts(root)
        self.assertEqual(len(alerts), 1)
        self.assertIn("15 days", alerts[0])
        self.assertIn("2026-11-29", alerts[0])
        self.assertIn("2026-12-14", alerts[0])

    def test_todays_frozen_manager_atlas_alerts(self):
        with Checkout("2026-12-14", "2026-11-23") as root:
            self.assertIn("21 days", guard.manager_lag_alerts(root)[0])

    def test_missing_release_is_an_alert_not_a_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            alerts = guard.manager_lag_alerts(Path(folder))
        self.assertEqual(len(alerts), 1)
        self.assertIn("could not be read", alerts[0])


class LateStart(unittest.TestCase):
    CRON = "35 8 * * 2"

    def test_last_due_time_is_the_most_recent_tuesday_slot(self):
        self.assertEqual(guard.last_due(self.CRON, at("2026-12-16T03:53:15")), at("2026-12-15T08:35:00"))
        self.assertEqual(guard.last_due(self.CRON, at("2026-12-15T08:35:00")), at("2026-12-15T08:35:00"))
        self.assertEqual(guard.last_due(self.CRON, at("2026-12-15T08:34:59")), at("2026-12-08T08:35:00"))

    def test_on_time_and_six_hours_late_pass(self):
        for started in ("2026-12-15T08:36:02", "2026-12-15T14:35:00"):
            self.assertEqual(guard.late_start_alerts("schedule", self.CRON, at(started)), [], started)

    def test_more_than_six_hours_late_alerts(self):
        # 16 Dec: the Tuesday 08:35 run was created at 03:53 on Wednesday.
        alerts = guard.late_start_alerts("schedule", self.CRON, at("2026-12-16T03:53:15"))
        self.assertEqual(len(alerts), 1)
        self.assertIn("19.3 hours late", alerts[0])

    def test_manual_runs_are_never_late(self):
        self.assertEqual(guard.late_start_alerts("workflow_dispatch", "", at("2026-12-16T15:25:02")), [])

    def test_unreadable_schedule_on_a_scheduled_run_is_an_alert(self):
        self.assertTrue(guard.late_start_alerts("schedule", "", at("2026-12-16T03:53:15")))
        self.assertTrue(guard.late_start_alerts("schedule", "*/5 * * * *", at("2026-12-16T03:53:15")))


class StatusFile(unittest.TestCase):
    def test_alerts_reach_the_telegram_message_without_hiding_an_earlier_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "publish-status.json"
            path.write_text(json.dumps({"status": "failed", "error": "Weekly update failed: X"}))
            guard.record(path, ["Manager Atlas is 21 days behind"])
            data = json.loads(path.read_text())
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["alerts"], ["Manager Atlas is 21 days behind"])
        self.assertTrue(data["error"].startswith("Weekly update failed: X"))
        self.assertIn("Manager Atlas is 21 days behind", data["error"])

    def test_a_published_run_keeps_its_status_and_gains_an_error_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "publish-status.json"
            path.write_text(json.dumps({"status": "published"}))
            guard.record(path, ["late"])
            data = json.loads(path.read_text())
        self.assertEqual(data["status"], "published")
        self.assertIn("late", data["error"])

    def test_missing_status_file_is_created(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state/publish-status.json"
            guard.record(path, ["late"])
            self.assertEqual(json.loads(path.read_text())["alerts"], ["late"])


class Main(unittest.TestCase):
    def run_main(self, clubs, managers, event="workflow_dispatch", schedule="", created="2026-12-16T15:25:02Z"):
        with Checkout(clubs, managers) as root, tempfile.TemporaryDirectory() as state:
            status = Path(state) / "publish-status.json"
            code = guard.main(["--checkout", str(root), "--status-file", str(status)],
                              env={"EVENT_NAME": event, "EVENT_SCHEDULE": schedule, "RUN_CREATED_AT": created})
            data = json.loads(status.read_text()) if status.exists() else None
        return code, data

    def test_fresh_and_on_time_exits_zero_and_leaves_status_alone(self):
        code, data = self.run_main("2026-12-14", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertIsNone(data)

    def test_lagging_managers_exit_non_zero(self):
        code, data = self.run_main("2026-12-14", "2026-11-23")
        self.assertEqual(code, 1)
        self.assertEqual(len(data["alerts"]), 1)

    def test_both_alerts_are_reported_together(self):
        code, data = self.run_main("2026-12-14", "2026-11-23", "schedule", "35 8 * * 2", "2026-12-16T03:53:15Z")
        self.assertEqual(code, 1)
        self.assertEqual(len(data["alerts"]), 2)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.steps = yaml.safe_load(FLOW.read_text())["jobs"]["refresh"]["steps"]
        self.names = [s.get("name") for s in self.steps]

    def test_guard_runs_after_the_update_and_before_the_telegram_alert(self):
        guard_at = self.names.index("Check Manager Atlas lag and late start")
        self.assertLess(self.names.index("Download, reconcile and update Atlas"), guard_at)
        self.assertLess(guard_at, self.names.index("Telegram failure alert"))
        self.assertLess(guard_at, self.names.index("Retain validation report"))
        step = self.steps[guard_at]
        # Runs after a failed update too, so both problems reach one message; skipped on dry runs.
        self.assertIn("always()", step["if"])
        self.assertIn("inputs.dry_run", step["if"])
        self.assertEqual(step["env"]["EVENT_NAME"], "${{ github.event_name }}")
        self.assertEqual(step["env"]["EVENT_SCHEDULE"], "${{ github.event.schedule }}")
        self.assertIn("atlas_freshness_guard.py", step["run"])
        self.assertIn("publish-status.json", step["run"])

    def test_job_may_read_its_own_start_time(self):
        permissions = yaml.safe_load(FLOW.read_text())["permissions"]
        self.assertEqual(permissions, {"contents": "write", "actions": "read"})
        step = self.steps[self.names.index("Check Manager Atlas lag and late start")]
        self.assertEqual(step["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertIn("RUN_CREATED_AT", step["run"])

    def test_guard_code_comes_from_this_commit(self):
        load = next(s for s in self.steps if s.get("name") == "Load shared football calendar and quota controls")
        self.assertIn("/scripts/atlas_freshness_guard.py", load["with"]["sparse-checkout"])


if __name__ == "__main__":
    unittest.main()
