import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history_reservations as reservations


class Reservation(unittest.TestCase):
    def test_no_metadata_lookup_on_other_days(self):
        for day in (12, 14):
            with patch("history_reservations.datetime") as clock, patch("requests.get") as get:
                clock.now.return_value = datetime(2026, 12, day, tzinfo=timezone.utc)
                reservations.main()
                get.assert_not_called()

    def test_current_dispatch_excluded_previous_dispatch_charged_once(self):
        first = dict(id=1, status="completed", run_started_at="2026-12-13T00:01:00Z")
        current = dict(id=2, status="in_progress", run_started_at="2026-12-13T01:01:00Z")
        result = reservations.select({"total_count": 2, "workflow_runs": [current, first]}, 2)
        self.assertEqual(result, {"earlier": [first["run_started_at"]], "current": current["run_started_at"]})

    def test_fail_closed_on_missing_current_or_truncated_listing(self):
        for n in (0, 3):
            with self.assertRaises(ValueError):
                reservations.select({"total_count": n, "workflow_runs": []}, 1)
