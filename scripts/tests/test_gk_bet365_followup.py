"""Bet365 follow-up for GK picks sent before the Bet365 keeper price was read (11 Dec 2026).

GK picks go out the day before; the per-match Bet365 keeper read only happens in the
last 160 minutes. One follow-up per pick, once a fresh Bet365 price for that match and
line is on file. Shown as unconfirmed; never changes the tracked price.
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("gk_bet365_followup", SCRIPTS / "gk-bet365-followup.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)

NOW = datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc)


def held(player, odds, line="3.5", event="E1", at="2026-12-12T14:50:00Z"):
    return {"event_id": event, "player": player, "line": line, "side": "over", "odds_decimal": odds,
            "captured_at": at, "kickoff_at": "2026-12-12T17:00:00Z", "home_team": "US Lecce", "away_team": "Sassuolo Calcio"}


def v1(**extra):
    return {"signal_id": "grosvenor|E1|away goalkeeper|3.5|over", "event_id": "E1", "kickoff_at": "2026-12-12T17:00:00Z",
            "home_team": "US Lecce", "away_team": "Sassuolo Calcio", "venue": "away", "goalkeeper": "Away goalkeeper",
            "bookmaker": "Grosvenor", "line": "3.5", "side": "over", "odds_decimal": "2.2000", "status": "pending",
            "contract_scope": "team_goalkeeper_away", **extra}


def fable(**extra):
    return {"pick_id": "gk_saves_fable_5_2|x|over|4.5", "event_id": "E2", "kickoff_utc": "2026-12-12T16:15:00Z",
            "match": "Paris Saint-Germain vs Paris FC", "goalkeeper": "Kevin Trapp", "bookmaker": "Grosvenor",
            "line": "4.5", "book_odds": "2.17", "result": "pending", **extra}


class Followups(unittest.TestCase):
    def test_named_pick_gets_one_followup_with_the_bet365_price(self):
        rows = [held("Kevin Trapp", "2.25", line="4.5", event="E2")]
        messages, state = F.followups([], [fable()], rows, {}, NOW)
        self.assertEqual(len(messages), 1)
        self.assertIn("Kevin Trapp over 4.5 saves", messages[0])
        self.assertIn("Bet365 2.25 (read 14:50 UK) on the MoviOdds feed, not confirmed: check bet365.com before betting", messages[0])
        self.assertIn("Tracked: Grosvenor 2.17 (GK Saves Fable 5.2)", messages[0])
        self.assertIn("kick-off 12 Dec 16:15 UK", messages[0])
        again, _ = F.followups([], [fable()], rows, state, NOW)
        self.assertEqual(again, [])

    def test_team_keeper_pick_lists_both_named_keepers_on_that_line(self):
        rows = [held("Wladimiro Falcone", "1.95"), held("Arijanet Muric", "2.10"), held("Arijanet Muric", "3.40", line="4.5")]
        messages, _ = F.followups([v1()], [], rows, {}, NOW)
        self.assertEqual(len(messages), 1)
        self.assertIn("Away goalkeeper over 3.5 saves", messages[0])
        self.assertIn("Bet365 named keepers over 3.5: Arijanet Muric 2.10, Wladimiro Falcone 1.95", messages[0])
        self.assertIn("Tracked: Grosvenor 2.20 (GK saves v1)", messages[0])

    def test_no_message_without_a_fresh_matching_price(self):
        for rows in ([held("Kevin Trapp", "2.25", line="3.5", event="E2")],
                     [held("David Raya", "2.25", line="4.5", event="E2")],
                     [held("Kevin Trapp", "2.25", line="4.5", event="E2", at="2026-12-12T02:00:00Z")]):
            with self.subTest(rows=rows):
                self.assertEqual(F.followups([], [fable()], rows, {}, NOW)[0], [])

    def test_settled_or_started_picks_are_left_alone(self):
        rows = [held("Kevin Trapp", "2.25", line="4.5", event="E2")]
        self.assertEqual(F.followups([], [fable(result="won")], rows, {}, NOW)[0], [])
        self.assertEqual(F.followups([], [fable(kickoff_utc="2026-12-12T14:30:00Z")], rows, {}, NOW)[0], [])
        self.assertEqual(F.followups([v1(status="lost")], [], [held("Arijanet Muric", "2.10")], {}, NOW)[0], [])

    def test_run_sends_then_saves_state(self):
        sent = []
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "held.json").write_text(json.dumps({"rows": [held("Kevin Trapp", "2.25", line="4.5", event="E2")]}))
            F.write_csv(folder / "fable.csv", [fable()])
            F.write_csv(folder / "v1.csv", [v1()])
            count = F.run(folder / "held.json", folder / "v1.csv", folder / "fable.csv", folder / "state.json", NOW, sent.append)
            self.assertEqual((count, len(sent)), (1, 1))
            self.assertEqual(F.run(folder / "held.json", folder / "v1.csv", folder / "fable.csv", folder / "state.json", NOW, sent.append), 0)


class Bookmakers(unittest.TestCase):
    def test_ladbrokes_is_shopped_by_shots_and_corners(self):
        root = SCRIPTS.parent
        shots = json.loads((root / "data/team-shots/shots-fable-config.json").read_text())
        corners = json.loads((root / "data/corners-ou/corners-fable-config.json").read_text())
        self.assertTrue({"Ladbrokes", "Paddy Power", "Bet365", "Grosvenor"} <= set(shots["bookmakers"]))
        self.assertTrue({"Ladbrokes", "Paddy Power", "Bet365", "Grosvenor"} <= set(corners["bookmakers"]))


if __name__ == "__main__":
    unittest.main()
