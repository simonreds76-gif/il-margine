import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddspapi_probe as probe


def price(at, value=2.5):
    return {"price": value, "changedAt": at, "bookmakerIsActive": True}


class Summary(unittest.TestCase):
    def test_player_markets_are_told_apart_from_match_markets_per_bookmaker(self):
        raw = {"fixtureId": "f1", "bookmakers": {
            "bet365": {"markets": {
                "101": {"outcomes": {"1": {"players": {"0": [price("2026-11-27T10:00:00Z"), price("2026-11-28T14:00:00Z")]}}}},
                "9001": {"outcomes": {"7": {"players": {"p55": [price("2026-11-28T09:00:00Z")], "p56": [price("2026-11-28T09:05:00Z")]}}}}}},
            "pinnacle": {"markets": {"101": {"outcomes": {"1": {"players": {"0": [price("2026-11-26T08:00:00Z")]}}}}}}}}
        report = probe.summarise(raw)
        self.assertEqual(report["bet365"], {"markets": 2, "player_markets": 1, "player_market_ids": {"9001": 2},
                                            "prices": 4, "first": "2026-11-27T10:00:00Z", "last": "2026-11-28T14:00:00Z"})
        self.assertEqual(report["pinnacle"]["player_markets"], 0)

    def test_the_live_odds_shape_with_a_single_price_is_read_the_same_way(self):
        raw = {"bookmakerOdds": {"bet365": {"markets": {"9001": {"outcomes": {"7": {"players": {"p55": price("2026-12-05T18:00:00Z")}}}}}}}}
        self.assertEqual(probe.summarise(raw)["bet365"]["player_market_ids"], {"9001": 1})

    def test_returned_markets_are_named_from_the_catalogue_and_player_ones_are_picked_out(self):
        catalogue = [{"marketId": 101, "marketType": "1x2", "playerProp": False},
                     {"marketId": 1010, "marketType": "totals", "playerProp": False},
                     {"marketId": 9001, "marketType": "players-shots", "playerProp": True}]
        raw = {"bookmakers": {"bet365": {"markets": {"101": {}, "1010": {}, "9001": {}, "777": {}}}}}
        self.assertEqual(probe.named_markets(raw, catalogue),
                         {"bet365": {"types": {"1x2": 1, "totals": 1, "players-shots": 1, "unknown": 1},
                                     "player_types": {"players-shots": 1}}})
        self.assertEqual(probe.player_types(catalogue), {"players-shots": 1})

    def test_the_probe_stops_before_it_eats_into_the_protected_allowance(self):
        account = {"subscriptions": [{"is_active": True, "sport_ids": [10], "request_limit": 250, "request_count": 210, "price": 0}]}
        with self.assertRaisesRegex(ValueError, "allowance"):
            probe.remaining(account, keep=45)
        account["subscriptions"][0]["request_count"] = 100
        self.assertEqual(probe.remaining(account, keep=45), 150)


if __name__ == "__main__":
    unittest.main()
