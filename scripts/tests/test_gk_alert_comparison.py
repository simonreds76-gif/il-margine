"""Every GK saves signal carries an odds comparison (Simone, 11 Dec 2026 20:02).

The Grosvenor (or other tracked) price is the signal. Bet365's price for the same keeper and line is shown
beside it from the MoviOdds feed, marked unconfirmed with its UK read time, until the spot-check gate opens.
Paddy Power is shown when it has a fresh matching price, otherwise the message says so.
"""
import importlib.util
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import goalkeeper_alert_prices as prices

spec = importlib.util.spec_from_file_location("gk_alerts_cmp", SCRIPTS / "goalkeeper-saves-alerts.py")
alerts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alerts)

NOW = datetime(2026, 12, 11, 18, 0, tzinfo=timezone.utc)
CALENDAR = {"observed_at": "2026-11-23T18:46:54+00:00", "fixtures": [
    {"date": "2026-12-12T17:00:00Z", "home": "Lecce", "away": "Sassuolo", "home_id": "9888", "away_id": "7943"}]}
ROSTER = {str(i): dict(id=str(i), name=n, team_id=t, role_group="keepers", club_observed_at="2026-11-20T00:00:00+00:00",
                       club_source_sha256="x")
          for i, (n, t) in enumerate([("Wladimiro Falcone", "9888"), ("Arijanet Muric", "7943")])}
SOURCES = ({}, CALENDAR, ROSTER)


def held(player, odds, line="3.5", at="2026-12-11T11:30:00Z"):
    return {"event_id": "E1", "player": player, "line": line, "side": "over", "odds_decimal": odds,
            "captured_at": at, "kickoff_at": "2026-12-12T17:00:00Z", "home_team": "US Lecce",
            "away_team": "Sassuolo Calcio", "bookmaker": "Bet365"}


def signal(**change):
    row = dict(signal_id="s1", event_id="E1", home_team="US Lecce", away_team="Sassuolo Calcio", league="serie-a",
               kickoff_at="2026-12-12T17:00:00Z", match_date="2026-12-12", line="3.5", side="over", bookmaker="Grosvenor",
               odds_decimal="2.2", goalkeeper="Away goalkeeper", contract_scope="team_goalkeeper_away", venue="away",
               identity_basis="bookmaker_team_side", captured_at="2026-12-11T17:54:00Z", created_at="2026-12-11T17:54:00Z", fair_odds="1.80", edge=".22",
               model_probability=".5556", lineup_status="predicted_starter", status="pending",
               candidate_status="eligible_shadow", selection_policy="near_even_value_v2")
    row.update(change)
    return row


class Comparison(unittest.TestCase):
    def setUp(self):
        shown = patch.object(prices, "display_quote", side_effect=lambda row: True, create=True)
        shown.start()
        self.addCleanup(shown.stop)

    def claimed(self, row, held_rows):
        state = {}
        with patch.object(alerts, "alert_price_check", return_value=(None, [])), \
                patch.object(alerts, "paired_prices", return_value=[]):
            self.assertEqual(alerts.claim([row], state, "run:1", NOW, [row], SOURCES, held=held_rows), 1)
        return state["signals"]["s1"]["signal"]

    def test_team_keeper_signal_shows_bet365_for_that_side_marked_unconfirmed(self):
        sig = self.claimed(signal(), [held("Wladimiro Falcone", "2.62"), held("Arijanet Muric", "2.50")])
        text = alerts.message(sig)
        self.assertIn("Grosvenor · team keeper · <b>2.20</b>", text)
        self.assertIn("Bet365 · Arijanet Muric · <b>2.50</b>", text)
        self.assertIn("unconfirmed feed quote", text)
        self.assertIn("11:30 UK", text)
        self.assertNotIn("Falcone", text)
        self.assertIn("Paddy Power · no fresh matching odds", text)
        self.assertIn("0.5u at 2.20 Grosvenor", text)

    def test_named_keeper_signal_matches_by_name_and_line_only(self):
        for basis in ("same_fixture_lineup_side", "bet365_listed_starter"):
            sig = self.claimed(signal(goalkeeper="Arijanet Murić", identity_basis=basis),
                               [held("Arijanet Muric", "2.50"), held("Arijanet Muric", "1.60", line="2.5")])
            text = alerts.message(sig)
            self.assertIn("Bet365 · Arijanet Muric · <b>2.50</b>", text, basis)
            self.assertNotIn("1.6", text)

    def test_letters_without_accents_still_match(self):
        sig = self.claimed(signal(goalkeeper="Łukasz Skorupski", identity_basis="same_fixture_lineup_side"),
                           [held("Lukasz Skorupski", "1.91")])
        self.assertIn("Bet365 · Lukasz Skorupski · <b>1.91</b>", alerts.message(sig))

    def test_stale_or_missing_bet365_keeps_the_plain_message(self):
        for rows in ([], [held("Arijanet Muric", "2.50", at="2026-12-10T20:00:00Z")]):
            sig = self.claimed(signal(), rows)
            self.assertNotIn("display_prices", sig)


if __name__ == "__main__":
    unittest.main()
