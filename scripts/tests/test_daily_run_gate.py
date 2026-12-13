import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_run_gate as gate

TICK = "Private tennis price moves 2026-12-08T09:45:00Z"


class DailyGate(unittest.TestCase):
    def decide(self, event, marker=None, schedule="", title="", today="2026-12-08", partial=False, clock=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "daily-run.json"
            if marker:
                path.write_text(json.dumps({"date": marker}))
            daily = gate.decide(event, schedule, title, path, today, partial, *([clock] if clock else []))
            written = json.loads(path.read_text())["date"] if path.exists() else None
            return daily, written

    def test_the_0945_tick_does_the_daily_work_when_nothing_has_done_it_today(self):
        self.assertEqual(self.decide("workflow_run", marker="2026-12-07", title=TICK), (True, "2026-12-08"))
        self.assertEqual(self.decide("workflow_run", title=TICK), (True, "2026-12-08"))

    def test_the_late_github_schedule_does_nothing_daily_once_the_tick_has(self):
        self.assertEqual(self.decide("schedule", marker="2026-12-08", schedule="15 8 * * *"), (False, "2026-12-08"))

    def test_the_github_schedule_is_the_backup_when_the_tick_never_came(self):
        self.assertEqual(self.decide("schedule", marker="2026-12-07", schedule="15 8 * * *"), (True, "2026-12-08"))

    def test_the_tick_does_nothing_daily_once_the_schedule_has(self):
        self.assertEqual(self.decide("workflow_run", marker="2026-12-08", title=TICK), (False, "2026-12-08"))

    def test_other_ticks_are_near_kickoff_scans_only(self):
        self.assertEqual(self.decide("workflow_run", marker="2026-12-07", title=TICK.replace("09:45", "11:45")), (False, "2026-12-07"))

    def test_a_run_by_hand_always_does_the_daily_work(self):
        self.assertEqual(self.decide("workflow_dispatch", marker="2026-12-08"), (True, "2026-12-08"))

    def test_a_partial_run_by_hand_does_not_count_as_the_days_daily_work(self):
        self.assertEqual(self.decide("workflow_dispatch", marker="2026-12-07", partial=True), (True, "2026-12-07"))

    def test_yesterdays_schedule_delivered_after_midnight_leaves_today_open(self):
        # 13 Dec: GitHub delivered the 12 Dec 08:15 run at 00:10. Today's settlement must still run later.
        late = dict(schedule="15 8 * * *", today="2026-12-13", clock="00:10")
        self.assertEqual(self.decide("schedule", marker="2026-12-12", **late), (False, "2026-12-12"))
        self.assertEqual(self.decide("workflow_run", marker="2026-12-12", today="2026-12-13",
                                     title=TICK.replace("2026-12-08", "2026-12-13")), (True, "2026-12-13"))

    def test_yesterdays_late_schedule_still_does_yesterdays_work_if_nothing_did(self):
        late = dict(schedule="15 8 * * *", today="2026-12-13", clock="00:10")
        self.assertEqual(self.decide("schedule", marker="2026-12-11", **late), (True, "2026-12-12"))

    def test_a_schedule_after_0815_counts_for_today(self):
        self.assertEqual(self.decide("schedule", marker="2026-12-12", schedule="15 8 * * *", today="2026-12-13", clock="11:30"),
                         (True, "2026-12-13"))


if __name__ == "__main__":
    unittest.main()
