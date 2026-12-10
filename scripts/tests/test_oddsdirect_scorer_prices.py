import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as BOARD
import oddsdirect_scorer_prices as scorers

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def lineup(home="Fulham", away="Brentford", kickoff="2026-12-12T15:00:00+00:00"):
    fixture = dict(match_date=kickoff[:10], kickoff_utc=kickoff, home_team=home, away_team=away, lineup_type="predicted",
                   home_formation="4-3-3", away_formation="4-3-3")
    for side, club in (("home", home), ("away", away)):
        names = [f"{club} Keeper"] + [f"{club} Player{i}" for i in range(1, 11)]
        fixture[side + "_players"] = names
        fixture[side + "_starters"] = [dict(name=name, role_group="GK" if i == 0 else "FWD") for i, name in enumerate(names)]
    return fixture


def entry(home="Fulham", away="Brentford", kickoff="2026-12-12T15:00:00Z", read="2026-12-12T07:40:00Z", players=None,
          competition="England Premier League"):
    return dict(fixture_id="501", competition=competition, name=f"{home} v {away}", home=home, away=away, kickoff=kickoff, captured_at=read,
                players=players if players is not None else [dict(name="Fulham Player9", team="home", odds=2.6), dict(name="Brentford Player10", team="away", odds=2.1)])


class Root:
    """A temporary copy of the files the board reads."""

    def __init__(self, fixtures, league="epl"):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / "data/goalscorer" / league).mkdir(parents=True)
        (self.root / "data/goalscorer" / f"{league}-confirmed-lineups.json").write_text(json.dumps({"fixtures": fixtures}))

    def add(self, entries):
        path = self.root / "prices.json"
        path.write_text(json.dumps(dict(bookmaker="Bet365", market="anytime_goalscorer", fixtures=entries)))
        return scorers.add_prices(path, root=self.root, now=NOW)

    def saved(self):
        return json.loads((self.root / "data/goalscorer/bet365-latest-quotes.json").read_text())["quotes"]

    def players(self):
        board = BOARD.build_board(self.root, NOW)
        return {p["name"]: p for f in board["fixtures"] for team in f["teams"] for p in team["players"]}


