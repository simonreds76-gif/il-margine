import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as BOARD
import goalscorer_v3 as L
import goalscorer_v3_board as B

ROLES = ["GK", "CB", "CB", "FB", "FB", "DM", "CM", "CM", "W", "W", "ST"]
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def played(mid, date, home="H", away="A"):
    def side(tid, base):
        starters = [dict(pid=f"{tid}{i}", name=f"{tid} Player{i}", role=r, minutes=90, goals=0, npxg=base * i / 10, shots=i // 3, npg=0)
                    for i, r in enumerate(ROLES)]
        subs = [dict(pid=f"{tid}s", name=f"{tid} Bench", minutes=30, goals=0, npxg=0.05, shots=1)]
        return dict(tid=tid, name={"H": "Harbour Town", "A": "Avon Town"}.get(tid, tid), score=1, starters=starters, subs=subs, og_for=0, pen_goals=0, npxg=sum(p["npxg"] for p in starters + subs))
    return dict(id=mid, league="epl", date=date, home=side(home, 0.3), away=side(away, 0.2), pens=[(f"{home}10", home, True)], goalmin=[30, 70])


def history():
    return [played(f"m{i}", f"2026-11-{i + 1:02d}") for i in range(12)]


def fixture(kind="standard", home_names=None):
    home_names = home_names or [f"H Player{i}" for i in range(11)]
    away_names = [f"A Player{i}" for i in range(11)]
    group = lambda i: "GK" if i == 0 else "DEF" if i < 5 else "MID" if i < 8 else "FWD"
    return dict(lineup_type=kind, match_date="2026-12-12", kickoff_utc="2026-12-12T15:00:00+00:00", home_team="Harbour Town FC", away_team="Avon Town",
                home_formation="4-3-3", away_formation="4-3-3", home_players=home_names, away_players=away_names,
                home_starters=[dict(name=n, role_group=group(i)) for i, n in enumerate(home_names)],
                away_starters=[dict(name=n, role_group=group(i)) for i, n in enumerate(away_names)])


LINES = {("epl", "H", "A"): (1.8, 1.0, "2026-12-12T09:40")}


def price(fx, lines=LINES, matches=None):
    return B.forecast_fixture(fx, "epl", matches or history(), lines, NOW)


class Roles(unittest.TestCase):
    def test_a_player_takes_the_role_he_has_started_in_most_lately(self):
        matches = history()
        for m in matches[-9:]:
            m["home"]["starters"][5]["role"] = "ST"       # the holding midfielder has been playing up front
        self.assertEqual(B.usual_roles(matches, NOW.date().toordinal())["H5"], "ST")

    def test_a_player_never_seen_takes_the_base_role_of_his_line(self):
        rows, _ = price(fixture(home_names=[f"H Player{i}" for i in range(10)] + ["Brand New Striker"]))
        new = next(r for r in rows if r["player_name"] == "Brand New Striker")
        self.assertTrue(new["limited_data"])
        self.assertEqual(new["rate_basis"], "role_baseline")
        self.assertGreater(new["probability"], 0)


class Names(unittest.TestCase):
    def test_accents_and_word_order_do_not_stop_a_match(self):
        squad = {"p1": "Antonín Kinský", "p2": "Pedro Porro", "p3": "Son Heung-min"}
        self.assertEqual(B.find_player("Antonin Kinsky", squad), "p1")
        self.assertEqual(B.find_player("Heung-min Son", squad), "p3")

    def test_two_possible_players_means_no_match(self):
        self.assertIsNone(B.find_player("Silva", {"p1": "Bernardo Silva", "p2": "David Silva"}))


class Forecasts(unittest.TestCase):
    def test_every_outfield_starter_is_priced_and_goalkeepers_are_not(self):
        rows, reason = price(fixture())
        self.assertEqual((len(rows), reason), (20, ""))
        self.assertNotIn("H Player0", [r["player_name"] for r in rows])
        self.assertTrue(all(0 < r["probability"] < 1 for r in rows))

    def test_rows_carry_what_the_board_checks_before_showing_a_price(self):
        fx = fixture()
        rows, _ = price(fx)
        row = next(r for r in rows if r["player_name"] == "H Player10")
        self.assertEqual(row["lineup_fingerprint"], BOARD.fingerprint(fx))
        self.assertEqual((row["method"], row["allocation_status"], row["trust_tier"]), ("model", "expected_roster", "T1"))   # no second source yet
        self.assertEqual((row["home_team"], row["away_team"], row["player_team"], row["match_date"]), ("Harbour Town FC", "Avon Town", "Harbour Town FC", "2026-12-12"))
        self.assertEqual(row["model_version"], B.MODEL_VERSION)
        self.assertEqual(row["input_through"], "2026-11-12")
        self.assertAlmostEqual(row["probability"], 1 - 2.718281828459045 ** -(row["non_pen_lambda"] + row["penalty_lambda"]), places=9)

    def test_an_expected_eleven_is_marked_expected(self):
        rows, _ = price(fixture("predicted"))
        self.assertEqual({r["allocation_status"] for r in rows}, {"expected_roster"})

    def test_a_confirmed_eleven_is_marked_confirmed_only_when_the_team_sheet_agrees(self):
        status = lambda sheets: {r["allocation_status"] for r in B.forecast_many([("epl", fixture())], history(), LINES, NOW, None, sheets)[0][0]}
        self.assertEqual(status(sheet()), {"confirmed_roster"})
        self.assertEqual(status(None), {"expected_roster"})                                              # only our own source has it
        self.assertEqual(status(sheet(home_names={9: "Somebody Else"}, home_ids={9: "p_other"})), {"expected_roster"})   # the two differ

    def test_the_usual_taker_carries_most_of_the_penalty_part(self):
        rows, _ = price(fixture())
        home = [r for r in rows if r["player_team"] == "Harbour Town FC"]
        taker = max(home, key=lambda r: r["penalty_lambda"])
        self.assertEqual(taker["player_name"], "H Player10")
        self.assertGreater(taker["penalty_lambda"], 5 * sorted(r["penalty_lambda"] for r in home)[-2])

    def test_our_own_taker_list_decides_who_carries_the_penalty_part(self):
        takers = {"epl": {BOARD.norm("Harbour Town FC"): {"primary": "H Player8", "secondary": "H Player7"}}}
        rows, _ = B.forecast_many([("epl", fixture())], history(), LINES, NOW, takers)
        home = sorted((r for r in rows[0] if r["player_team"] == "Harbour Town FC"), key=lambda r: -r["penalty_lambda"])
        self.assertEqual([r["player_name"] for r in home[:2]], ["H Player8", "H Player7"])
        self.assertGreater(home[0]["penalty_lambda"], 5 * home[1]["penalty_lambda"])
        self.assertEqual((home[0]["penalty_basis"], home[2]["penalty_basis"]), ("club_taker_list", ""))

    def test_the_next_name_on_our_list_steps_up_when_the_first_is_not_starting(self):
        takers = {"epl": {BOARD.norm("Harbour Town FC"): {"primary": "Somebody Absent", "secondary": "H Player7"}}}
        rows, _ = B.forecast_many([("epl", fixture())], history(), LINES, NOW, takers)
        home = [r for r in rows[0] if r["player_team"] == "Harbour Town FC"]
        self.assertEqual(max(home, key=lambda r: r["penalty_lambda"])["player_name"], "H Player7")

    def test_without_a_list_entry_the_players_own_penalty_record_decides(self):
        rows, _ = B.forecast_many([("epl", fixture())], history(), LINES, NOW, {"epl": {}})
        home = [r for r in rows[0] if r["player_team"] == "Harbour Town FC"]
        top = max(home, key=lambda r: r["penalty_lambda"])
        self.assertEqual((top["player_name"], top["penalty_basis"]), ("H Player10", "penalty_record"))

    def test_no_match_odds_means_no_price(self):
        self.assertEqual(price(fixture(), lines={}), ([], "no_match_odds_yet"))

    def test_an_incomplete_eleven_is_not_priced(self):
        fx = fixture()
        fx["home_players"] = fx["home_players"][:10]
        self.assertEqual(price(fx), ([], "incomplete_lineup"))

    def test_an_unknown_club_is_not_priced(self):
        fx = fixture()
        fx["home_team"] = "Somewhere Else"
        self.assertEqual(price(fx), ([], "club_not_recognised"))

    def test_same_price_as_the_engine_gives_for_that_eleven(self):
        rows, _ = price(fixture())
        upcoming = played("next", "2026-12-12")
        upcoming.update(future=True, lines=(1.8, 1.0))
        direct = {r["name"]: r["p"] for r in L.run(history() + [upcoming], L.BOARD_VERSION) if r["fixture"] == "next"}
        for row in rows:
            self.assertAlmostEqual(row["probability"], direct[row["player_name"]], places=9)


def sheet(home_pos=None, home_names=None, home_ids=None):
    """PitchAPI's own team sheet for the fixture, as the fetch step saves it."""
    def side(tid, positions, names, ids):
        pos = positions or {}
        return dict(confirmed=True, type="confirmed", starters=[
            dict(id=(ids or {}).get(i, f"{tid}{i}"), name=(names or {}).get(i, f"{tid} Player{i}"), pos=pos.get(i, 11 if i == 0 else None)) for i in range(11)], subs=[])
    return {("epl", "H", "A"): dict(home=side("H", home_pos, home_names, home_ids), away=side("A", None, None, None))}


class Positions(unittest.TestCase):
    def price(self, sheets, fx=None, matches=None):
        rows, _ = B.forecast_many([("epl", fx or fixture())], matches or history(), LINES, NOW, None, sheets)
        return {r["player_name"]: r for r in rows[0]}

    def test_the_team_sheet_position_beats_the_usual_one(self):
        rows = self.price(sheet(home_pos={5: 104}))               # the holding midfielder is named up front tonight
        self.assertEqual((rows["H Player5"]["role"], rows["H Player5"]["position_basis"]), ("ST", "team_sheet"))
        self.assertEqual((rows["H Player6"]["role"], rows["H Player6"]["position_basis"]), ("CM", "usual_position"))

    def test_without_a_team_sheet_every_position_is_the_usual_one(self):
        rows = self.price(None)
        self.assertEqual({r["position_basis"] for r in rows.values()}, {"usual_position"})
        self.assertEqual(rows["H Player5"]["role"], "DM")

    def test_a_starter_missing_from_the_team_sheet_keeps_his_usual_position(self):
        rows = self.price(sheet(home_pos={5: 104}, home_names={5: "Somebody Else"}, home_ids={5: "p_other"}))   # the sheet starts another man
        self.assertEqual((rows["H Player5"]["role"], rows["H Player5"]["position_basis"]), ("DM", "usual_position"))

    def test_the_team_sheet_id_finds_a_player_whose_spelling_changed(self):
        fx = fixture(home_names=[f"H Player{i}" for i in range(9)] + ["Renamed Winger", "H Player10"])
        rows = self.price(sheet(home_names={9: "Renamed Winger"}), fx)        # same id H9 as in the history
        self.assertEqual((rows["Renamed Winger"]["source_player_id"], rows["Renamed Winger"]["limited_data"]), ("H9", False))

    def test_a_new_player_takes_the_team_sheet_position_not_the_base_of_his_line(self):
        fx = fixture(home_names=[f"H Player{i}" for i in range(10)] + ["Brand New Striker"])
        rows = self.price(sheet(home_pos={10: 84}, home_names={10: "Brand New Striker"}, home_ids={10: "p_new"}), fx)
        self.assertEqual((rows["Brand New Striker"]["role"], rows["Brand New Striker"]["position_basis"]), ("AM", "team_sheet"))

    def test_a_team_sheet_id_we_have_never_seen_does_not_cost_a_player_his_history(self):
        """If the sheet's ids were ever in another form, the name still finds the player; the sheet still gives the position."""
        ids = {i: f"other-{i}" for i in range(11)}
        rows = self.price(sheet(home_pos={5: 104}, home_ids=ids))
        self.assertEqual((rows["H Player5"]["source_player_id"], rows["H Player5"]["role"], rows["H Player5"]["position_basis"]), ("H5", "ST", "team_sheet"))
        self.assertFalse(rows["H Player10"]["limited_data"])


class Board(unittest.TestCase):
    """The public board's source: the old forecast file, or the new model's file once the board is switched."""

    def old_rows(self, fx):
        rows, _ = price(fx)
        return [dict(row, probability=0.5, model_version="old_model") for row in rows]

    def build(self, fx, old=None, new=None, switched=False):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            league = root / "data/goalscorer/epl"
            league.mkdir(parents=True)
            (root / "data/goalscorer/epl-confirmed-lineups.json").write_text(json.dumps({"fixtures": [fx]}))
            if old is not None:
                (league / "fair-odds-player-forecasts.json").write_text(json.dumps({"generated_at": "2026-12-12T10:00:00Z", "players": old}))
            if new is not None:
                (league / B.PREVIEW_FILE).write_text(json.dumps({"generated_at": "2026-12-12T10:00:00Z", "players": new}))
            if switched:
                (root / "data/goalscorer/board-model.json").write_text(json.dumps({"model": "goalscorer_v3"}))
            board = BOARD.build_board(root, NOW)
        match = next(f for f in board["fixtures"] if f["league"] == "epl")
        return {p["name"]: p for team in match["teams"] for p in team["players"]}

    def test_the_live_board_builder_shows_these_prices(self):
        fx = fixture()
        rows, _ = price(fx)
        players = self.build(fx, old=rows)
        striker, keeper = players["H Player10"], players["H Player0"]
        self.assertEqual(striker["modelVersion"], B.MODEL_VERSION)
        self.assertEqual(striker["pricingStatus"], "available")
        self.assertAlmostEqual(striker["fairOdds"], round(1 / next(r for r in rows if r["player_name"] == "H Player10")["probability"], 2))
        self.assertEqual(keeper["pricingStatus"], "goalkeeper_unpriced")

    def test_a_switched_board_shows_the_new_models_prices(self):
        fx = fixture()
        new, _ = price(fx)
        players = self.build(fx, old=self.old_rows(fx), new=new, switched=True)
        self.assertEqual({p["modelVersion"] for p in players.values() if p["modelProbability"]}, {B.MODEL_VERSION})
        self.assertNotEqual(players["H Player10"]["fairOdds"], 2.0)

    def test_until_the_board_is_switched_the_new_file_is_ignored(self):
        fx = fixture()
        new, _ = price(fx)
        players = self.build(fx, old=self.old_rows(fx), new=new, switched=False)
        self.assertEqual({p["modelVersion"] for p in players.values() if p["modelProbability"]}, {"old_model"})

    def test_a_fixture_the_new_model_has_not_priced_keeps_the_old_price(self):
        fx = fixture()
        players = self.build(fx, old=self.old_rows(fx), new=[], switched=True)
        self.assertEqual(players["H Player10"]["modelVersion"], "old_model")

    def test_a_fixture_priced_by_the_new_model_never_mixes_in_old_prices(self):
        fx = fixture()
        new, _ = price(fx)
        new = [row for row in new if row["player_name"] != "H Player10"]          # the new model has no price for him
        players = self.build(fx, old=self.old_rows(fx), new=new, switched=True)
        self.assertIsNone(players["H Player10"]["modelProbability"])
        self.assertEqual(players["H Player9"]["modelVersion"], B.MODEL_VERSION)


if __name__ == "__main__":
    unittest.main()
