import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import moviodds_history_probe as probe


class Probe(unittest.TestCase):
    def test_closing_prices_are_counted_by_market_group(self):
        closing = {"closed": True, "selections": [
            {"group_id": 40, "group_name": "Full Time Result", "pre_close": {"odds_dec": 2.1}},
            {"group_id": 40, "group_name": "Full Time Result", "last": {"odds_dec": 3.4}},
            {"group_id": 177703, "group_name": "Goalkeeper Saves", "pre_close": {"odds_dec": 1.8}},
            {"group_id": 177703, "group_name": "Goalkeeper Saves", "pre_close": {"odds_dec": 2.0}}]}
        self.assertEqual(probe.group_counts(closing),
                         {"40": {"name": "Full Time Result", "selections": 2, "with_closing_price": 1},
                          "177703": {"name": "Goalkeeper Saves", "selections": 2, "with_closing_price": 2}})
        self.assertEqual(probe.group_counts(None), {})

    def test_a_top_league_match_is_preferred_and_none_is_reported(self):
        rows = [{"fixture_id": 1, "league": "Brazil Serie B", "home": "A", "away": "B"},
                {"fixture_id": 2, "league": "England Premier League", "home": "C", "away": "D"}]
        self.assertEqual(probe.pick(rows)["fixture_id"], 2)
        self.assertIsNone(probe.pick(rows[:1]))

    def test_player_groups_are_picked_out_by_name(self):
        counts = {"1": {"name": "Goalscorers", "selections": 90, "with_closing_price": 90},
                  "2": {"name": "Full Time Result", "selections": 3, "with_closing_price": 3},
                  "3": {"name": "Player Shots On Target", "selections": 40, "with_closing_price": 38}}
        self.assertEqual(sorted(probe.player_groups(counts)), ["1", "3"])


if __name__ == "__main__":
    unittest.main()
