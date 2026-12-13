import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desk_games


def row(**extra):
    base = {"home": "A Player", "away": "B Player", "home_price": 1.8, "away_price": 2.05}
    base.update(extra)
    return base


def winner(r):
    return dict(desk_games.pairs(r))["winner"]


class WinnerLimit(unittest.TestCase):
    def test_period_money_line_cap_travels_with_the_winner_pair(self):
        r = row(match_period_limits={"max_money_line": 175.0, "max_total": 250.0})
        self.assertEqual(winner(r)["reported_market_max"], {"amount": 175.0})
        self.assertEqual(desk_games.market_limit(r, winner(r))["amount"], 175.0)

    def test_market_level_max_still_wins(self):
        r = row(reported_market_max={"amount": 500.0, "currency": "USD"}, match_period_limits={"max_money_line": 175.0})
        self.assertEqual(winner(r)["reported_market_max"], {"amount": 500.0, "currency": "USD"})

    def test_no_cap_means_no_limit(self):
        self.assertNotIn("reported_market_max", winner(row()))
        self.assertNotIn("reported_market_max", winner(row(match_period_limits={"max_total": 250.0})))
        self.assertNotIn("reported_market_max", winner(row(match_period_limits={"max_money_line": "bad"})))


if __name__ == "__main__":
    unittest.main()
