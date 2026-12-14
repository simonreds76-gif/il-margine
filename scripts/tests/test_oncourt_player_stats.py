"""Serve/return stats and head-to-head come from the OnCourt extract, not Sackmann.

Sackmann's ATP/WTA repositories disappeared in 2026 and the archive mirror froze at
25 May 2026, so the weekly job kept rebuilding these inputs from stale files without
any warning. These tests pin the OnCourt replacement and its staleness guard.
"""
import csv
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oncourt_player_stats as ops

STAT_COLS = [
    "winner_id", "loser_id", "tour_id", "round_id",
    "w_fs", "w_fsof", "w_w1s", "w_w1sof", "w_w2s", "w_w2sof", "w_rpw", "w_rpwof",
    "l_fs", "l_fsof", "l_w1s", "l_w1sof", "l_w2s", "l_w2sof", "l_rpw", "l_rpwof",
    "w_ace", "w_df", "w_bpw", "w_bpof", "w_bpsaved", "w_bpfaced", "w_svpt",
    "l_ace", "l_df", "l_bpw", "l_bpof", "l_bpsaved", "l_bpfaced", "l_svpt",
]


def write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def stat(w, l, t, r, **kw):
    row = {c: 0 for c in STAT_COLS}
    row.update(winner_id=w, loser_id=l, tour_id=t, round_id=r)
    # Winner served 60 points: 36 first serves in, 27 won; 24 second serves, 14 won.
    row.update(w_fs=36, w_fsof=60, w_w1s=27, w_w1sof=36, w_w2s=14, w_w2sof=24, w_ace=6, w_df=2,
               w_bpsaved=3, w_bpfaced=4, w_svpt=60,
               l_fs=30, l_fsof=50, l_w1s=20, l_w1sof=30, l_w2s=8, l_w2sof=20, l_ace=1, l_df=4,
               l_bpsaved=2, l_bpfaced=5, l_svpt=50,
               w_rpw=22, w_rpwof=50, l_rpw=19, l_rpwof=60)
    row.update(kw)
    return row


class Fixture:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        write(d / "tours_atp.csv", ["id", "name", "court_id", "date", "rank", "country"], [
            {"id": 1, "name": "Masters", "court_id": 1, "date": "2026-11-01", "rank": 3, "country": "FRA"},
            {"id": 2, "name": "Clay 250", "court_id": 2, "date": "2026-06-01", "rank": 2, "country": "ESP"},
            {"id": 3, "name": "M25 Futures", "court_id": 1, "date": "2026-11-01", "rank": 0, "country": "TUN"},
            {"id": 4, "name": "Indoor Challenger", "court_id": 3, "date": "2026-11-20", "rank": 1, "country": "GER"},
            {"id": 5, "name": "Carpet event", "court_id": 4, "date": "2026-11-20", "rank": 2, "country": "GER"},
            {"id": 6, "name": "Old event", "court_id": 1, "date": "2019-01-01", "rank": 2, "country": "AUS"},
        ])
        write(d / "games_atp.csv", ["winner_id", "loser_id", "tour_id", "round_id", "result", "date"], [
            {"winner_id": 10, "loser_id": 20, "tour_id": 1, "round_id": 5, "result": "6-4 6-4", "date": "2026-11-05"},
            {"winner_id": 20, "loser_id": 10, "tour_id": 2, "round_id": 4, "result": "6-3 6-3", "date": "2026-06-02"},
            {"winner_id": 10, "loser_id": 30, "tour_id": 3, "round_id": 4, "result": "6-1 6-1", "date": "2026-11-03"},
            {"winner_id": 30, "loser_id": 10, "tour_id": 4, "round_id": 4, "result": "7-6 7-6", "date": "2026-11-21"},
            {"winner_id": 10, "loser_id": 20, "tour_id": 5, "round_id": 4, "result": "6-2 6-2", "date": "2026-11-22"},
            {"winner_id": 10, "loser_id": 20, "tour_id": 6, "round_id": 4, "result": "6-2 6-2", "date": "2019-01-02"},
        ])
        write(d / "stat_atp.csv", STAT_COLS, [
            stat(10, 20, 1, 5), stat(20, 10, 2, 4), stat(10, 30, 3, 4), stat(30, 10, 4, 4),
            stat(10, 20, 5, 4), stat(10, 20, 6, 4),
        ])
        self.dir = d


