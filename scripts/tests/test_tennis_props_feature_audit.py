from __future__ import annotations

import csv
import runpy
import tempfile
import unittest
from datetime import date
from pathlib import Path

AUDIT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tennis-props-feature-audit.py"))


class FeatureAuditTests(unittest.TestCase):
    def test_lagged_features_use_only_prior_day_same_surface(self):
        valid = {
            "player_id": "1", "surface": "Hard", "played": date(2026, 9, 3), "valid": True,
            "service_points": 50, "return_points": 60, "bp_faced": 4, "bp_saved": 3,
            "bp_created": 6, "opponent_bp_saved": 4, "double_faults": 2, "second_serve_attempts": 20,
        }
        history = [valid, dict(valid, played=date(2026, 9, 5)), dict(valid, played=date(2026, 9, 6)),
                   dict(valid, surface="Clay"), dict(valid, player_id="2")]
        result = AUDIT["summarize"](history, "1", "Hard", date(2026, 9, 5), 90)
        self.assertEqual(result["valid_matches"], 1)
        self.assertEqual(result["bp_created_per_100_return_points"], 10)
        self.assertEqual(result["bp_faced_per_100_service_points"], 8)
        self.assertEqual(result["bp_saved_rate"], .75)
        self.assertEqual(result["df_per_second_serve_attempt"], .1)
        self.assertEqual(result["days_since_valid_stats"], 2)

    def test_zero_opportunities_are_not_missing_and_have_no_conversion_estimate(self):
        row = {"player_id": "1", "surface": "Hard", "played": date(2026, 9, 3), "valid": True,
               "service_points": 50, "return_points": 60, "bp_faced": 0, "bp_saved": 0,
               "bp_created": 0, "opponent_bp_saved": 0}
        result = AUDIT["summarize"]([row], "1", "Hard", date(2026, 9, 5), 90)
        self.assertEqual(result["bp_created_per_100_return_points"], 0)
        self.assertEqual(result["bp_conversion_rate"], "")
        self.assertEqual(result["bp_saved_rate"], "")

    @staticmethod
    def write(path, data):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)

    def test_exact_round_join_missing_and_invalid_stats_remain_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            self.write(source / "courts.csv", [{"id": "1", "name": "Hard"}])
            self.write(source / "tours_atp.csv", [{"id": "99", "court_id": "1"}])
            game = {"winner_id": "1", "loser_id": "2", "tour_id": "99", "round_id": "1", "date": "2026-09-01", "result": "6-4 6-4"}
            self.write(source / "games_atp.csv", [game, dict(game, round_id="2", date="2026-09-03"),
                                                   dict(game, round_id="3", date="2026-09-04")])
            stat = {"winner_id": "1", "loser_id": "2", "tour_id": "99", "round_id": "1",
                    "w_svpt": "60", "l_svpt": "50", "w_bpfaced": "1", "w_bpsaved": "0",
                    "l_bpfaced": "3", "l_bpsaved": "2"}
            self.write(source / "stat_atp.csv", [stat, dict(stat, round_id="2", l_bpsaved="4")])
            result = AUDIT["observations"](source, "ATP", {"1"}, date(2026, 9, 5))
            board, report = AUDIT["build"]([{
                "date": "2026-09-06", "tour": "ATP", "player_id": "1", "opponent_id": "2",
                "player": "One", "opponent": "Two", "surface": "Hard", "player_activity_last_match_date": "2026-05-06",
            }], source, date(2026, 9, 5))
        self.assertEqual(len(result), 3)
        self.assertEqual([r["reason"] for r in result], ["ok", "invalid_break_stats", "missing_stats"])
        self.assertEqual(report["board_rows_with_newer_source_stats"], 1)
        self.assertEqual(report["available_source_latest_stats_date"], "2026-09-01")
        self.assertEqual(board[0]["model_eligible"], "false")


if __name__ == "__main__":
    unittest.main()
