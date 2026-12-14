"""GitHub's own timer barely fires on this repo (6 scheduled runs on 10 Dec across every workflow), so the repo's jobs
hang off the outside clock: 'Private tennis price moves', dispatched every 15 minutes with the tick in its title.
The golden sync and the ops alerts must run from that clock too, on their own ticks only."""
import unittest
from pathlib import Path

import yaml

FLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CLOCK = "Private tennis price moves"
NEW = ".github/workflows/tennis-sharp-feed.yml"
OLD = ".github/workflows/pinnradar-tennis.yml"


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
            # Until the outside clock calls the new file, runs of the old file still count.
            self.assertIn(f"github.event.workflow_run.path == '{OLD}'", condition)
            self.assertNotIn("workflow_run.name", condition)

    def test_new_scanner_file_is_a_full_copy_and_the_old_one_only_takes_the_outside_clock(self):
        new = yaml.safe_load((FLOWS.parent.parent / NEW).read_text(encoding="utf-8"))
        old = yaml.safe_load((FLOWS.parent.parent / OLD).read_text(encoding="utf-8"))
        new_on, old_on = new.get("on", new.get(True)), old.get("on", old.get(True))
        self.assertEqual(new["name"], CLOCK)
        self.assertEqual(old["name"], CLOCK)
        self.assertTrue(new_on.get("schedule"))
        self.assertIn(NEW, new_on["pull_request"]["paths"])
        self.assertIn("scheduled_slot_utc", new_on["workflow_dispatch"]["inputs"])
        self.assertEqual(set(old_on), {"workflow_dispatch"})
        self.assertEqual(new["jobs"], old["jobs"])


    def test_github_timers_stay_as_a_backup(self):
        for name in ("live-data-to-golden.yml", "ops-run-alerts.yml"):
            on, _ = load(name)
            self.assertTrue(on.get("schedule"))


if __name__ == "__main__":
    unittest.main()
