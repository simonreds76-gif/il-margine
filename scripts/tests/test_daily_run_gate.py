import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_run_gate as gate

TICK = "Private tennis price moves 2026-12-08T09:45:00Z"


class DailyGate(unittest.TestCase):
    def decide(self, event, marker=None, schedule="", title="", today="2026-12-08", partial=False):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "daily-run.json"
            if marker:
                path.write_text(json.dumps({"date": marker}))
            daily = gate.decide(event, schedule, title, path, today, partial)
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


if __name__ == "__main__":
    unittest.main()
