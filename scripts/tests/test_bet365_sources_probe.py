import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bet365_sources_probe as probe


class Probe(unittest.TestCase):
    def test_grouped_markets_become_one_flat_list(self):
        grouped = {"main": [{"name": "Full Time Result", "selections": [{"name": "Home", "odds": 1.9}]}],
                   "player": [{"name": "Player Shots", "team": "Chelsea", "selections": [{"name": "Over", "line": 2.5, "player": "Cole Palmer", "odds": 2.1}]}]}
        flat = probe.flat_oddsdirect(grouped)
        self.assertEqual([m["name"] for m in flat], ["Full Time Result", "Player Shots | Chelsea"])   # a team market keeps its team in the name
        self.assertEqual(flat[1]["category"], "player")
        self.assertEqual(flat[1]["selections"][0], {"label": "Cole Palmer | Over | 2.5", "odds": 2.1})

    def test_grid_markets_keep_row_and_column_in_the_label(self):
        markets = [{"name": "Total Shots", "selections": [{"name": "12.5", "column": "Over", "row": "Chelsea", "odds": 1.83}]}]
        self.assertEqual(probe.flat_apify(markets)[0]["selections"][0], {"label": "Chelsea | Over | 12.5", "odds": 1.83})

    def test_only_prop_markets_are_reported_with_counts_and_one_example(self):
        flat = [{"name": "Full Time Result", "category": "main", "selections": [{"label": "Home", "odds": 1.9}]},
                {"name": "Player Shots", "category": "player", "selections": [{"label": "Cole Palmer | Over | 2.5", "odds": 2.1}, {"label": "Cole Palmer | Over | 3.5", "odds": 4.0}]},
                {"name": "Corners 2-Way", "category": "corners", "selections": []}]
        self.assertEqual(probe.prop_lines(flat), ["Corners 2-Way [corners]: 0 prices; e.g. none",
                                                  "Player Shots [player]: 2 prices; e.g. Cole Palmer | Over | 2.5 @ 2.1"])
        self.assertEqual(probe.prop_lines(flat[:1]), ["none of the markets is a shots, corners, saves, fouls, tackles, cards, passes or scorer market"])

    def test_a_secret_never_appears_in_what_is_printed(self):
        self.assertEqual(probe.safe("https://x.test/match/1?tab=Shots&token=apify_api_SECRET&odds_format=decimal"), "https://x.test/match/1?tab=Shots&token=***&odds_format=decimal")


    def test_flat_price_rows_are_grouped_by_market(self):
        rows = [{"market": "Corners", "team": None, "period": "ft", "name": "Over", "line": 9.5, "player": None, "odds": 1.9},
                {"market": "Corners", "team": None, "period": "ft", "name": "Under", "line": 9.5, "player": None, "odds": 1.9},
                {"market": "Player Shots", "team": "Chelsea", "period": "ft", "name": "Over", "line": 2.5, "player": "Cole Palmer", "odds": 2.1}]
        flat = probe.flat_odds_rows(rows)
        self.assertEqual([(m["name"], len(m["selections"])) for m in flat], [("Corners", 2), ("Player Shots | Chelsea", 1)])
        self.assertEqual(flat[1]["selections"][0]["label"], "Cole Palmer | Over | 2.5")

    def test_only_a_match_still_to_be_played_is_chosen(self):
        fixtures = [{"fixture_id": 1, "status": "scheduled", "kickoff": "2026-11-22T20:00:00Z"}, {"fixture_id": 2, "status": "scheduled", "kickoff": "2026-12-12T15:00:00Z"}]
        self.assertEqual(probe.next_fixture(fixtures, "2026-12-07T22:40:00Z")["fixture_id"], 2)
        self.assertIsNone(probe.next_fixture(fixtures[:1], "2026-12-07T22:40:00Z"))
        unknown = [{"fixture_id": 3, "status": "unknown", "kickoff": "2026-12-08T20:00:00Z"}, {"fixture_id": 4, "status": "finished", "kickoff": "2026-12-09T20:00:00Z"}]
        self.assertEqual(probe.next_fixture(unknown, "2026-12-07T22:40:00Z")["fixture_id"], 3)


    def test_a_named_competition_replaces_the_default_leagues(self):
        listed = [{"name": "England Premier League", "fixtures": 60}, {"name": "UEFA Champions League", "fixtures": 18}, {"name": "Uganda Premier League", "fixtures": 3}]
        self.assertEqual([c["name"] for c in probe.wanted_competitions(listed, "champions league")], ["UEFA Champions League"])
        self.assertEqual([c["name"] for c in probe.wanted_competitions(listed, "")], ["England Premier League", "Uganda Premier League"])


    def test_the_example_is_the_first_row_that_has_a_price(self):
        flat = [{"name": "Player Shots", "category": "", "selections": [{"label": "Player / Last 5 | Igor Thiago", "odds": None}, {"label": "Igor Thiago | Over | 1.5", "odds": 1.9}]}]
        self.assertEqual(probe.prop_lines(flat), ["Player Shots [-]: 2 prices; e.g. Igor Thiago | Over | 1.5 @ 1.9"])

    def test_market_names_are_listed_with_their_price_counts(self):
        flat = [{"name": "Team Shots", "selections": [{"label": "a", "odds": 1.8}, {"label": "b", "odds": 2.0}]}, {"name": "Goalkeeper Saves", "selections": []}]
        self.assertEqual(probe.name_line(flat), "Goalkeeper Saves (0); Team Shots (2)")


if __name__ == "__main__":
    unittest.main()
