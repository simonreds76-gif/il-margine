from datetime import datetime
import json
import os
import unittest
from unittest.mock import patch
import referee_booking_clock as clock


class BookingClockTest(unittest.TestCase):
    """The morning StatsHub model capture (this workflow) is re-run by the hosted clock if it did not finish."""

    def run_clock(self, stamp, report=None, runs=(), dispatch=None):
        calls = []
        def github(*args):
            calls.append(args)
            if args[0] == "workflow":
                return ""
            if "/runs?" in args[1]:
                return json.dumps({"total_count": len(runs), "workflow_runs": runs})
            return '{"state":"active"}'
        def private(path):
            self.assertRegex(path, r"^model-capture/v1/\d{4}-\d\d-\d\d/report.json$")
            return report
        with patch.dict(os.environ, {"GITHUB_REPOSITORY":"example/test","GITHUB_OUTPUT":""}), patch.object(clock,"gh",github), patch.object(clock,"read_object",private):
            result = clock.check(datetime.fromisoformat(stamp),dispatch)
        return result, [a for a in calls if a[0]=="workflow"]

    def test_a_missed_capture_is_dispatched_once_and_a_finished_one_is_left_alone(self):
        stamp = "2026-11-29T09:37:00+00:00"
        marker = "Booking clock 2026-11-29 capture"
        self.assertEqual(self.run_clock(stamp), ("missing "+marker, []))
        result, requests = self.run_clock(stamp, dispatch=marker)
        self.assertEqual(result, "requested "+marker)
        self.assertIn("deliver_today=true", requests[0])
        done = {"day":"2026-11-29","done":True}
        self.assertEqual(self.run_clock(stamp, done, dispatch=marker), ("model capture covered", []))
        self.assertIn("missing", self.run_clock(stamp, dict(done, day="2026-11-28"))[0])

    def test_london_dst_and_early_or_stale_dispatch(self):
        self.assertEqual(self.run_clock("2027-06-01T07:59:00+00:00")[0], "outside UK recovery window")
        self.assertIn("missing", self.run_clock("2027-06-01T08:37:00+00:00")[0])
        self.assertEqual(self.run_clock("2026-11-29T09:12:00+00:00")[0], "first run still due")
        self.assertEqual(self.run_clock("2026-11-29T10:07:00+00:00",dispatch="Booking clock 2026-11-28 capture")[1], [])

    def test_active_job_and_bounded_retries(self):
        stamp = "2026-11-29T10:07:00+00:00"
        worker = {"event":"workflow_dispatch","status":"queued","display_title":"Booking clock 2026-11-29 capture"}
        self.assertEqual(self.run_clock(stamp,runs=[worker]), ("worker active", []))
        worker["status"] = "completed"
        self.assertEqual(self.run_clock(stamp,runs=[worker,worker]), ("retry limit", []))
        with self.assertRaisesRegex(RuntimeError,"deadline missed"):
            self.run_clock("2026-11-29T12:53:00+00:00", runs=[worker,worker])


if __name__ == "__main__":
    unittest.main()
