import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_api_io_history_probe as probe


class Summary(unittest.TestCase):
    def test_each_bookmakers_markets_are_counted_and_player_ones_picked_out(self):
        event = {"id": 1, "bookmakers": {
            "Bet365": [{"name": "ML", "odds": [{"home": "2.1"}]},
                       {"name": "Player Shots", "odds": [{"label": "A", "hdp": 1.5, "over": "1.9"}, {"label": "B", "hdp": 0.5, "over": "1.5"}]},
                       {"name": "Anytime Goalscorer", "odds": [{"label": "A", "odds": "2.5"}]}],
            "Paddy Power": [{"name": "ML", "odds": [{"home": "2.0"}]}]}}
        self.assertEqual(probe.summarise(event), {
            "Bet365": {"markets": 3, "player_markets": {"Player Shots": 2, "Anytime Goalscorer": 1}},
            "Paddy Power": {"markets": 1, "player_markets": {}}})

    def test_an_event_with_no_prices_reports_nothing_rather_than_failing(self):
        self.assertEqual(probe.summarise({"id": 1, "bookmakers": {}}), {})
        self.assertEqual(probe.summarise({"id": 1}), {})

    def test_uk_books_are_chosen_from_the_providers_own_list(self):
        names = ["Bet365", "Bet365 BR", "Paddy Power", "DraftKings", "William Hill", "Stake", "Sky Bet", "Kambi"]
        self.assertEqual(probe.uk_books(names), ["Bet365", "Paddy Power", "William Hill", "Sky Bet", "Kambi"])
        self.assertEqual(probe.uk_books(names, paid=False), ["Paddy Power", "William Hill", "Sky Bet", "Kambi"])


if __name__ == "__main__":
    unittest.main()
