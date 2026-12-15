"""Offline tests of the local Pinnacle quote labels."""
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

    def test_exactly_ten_minutes_is_close(self):
        self.check_saved_label("2026-12-15T14:50:00Z", "close", "close", "10.000000")

    def test_just_over_ten_minutes_is_last_seen(self):
        self.check_saved_label(
            "2026-12-15T14:49:59.999Z", "close", "last_seen_prematch", "10.000017"
        )

    def test_one_second_before_start_is_close(self):
        self.check_saved_label("2026-12-15T14:59:59Z", "close", "close", "0.016667")

    def test_quote_at_start_is_not_close(self):
        self.check_saved_label(
            "2026-12-15T15:00:00Z", "close", "at_or_after_start", "0.000000"
        )

    def test_missing_timestamp_is_unverified(self):
        self.check_saved_label("", "close", "start_unverified", "")

    def test_old_prematch_quote_records_minutes(self):
        self.check_saved_label(
            "2026-12-15T12:26:58.753149+00:00", "close", "last_seen_prematch", "153.020781"
        )

    def test_non_close_mode_is_preserved(self):
        self.check_saved_label(
            "2026-12-15T12:26:58.753149+00:00", "daily", "daily", "153.020781"
        )


if __name__ == "__main__":
    unittest.main()
