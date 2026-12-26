"""The CLV audit must search for closes from when the signal was generated, not from its fixture date.

Shanghai 2026: strict signals created the evening before a match carried the fixture date in
`date`. The audit joined that date with the signal's clock time, so its search started after
Pinnacle's saved close and all 27 matches came back history_not_found.
"""
import importlib.util
import sys
import types
import unicodedata
import unittest
from datetime import datetime, timezone
from pathlib import Path

for name, attrs in {"signal_storage": {"STRICT_SIGNAL_PATHS": types.SimpleNamespace(archive=Path("x.csv"), live=Path("y.csv"), current=Path("z.csv"))},
                    "player_name_matching": {"fold_name_text": lambda s: unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()}}.items():
    if name not in sys.modules:
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        sys.modules[name] = mod

spec = importlib.util.spec_from_file_location("audit_strict_clv", Path(__file__).resolve().parents[1] / "audit-strict-clv.py")
audit = importlib.util.module_from_spec(spec)
sys.modules["audit_strict_clv"] = audit
spec.loader.exec_module(audit)


def hist(captured, kickoff):
    cap = datetime.fromisoformat(captured).replace(tzinfo=timezone.utc)
    ko = datetime.fromisoformat(kickoff).replace(tzinfo=timezone.utc)
    return audit.HistoryRow(capture_date=captured[:10], captured_at=captured, captured_ts=cap, kickoff_iso=kickoff,
                            kickoff_ts=ko, capture_mode="close", source="supabase", league="ATP",
                            player1_name="Alexander Shevchenko", player2_name="Yoshihito Nishioka",
                            odds1=1.80, odds2=2.05, spread_line=None, spread_odds1=None, spread_odds2=None)


SIGNAL = {"date": "2026-10-05", "generation_date": "2026-10-04", "time_utc": "21:41:55", "match_date": "2026-10-05",
          "player1": "Alexander Shevchenko", "player2": "Yoshihito Nishioka"}


class SignalTime(unittest.TestCase):
    def test_close_after_an_evening_before_signal_is_found(self):
        lookup = audit.build_history_lookup([hist("2026-10-05T08:24:31", "2026-10-05T08:47:00")])
        found, _reversed, reason = audit.match_signal_to_history(dict(SIGNAL), lookup)
        self.assertIsNotNone(found, reason)
        self.assertEqual(found.captured_at, "2026-10-05T08:24:31")

    def test_window_starts_at_generation_time(self):
        start, _end = audit.history_window_for_signal(dict(SIGNAL))
        self.assertEqual(start, datetime(2026, 10, 4, 21, 36, 55, tzinfo=timezone.utc))

    def test_old_rows_without_generation_date_keep_using_date(self):
        row = {k: v for k, v in SIGNAL.items() if k != "generation_date"}
        self.assertEqual(audit.signal_generated_ts(row), datetime(2026, 10, 5, 21, 41, 55, tzinfo=timezone.utc))

    def test_unmatched_report_and_date_filter_use_generation_date(self):
        self.assertEqual(audit.build_unmatched_diagnostic_row(dict(SIGNAL), "x", "", [])["signal_date"], "2026-10-04")
        from datetime import date
        self.assertEqual(audit.filter_signal_cohort([dict(SIGNAL)], date_from=date(2026, 10, 5)), [])

    def test_a_close_from_before_the_signal_is_still_refused(self):
        lookup = audit.build_history_lookup([hist("2026-10-04T20:00:00", "2026-10-05T08:47:00")])
        found, _reversed, _reason = audit.match_signal_to_history(dict(SIGNAL), lookup)
        self.assertIsNone(found)


if __name__ == "__main__":
    unittest.main()
