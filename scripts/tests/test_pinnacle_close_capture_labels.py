"""Offline tests of minutes_before_start in the local Pinnacle history."""
import csv
import importlib.util
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch


class LocalCloseLabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = Path(__file__).resolve().parents[1] / "pinnacle-capture-history.py"
        spec = importlib.util.spec_from_file_location("pinnacle_capture_history", script)
        assert spec and spec.loader
        cls.capture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.capture)

    def check_saved_label(self, polled, incoming_mode, expected, minutes):
        row = {
            "captured_at": polled,
            "kickoff_iso": "2026-12-15T15:00:00Z",
            "capture_mode": incoming_mode,
            "player1_name": "Example Player",
        }
        before = row.copy()
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(self.capture, "DATA_DIR", Path(folder)):
                path = self.capture.save_local_csv(
                    [row], datetime(2026, 12, 15, tzinfo=timezone.utc)
                )
            with path.open(encoding="utf-8", newline="") as stream:
                [saved] = list(csv.DictReader(stream))
        self.assertEqual(saved["capture_mode"], expected)
        self.assertEqual(saved["minutes_before_start"], minutes)
        self.assertEqual(saved["player1_name"], "Example Player")
        self.assertEqual(row, before)  # Remote uploader input is unchanged.

    # The capture tag is never renamed here: every 30-minute run tags all its rows the same way,
    # so a fixed cut-off would drop real closes. Readers judge the close by minutes_before_start
    # (audit-strict-clv.py --max-close-lag-minutes, score-tennis-spread-history.py close_gap_hours).
    def test_quote_ten_minutes_before_keeps_tag(self):
        self.check_saved_label("2026-12-15T14:50:00Z", "close", "close", "10.000000")

    def test_quote_twenty_five_minutes_before_keeps_tag(self):
        self.check_saved_label("2026-12-15T14:35:00Z", "close", "close", "25.000000")

    def test_old_prematch_quote_keeps_tag_and_records_minutes(self):
        self.check_saved_label(
            "2026-12-15T12:26:58.753149+00:00", "close", "close", "153.020781"
        )

    def test_quote_at_start_records_zero(self):
        self.check_saved_label("2026-12-15T15:00:00Z", "close", "close", "0.000000")

    def test_quote_after_start_records_negative(self):
        self.check_saved_label("2026-12-15T15:05:00Z", "close", "close", "-5.000000")

    def test_missing_timestamp_leaves_minutes_blank(self):
        self.check_saved_label("", "close", "close", "")

    def test_naive_timestamp_leaves_minutes_blank(self):
        self.check_saved_label("2026-12-15T14:50:00", "close", "close", "")

    def test_non_close_mode_is_preserved(self):
        self.check_saved_label(
            "2026-12-15T12:26:58.753149+00:00", "daily", "daily", "153.020781"
        )


if __name__ == "__main__":
    unittest.main()
