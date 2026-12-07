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

    def test_price_history_points_are_counted_by_market_group_with_their_span(self):
        history = {"points": [
            {"ts": "2026-11-28T10:00:00Z", "group_id": 50921, "group_name": "Player Shots", "sel_id": 1},
            {"ts": "2026-11-29T13:55:00Z", "group_id": 50921, "group_name": "Player Shots", "sel_id": 2},
            {"ts": "2026-11-29T12:00:00Z", "group_id": 40, "group_name": "Full Time Result", "sel_id": 3}]}
        self.assertEqual(probe.history_counts(history),
                         {"50921": {"name": "Player Shots", "points": 2, "selections": 2,
                                    "first": "2026-11-28T10:00:00Z", "last": "2026-11-29T13:55:00Z"},
                          "40": {"name": "Full Time Result", "points": 1, "selections": 1,
                                 "first": "2026-11-29T12:00:00Z", "last": "2026-11-29T12:00:00Z"}})
        self.assertEqual(probe.history_counts({}), {})


    def test_each_player_prop_group_is_reported_on_its_own_line_with_an_example(self):
        closing = {"selections": [
            {"group_id": 50921, "group_name": "Player Shots", "line": "Cole Palmer", "side": "Over 2.5", "pre_close": {"odds_dec": 2.1}},
            {"group_id": 50921, "group_name": "Player Shots", "line": "Cole Palmer", "side": "Over 3.5", "pre_close": {}},
            {"group_id": 50920, "group_name": "Player Shots On Target", "line": "Cole Palmer", "side": "Over 0.5", "pre_close": {"odds_dec": 1.5}},
            {"group_id": 12, "group_name": "Asian Handicap", "line": "-1", "side": "Home", "pre_close": {"odds_dec": 1.9}},
        ]}
        lines = probe.prop_lines(closing)
        self.assertEqual(len(lines), 2)
        self.assertIn("50921 Player Shots: 2 selections, 1 with a closing price", lines[0])
        self.assertIn("Cole Palmer | Over 2.5 @ 2.1", lines[0])
        self.assertIn("50920 Player Shots On Target", lines[1])

    def test_a_match_without_player_prop_groups_says_so(self):
        self.assertEqual(probe.prop_lines({"selections": [{"group_id": 12, "group_name": "Asian Handicap"}]}), ["no player shots, fouls, tackles, cards or passes groups"])


    def test_the_live_board_is_counted_by_group_for_top_league_matches(self):
        board = {"matches": [
            {"id": 1, "league": "England Premier League", "home": "Chelsea", "away": "Everton", "quotes": [
                {"group_id": 50921, "group_name": "Player Shots", "line": "Cole Palmer", "side": "Over 2.5", "odds_dec": 2.1},
                {"group_id": 50921, "group_name": "Player Shots", "line": "Cole Palmer", "side": "Over 3.5", "odds_dec": 4.0}]},
            {"id": 2, "league": "Brazil Serie B", "home": "A", "away": "B", "quotes": [
                {"group_id": 50921, "group_name": "Player Shots", "line": "X", "side": "Over 0.5", "odds_dec": 1.3}]}]}
        self.assertEqual(probe.live_lines(board), ["50921 Player Shots: 2 prices on 1 top-league matches (3 prices on 2 matches in all); e.g. Chelsea v Everton | Cole Palmer | Over 2.5 @ 2.1"])
        self.assertEqual(probe.live_lines({"matches": []}), ["no prices returned for the requested groups"])


if __name__ == "__main__":
    unittest.main()
