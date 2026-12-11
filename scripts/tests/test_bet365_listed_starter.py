"""Bet365 lists one keeper per team, the expected starter (Simone, 11 Dec 2026).

For a Grosvenor/Kambi team-keeper contract with no line-up yet, the keeper Bet365
lists for that side becomes the named predicted starter. The side comes from our
own player-to-club map and the exact fixture's club ids, never from name order.
A confirmed line-up still wins.
"""
import importlib.util
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import goalkeeper_alert_prices as prices

spec = importlib.util.spec_from_file_location("gk_shadow_listed", SCRIPTS / "goalkeeper-saves-shadow.py")
shadow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shadow)

NOW = datetime(2026, 12, 11, 18, 0, tzinfo=timezone.utc)
CALENDAR = {"observed_at": "2026-11-23T18:46:54+00:00", "fixtures": [
    {"date": "2026-12-12T17:00:00Z", "home": "Lecce", "away": "Sassuolo", "home_id": "9888", "away_id": "7943"}]}
ROSTER = {str(i): dict(id=str(i), name=n, team_id=t, role_group="keepers", club_observed_at="2026-11-20T00:00:00+00:00",
                       club_source_sha256="x")
          for i, (n, t) in enumerate([("Wladimiro Falcone", "9888"), ("Arijanet Muric", "7943"), ("Kevin Trapp", "6379")])}


def held(player, event="E1", at="2026-12-11T15:23:44Z"):
    return {"event_id": event, "player": player, "line": "3.5", "side": "over", "odds_decimal": "2.0",
            "captured_at": at, "kickoff_at": "2026-12-12T17:00:00Z", "home_team": "US Lecce", "away_team": "Sassuolo Calcio",
            "bookmaker": "Bet365"}


class ListedSides(unittest.TestCase):
    def setUp(self):
        shown = patch.object(prices, "display_quote", side_effect=lambda row: True, create=True)
        shown.start()
        self.addCleanup(shown.stop)

    def test_each_listed_keeper_maps_to_his_side(self):
        sides = prices.unconfirmed_keeper_sides([held("Wladimiro Falcone"), held("Arijanet Muric")], CALENDAR, ROSTER, NOW)
        self.assertEqual(sides, {("E1", "Wladimiro Falcone"): "home", ("E1", "Arijanet Muric"): "away"})

    def test_unknown_or_foreign_keeper_or_two_per_side_resolves_nothing(self):
        for rows in ([held("Wladimiro Falcone"), held("Someone Unknown")],
                     [held("Wladimiro Falcone"), held("Kevin Trapp")],
                     [held("Wladimiro Falcone"), held("Arijanet Muric", at="2026-12-10T20:00:00Z")]):
            with self.subTest(rows=[r["player"] for r in rows]):
                found = prices.unconfirmed_keeper_sides(rows, CALENDAR, ROSTER, NOW)
                self.assertNotIn(("E1", "Arijanet Muric"), found)
                self.assertNotIn(("E1", "Kevin Trapp"), found)


class TeamContract(unittest.TestCase):
    def setUp(self):
        hold = patch("goalkeeper_quote_integrity.MOVIODDS_GK_HOLD", False)
        hold.start()
        self.addCleanup(hold.stop)

    def build(self, lineups, listed):
        offer = dict(event_id="E1", match_date="2026-12-12", home_team="US Lecce", away_team="Sassuolo Calcio", league="serie-a",
                     line="3.5", side="over", odds_decimal="2.2", captured_at="2026-12-11T17:54:40Z", kickoff_at="2026-12-12T17:00:00Z",
                     bookmaker="Grosvenor", player="Away goalkeeper", source="grosvenor:team_goalkeeper_away:bookmaker_ml")
        with patch.object(shadow, "build_features", return_value=(tuple(range(9)), [])), \
             patch.object(shadow, "predict_mean", return_value=4), \
             patch.object(shadow, "price_side", return_value=dict(edge=.1, model_probability=.55, push_probability=0, fair_odds=1.818)):
            return shadow.build_candidates([offer], {}, dict(alpha=.2), lineups, "2026-12-11T17:55:00Z", listed_sides=listed)[0]

    def test_bet365_listed_keeper_names_the_team_contract_before_lineups(self):
        row = self.build({}, {("E1", "Arijanet Muric"): "away", ("E1", "Wladimiro Falcone"): "home"})
        self.assertEqual((row["goalkeeper"], row["lineup_status"], row["identity_basis"]),
                         ("Arijanet Muric", "predicted_starter", "bet365_listed_starter"))
        self.assertEqual(row["candidate_status"], "eligible_shadow")

    def test_confirmed_lineup_keeper_still_wins(self):
        fixture = dict(lineup_type="confirmed", home_starters=[dict(name="Wladimiro Falcone", role_group="GK")],
                       away_starters=[dict(name="Stefano Turati", role_group="GK")])
        row = self.build({("2026-12-12", "lecce", "sassuolo"): fixture}, {("E1", "Arijanet Muric"): "away"})
        self.assertEqual(row["goalkeeper"], "Stefano Turati")

    def test_without_a_listing_it_stays_a_team_keeper(self):
        row = self.build({}, {})
        self.assertEqual((row["goalkeeper"], row["identity_basis"]), ("Away goalkeeper", "bookmaker_team_side"))


if __name__ == "__main__":
    unittest.main()
