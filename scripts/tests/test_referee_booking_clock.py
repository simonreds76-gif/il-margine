from datetime import datetime
import json
import os
import unittest
from unittest.mock import patch
import referee_booking_clock as clock


class BookingClockTest(unittest.TestCase):
    def run_clock(self, stamp, receipt=None, done=False, runs=(), dispatch=None):
        calls = []
        def github(*args):
            calls.append(args)
            if args[0] == "workflow":
                return ""
            if "/runs?" in args[1]:
                return json.dumps({"total_count": len(runs), "workflow_runs": runs})
            return '{"state":"active"}'
        def private(day, name):
            if name == "delivery.json":
                return receipt
            if name == "report.json":
                return {"day":day,"screenVersion":2}
            self.assertEqual(name, "booking-v2-lookup-recovery.json")
            return {"lookupRecovery":{"done":done}}
        with patch.dict(os.environ, {"GITHUB_REPOSITORY":"example/test","GITHUB_OUTPUT":""}), patch.object(clock,"gh",github), patch.object(clock,"read_object",private):
            result = clock.check(datetime.fromisoformat(stamp),dispatch)
        return result, [a for a in calls if a[0]=="workflow"]

    def test_missed_sunday_dispatches_once_and_checks_before_retry(self):
        stamp = "2026-11-29T09:07:00+00:00"
        marker = "Booking clock 2026-11-29 first"
        self.assertEqual(self.run_clock(stamp), ("missing "+marker, []))
        result, requests = self.run_clock(stamp, dispatch=marker)
        self.assertEqual(result, "requested "+marker)
        self.assertEqual(len(requests), 1)
        self.assertIn("deliver_today=true", requests[0])
        self.assertEqual(self.run_clock(stamp, {"state":"sent"}, dispatch=marker), ("private delivery covered", []))

    def test_london_dst_and_early_or_stale_dispatch(self):
        self.assertEqual(self.run_clock("2027-06-01T07:59:00+00:00")[0], "outside UK recovery window")
        self.assertIn("missing", self.run_clock("2027-06-01T08:07:00+00:00")[0])
        self.assertEqual(self.run_clock("2026-11-29T10:07:00+00:00",dispatch="Booking clock 2026-11-28 first")[1], [])

    def test_missing_followup_but_never_resend_if_recovered(self):
        stamp = "2026-11-29T09:37:00+00:00"
        self.assertIn("followup", self.run_clock(stamp,{"state":"sent"})[0])
        self.assertEqual(self.run_clock(stamp,{"state":"sent"},True), ("private delivery covered", []))

    def test_active_job_ambiguous_delivery_and_bounded_failures(self):
        stamp = "2026-11-29T10:07:00+00:00"
        worker = {"event":"workflow_dispatch","status":"queued","display_title":"Booking clock 2026-11-29 first"}
        self.assertEqual(self.run_clock(stamp,runs=[worker]), ("worker active", []))
        worker["status"] = "completed"
        self.assertEqual(self.run_clock(stamp,runs=[worker,worker]), ("retry limit", []))
        with self.assertRaisesRegex(RuntimeError,"deadline missed"):
            self.run_clock("2026-11-29T12:53:00+00:00", runs=[worker,worker])
        with self.assertRaisesRegex(RuntimeError,"reconciliation"):
            self.run_clock(stamp, {"state":"sending"})