class Matches(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()

    def tearDown(self):
        self.fx.tmp.cleanup()

    def test_scope_is_tour_and_challenger_since_the_start_date_on_known_surfaces(self):
        rows = list(ops.load_matches(self.fx.dir, since="2022-01-01"))
        # Futures (rank 0), carpet and the 2019 match are out.
        self.assertEqual([(m.tour_id, m.surface) for m in rows], [(2, "Clay"), (1, "Hard"), (4, "I.hard")])

    def test_rates_match_the_old_column_meanings(self):
        rows = ops.advanced_stats(ops.load_matches(self.fx.dir, since="2022-01-01"))
        hard = next(r for r in rows if r["player_id"] == 10 and r["surface"] == "Hard")
        self.assertEqual(hard["match_count"], 1)
        self.assertAlmostEqual(hard["first_serve_pct"], round(36 / 60, 4))
        self.assertAlmostEqual(hard["first_serve_win_pct"], round(27 / 36, 4))
        self.assertAlmostEqual(hard["second_serve_win_pct"], round(14 / 24, 4))
        self.assertAlmostEqual(hard["ace_rate"], round(6 / 60, 4))
        self.assertAlmostEqual(hard["df_rate"], round(2 / 60, 4))
        self.assertAlmostEqual(hard["bp_save_pct"], round(3 / 4, 4))
        # Return break points converted come from the opponent's faced minus saved.
        self.assertAlmostEqual(hard["bp_convert_pct"], round(3 / 5, 4))
        loser = next(r for r in rows if r["player_id"] == 20 and r["surface"] == "Hard")
        self.assertAlmostEqual(loser["first_serve_win_pct"], round(20 / 30, 4))
        self.assertAlmostEqual(loser["bp_convert_pct"], round(1 / 4, 4))

    def test_head_to_head_orders_ids_and_keeps_the_latest_date(self):
        rows = ops.head_to_head(ops.load_matches(self.fx.dir, since="2022-01-01"))
        self.assertIn({"player_a_id": 10, "player_b_id": 20, "surface": "Hard", "wins_a": 1, "wins_b": 0,
                       "match_count": 1, "last_match_date": "2026-11-05"}, rows)
        self.assertIn({"player_a_id": 10, "player_b_id": 20, "surface": "Clay", "wins_a": 0, "wins_b": 1,
                       "match_count": 1, "last_match_date": "2026-06-02"}, rows)
        self.assertIn({"player_a_id": 10, "player_b_id": 30, "surface": "I.hard", "wins_a": 0, "wins_b": 1,
                       "match_count": 1, "last_match_date": "2026-11-21"}, rows)

    def test_stat_rows_failing_the_point_count_checks_are_not_used(self):
        rows = list(csv.DictReader(open(self.fx.dir / "stat_atp.csv", encoding="utf-8")))
        rows[0]["w_w2sof"] = "30"  # first + second serves no longer equal service points
        write(self.fx.dir / "stat_atp.csv", STAT_COLS, rows)
        matches = ops.load_matches(self.fx.dir, since="2022-01-01")
        self.assertIsNone(next(m for m in matches if m.tour_id == 1).stats)
        self.assertIsNotNone(next(m for m in matches if m.tour_id == 2).stats)

    def test_matches_without_serve_stats_count_for_head_to_head_but_not_stats(self):
        with open(self.fx.dir / "stat_atp.csv", "w", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, fieldnames=STAT_COLS).writeheader()
        matches = list(ops.load_matches(self.fx.dir, since="2022-01-01"))
        self.assertEqual(len(ops.head_to_head(matches)), 3)
        self.assertEqual(ops.advanced_stats(matches), [])


class Freshness(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()

    def tearDown(self):
        self.fx.tmp.cleanup()

    def test_fresh_source_passes(self):
        state = ops.freshness(ops.load_matches(self.fx.dir, since="2022-01-01"), today=date(2026, 12, 1), max_age_days=21)
        self.assertEqual(state["state"], "ok")
        self.assertEqual(state["latest_match_date"], "2026-11-21")

    def test_stale_source_is_reported_and_refused(self):
        matches = list(ops.load_matches(self.fx.dir, since="2022-01-01"))
        state = ops.freshness(matches, today=date(2026, 12, 20), max_age_days=21)
        self.assertEqual(state["state"], "stale")
        with self.assertRaises(ops.StaleSource):
            ops.require_fresh(state)

    def test_empty_source_is_stale(self):
        state = ops.freshness([], today=date(2026, 12, 1), max_age_days=21)
        self.assertEqual(state["state"], "stale")


if __name__ == "__main__":
    unittest.main()