class ScorerPrices(unittest.TestCase):
    def root(self, fixtures=None):
        made = Root(fixtures if fixtures is not None else [lineup()])
        self.addCleanup(made.folder.cleanup)
        return made

    def test_each_price_is_saved_as_a_bet365_quote_under_the_line_up_files_own_names(self):
        made = self.root([lineup(home="Fulham FC")])
        receipt = made.add([entry()])
        self.assertEqual((receipt["status"], receipt["fixtures_matched"], receipt["prices"]), ("OK", 1, 2))
        quote = next(q for q in made.saved() if q["player_name"] == "Fulham Player9")
        self.assertEqual((quote["bookmaker"], quote["odds_decimal"], quote["captured_at"], quote["source"]), ("Bet365", 2.6, "2026-12-12T07:40:00Z", "oddsdirect_bet365"))
        self.assertEqual((quote["match_date"], quote["home_team"], quote["away_team"], quote["player_team"]), ("2026-12-12", "Fulham FC", "Brentford", "Fulham FC"))

    def test_the_board_shows_it_as_bet365_beside_the_other_bookmakers(self):
        made = self.root()
        made.add([entry()])
        player = made.players()["Fulham Player9"]
        self.assertEqual(player["bookmakerOdds"], 2.6)
        self.assertEqual(player["atgPrices"], [dict(bookmaker="Bet365", decimal=2.6, capturedAt="2026-12-12T07:40:00Z")])
        self.assertIsNone(made.players()["Fulham Keeper"]["bookmakerOdds"])            # nobody else takes his price

    def test_a_bookmaker_spelling_is_matched_to_the_starter_by_the_boards_own_name_matching(self):
        made = self.root()
        made.add([entry(players=[dict(name="Player9 Fulham", team="home", odds=2.6), dict(name="Player10", team="", odds=3.0)])])
        self.assertEqual(made.players()["Fulham Player9"]["bookmakerOdds"], 2.6)
        self.assertIsNone(made.players()["Fulham Player10"]["bookmakerOdds"])      # no club given and the name fits a starter on each side

    def test_club_map_scopes_confirmed_matches_and_logs_legacy_for_missing_names(self):
        from unittest.mock import patch
        from identity_map import IdentityMap

        def club(name, aliases=()):
            return {"name": name, "country": "England", "current_league": "L", "status": "confirmed",
                    "spellings": [{"text": a, "status": "confirmed"} for a in aliases]}
        pack = IdentityMap({"version": 1, "players": {},
                            "leagues": {"L":{"name":"Premier League","country":"England","status":"confirmed"}},
                            "clubs": {"a":club("Fulham", ["New Listing"]),
                                      "b":club("Brentford"),"c":club("Fulham Town")}})
        matcher = scorers.ClubComparison(pack)
        with patch("builtins.print") as log:
            self.assertTrue(matcher("epl","Fulham","New Listing"))
            self.assertFalse(matcher("epl","Fulham","Fulham Town"))
            self.assertTrue(matcher("epl","Fulham","Fulham FC"))
            self.assertTrue(matcher("epl","Fulham","Fulham FC"))
            log.assert_called_once_with("legacy-fallback: Fulham FC")
        made = self.root()
        quotes, _, count = scorers.quotes({"fixtures":[entry(home="New Listing")]},
                                         made.root, NOW, club_matcher=matcher)
        self.assertEqual(count, 1)
        self.assertEqual({row["home_team"] for row in quotes}, {"Fulham"})

    def test_a_newer_read_replaces_the_price_and_older_quotes_of_other_fixtures_stay(self):
        made = self.root()
        other = dict(match_date="2026-12-13", home_team="Leeds", away_team="Everton", player_team="Leeds", player_name="Somebody", bookmaker="Bet365",
                     odds_decimal=4.0, captured_at="2026-12-12T08:00:00Z", kickoff_at="2026-12-13T15:00:00Z", source="earlier_feed", market="")
        past = dict(other, match_date="2026-12-01", player_name="Long Gone", kickoff_at="2026-12-01T15:00:00Z")
        (made.root / "data/goalscorer/bet365-latest-quotes.json").write_text(json.dumps(dict(schemaVersion=1, quotes=[other, past])))
        made.add([entry()])
        made.add([entry(read="2026-12-12T09:10:00Z", players=[dict(name="Fulham Player9", team="home", odds=2.75)])])
        mine = [q for q in made.saved() if q["player_name"] == "Fulham Player9"]
        self.assertEqual([(q["odds_decimal"], q["captured_at"]) for q in mine], [(2.75, "2026-12-12T09:10:00Z")])
        self.assertIn("Somebody", [q["player_name"] for q in made.saved()])
        self.assertNotIn("Long Gone", [q["player_name"] for q in made.saved()])       # latest prices only: a played match's prices go
        self.assertEqual(made.players()["Fulham Player9"]["bookmakerOdds"], 2.75)

    def test_a_match_that_is_not_in_the_line_up_files_or_not_ours_is_left_out_and_counted(self):
        made = self.root()
        receipt = made.add([entry(home="Leeds", away="Everton"), entry(competition="UEFA Champions League"),
                            entry(kickoff="2026-12-12T09:00:00Z", read="2026-12-12T07:00:00Z"), entry(read="2026-12-12T16:00:00Z")])
        self.assertEqual(receipt["prices"], 0)
        self.assertEqual(receipt["left_out"], {"fixture_not_in_line_up_files": 1, "competition_not_on_the_board": 1, "already_kicked_off": 1, "not_a_pre_match_read": 1})
        self.assertFalse((made.root / "data/goalscorer/bet365-latest-quotes.json").exists())

    def test_a_club_spelt_differently_is_found_by_kick_off_time_and_the_other_club(self):
        made = self.root([lineup(home="Harbour Town", away="Brentford"), lineup(home="Leeds", away="Everton")])
        receipt = made.add([entry(home="HT United", away="Brentford", players=[dict(name="Brentford Player10", team="away", odds=2.1)])])
        self.assertEqual(receipt["fixtures_matched"], 1)
        self.assertEqual(made.saved()[0]["home_team"], "Harbour Town")

    def test_impossible_prices_and_a_missing_file_change_nothing(self):
        made = self.root()
        receipt = made.add([entry(players=[dict(name="Fulham Player9", team="home", odds=1.0), dict(name="", team="home", odds=3.0), dict(name="Fulham Player8", team="home", odds=True)])])
        self.assertEqual((receipt["status"], receipt["prices"]), ("NO_PRICES", 0))
        self.assertEqual(scorers.add_prices(made.root / "absent.json", root=made.root, now=NOW)["status"], "NO_FILE")


if __name__ == "__main__":
    unittest.main()
