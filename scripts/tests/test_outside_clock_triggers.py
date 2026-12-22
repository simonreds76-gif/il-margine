"""GitHub's own timer barely fires on this repo (6 scheduled runs on 10 Dec across every workflow), so the repo's jobs
hang off the outside clock: 'Private tennis price moves', dispatched every 15 minutes with the tick in its title.
The golden sync and the ops alerts must run from that clock too, on their own ticks only."""
import unittest
from pathlib import Path

import yaml

FLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CLOCK = "Private tennis price moves"
NEW = ".github/workflows/tennis-sharp-feed.yml"
PROVIDER = "pinn" + "radar"  # split so the provider is not named in the repo
OLD = f".github/workflows/{PROVIDER}-tennis.yml"


def load(name):
    flow = yaml.safe_load((FLOWS / name).read_text(encoding="utf-8"))
    return flow.get("on", flow.get(True)), flow["jobs"]


def ticks(condition, minute, every):
    return [f"T{h:02d}:{minute}:00Z" for h in range(0, 24, every) if f"'T{h:02d}:{minute}:00Z'" in condition]


class OutsideClock(unittest.TestCase):
    def test_golden_sync_runs_every_three_hours_from_the_clock_and_after_atlas_runs(self):
        on, jobs = load("live-data-to-golden.yml")
        self.assertIn(CLOCK, on["workflow_run"]["workflows"])
        self.assertIn("Football Atlas Weekly Pinnacle", on["workflow_run"]["workflows"])
        condition = jobs["sync"]["if"]
        self.assertEqual(ticks(condition, "15", 3), [f"T{h:02d}:15:00Z" for h in range(0, 24, 3)])
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", condition)
        self.assertIn("github.event.workflow_run.conclusion != 'cancelled'", condition)
        self.assertNotIn("'T01:15:00Z'", condition)

    def test_ops_alerts_run_every_two_hours_from_the_clock_and_after_watched_jobs(self):
        on, jobs = load("ops-run-alerts.yml")
        self.assertIn(CLOCK, on["workflow_run"]["workflows"])
        for watched in ("Goalscorer Hot Live Poll", "Prop price history"):
            self.assertIn(watched, on["workflow_run"]["workflows"])
        condition = jobs["alerts"]["if"]
        self.assertEqual(ticks(condition, "45", 2), [f"T{h:02d}:45:00Z" for h in range(0, 24, 2)])
        self.assertIn("github.event.workflow_run.conclusion != 'skipped'", condition)
        self.assertNotIn("'T01:45:00Z'", condition)

    def test_clock_is_identified_by_file_path_not_run_name(self):
        """workflow_run.name is the run name ('Drop Shot Desk clock <tick>'), so names cannot identify the clock."""
        for name, job in (("live-data-to-golden.yml", "sync"), ("ops-run-alerts.yml", "alerts")):
            _, jobs = load(name)
            condition = jobs[job]["if"]
            self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
            self.assertNotIn(OLD, condition)
            self.assertNotIn("workflow_run.name", condition)

    def test_scanner_runs_from_one_file_that_does_not_name_the_provider(self):
        self.assertFalse((FLOWS.parent.parent / OLD).exists())
        flow = yaml.safe_load((FLOWS.parent.parent / NEW).read_text(encoding="utf-8"))
        on = flow.get("on", flow.get(True))
        self.assertEqual(flow["name"], CLOCK)
        self.assertTrue(on.get("schedule"))
        self.assertIn("scheduled_slot_utc", on["workflow_dispatch"]["inputs"])
        self.assertNotIn(PROVIDER, (FLOWS.parent.parent / NEW).read_text(encoding="utf-8").lower())


    def test_pinnacle_history_runs_twice_an_hour_from_the_clock(self):
        """22 Dec: the */30 timer started about 5 runs a day, and the PC that also captures is off overnight UK,
        when Australian and Asian events are played."""
        on, jobs = load("pinnacle-capture-history.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        condition = jobs["capture"]["if"]
        self.assertIn("github.ref == 'refs/heads/main'", condition)
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", condition)
        for minute, runs in (("00", False), ("15", True), ("30", False), ("45", True)):
            self.assertEqual(f"':{minute}:00Z'" in condition, runs)

    def test_pinnacle_history_shares_a_tick_with_every_soft_book_slot(self):
        """Soft-book captures at 08:15, 14:15 and 20:15 UK and Pinnacle must be close in time to be compared.
        The UK is a whole hour from UTC all year, so the :15 tick matches both."""
        on, jobs = load("tennis-softbook-capture.yml")
        self.assertIn(CLOCK, on["workflow_run"]["workflows"])
        self.assertEqual(on["schedule"][0]["cron"].split()[0], "15")
        self.assertIn("':15:00Z'", load("pinnacle-capture-history.yml")[1]["capture"]["if"])

    def test_github_timers_stay_as_a_backup(self):
        for name in ("live-data-to-golden.yml", "ops-run-alerts.yml", "pinnacle-capture-history.yml"):
            on, _ = load(name)
            self.assertTrue(on.get("schedule"))


if __name__ == "__main__":
    unittest.main()
