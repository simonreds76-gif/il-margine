"""Espanyol v Celta, 14 Dec 2026: official elevens with no roles on the Fair Odds Lab pitch.

The private feed (18:54) and StatsHub (19:09) both confirmed the same two elevens, but the cross-check
could not pair "R. Fernández" and "M. Fernández" with Roberto and Marcos Fernández, so the match stayed
"expected". PitchAPI only ever had its predicted sheet (still predicted at 19:56), with four Espanyol and
three Celta starters different, so no roles were drawn.
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as BOARD
import lineup_cross_check as CHECK

KICKOFF = "2026-12-14T20:00:00+00:00"
HOME = [("Ángel Fortuño", "GK"), ("Clemens Riedel", "DEF"), ("Vanja Drkušić", "DEF"), ("Quilindschy Hartman", "DEF"),
        ("Alejandro Santiago Vargas", "MID"), ("Javier Hernández", "MID"), ("Edu Expósito", "MID"), ("Bryan Zaragoza", "MID"),
        ("Roger Hinojo", "MID"), ("Roberto Fernández", "FW"), ("Marcos Fernández", "FW")]
AWAY = [("Ionuț Radu", "GK"), ("Javi Rodríguez", "DEF"), ("Yoel Lago", "DEF"), ("Marcos Alonso", "DEF"), ("Javier Rueda", "MID"),
        ("Hugo Burcio", "MID"), ("Aleix Febas", "MID"), ("Javi Galán", "MID"), ("Ferrán Jutglà", "FW"), ("Pablo Durán", "FW"),
        ("Hugo Álvarez", "FW")]
HUB_HOME = ["V. Drkušić", "E. Expósito", "A. Fortuno", "Q. Hartman", "B. Zaragoza", "M. Fernández", "R. Hinojo", "C. Riedel",
            "J. Hernández", "R. Fernández", "A. S. Vargas"]
HUB_AWAY = ["Y. Lago", "I. Radu", "M. Alonso", "A. Febas", "H. Álvarez", "J. Galán", "J. Rodríguez", "H. Burcio", "F. Jutglà",
            "J. Rueda", "P. Durán"]
# PitchAPI's predicted sheet, as saved at 19:55.
PREDICTED_HOME = [("Ángel Fortuño", 11), ("Clemens Riedel", 33), ("Vanja Drkušić", 35), ("Leandro Cabrera", 37),
                  ("Alejandro Santiago", 71), ("Javi Hernández", 73), ("Edu Expósito", 75), ("Pol Lozano", 77),
                  ("Tyrhys Dolan", 79), ("Roberto Fernández", 104), ("Pere Milla", 106)]
PREDICTED_AWAY = [("Ionuț Radu", 11), ("Javi Rodríguez", 33), ("Yoel Lago", 35), ("Marcos Alonso", 37), ("Javier Rueda", 72),
                  ("Aleix Febas", 74), ("Ilaix Moriba", 76), ("Sergio Carreira", 78), ("Hugo Álvarez", 103),
                  ("Ferrán Jutglà", 105), ("Williot Swedberg", 107)]


def board_fixture():
    out = dict(fixture_id="m-1", match_date="2026-12-14", kickoff_utc=KICKOFF, home_team="Espanyol", away_team="Celta Vigo",
               lineup_type="standard", home_status="Confirmed Lineup", away_status="Confirmed Lineup",
               observed_at="2026-12-14T19:24:09+00:00", changed_at="2026-12-14T19:24:09+00:00")
    for side, rows in (("home", HOME), ("away", AWAY)):
        out[side + "_players"] = [n for n, _ in rows]
        out[side + "_starters"] = [dict(name=n, role_group=r, line_index=-1, position_id="") for n, r in rows]
        out[side + "_formation"], out[side + "_subs"] = "", []
    return out


def confirmed_sheet(home, away, **extra):
    side = lambda names, team: dict(team_id=team, confirmed=True, type="confirmed", starters=[dict(name=n) for n in names])
    return dict(league="la-liga", home_team="Espanyol", away_team="Celta Vigo", time_utc=KICKOFF,
                home=side(home, "h"), away=side(away, "a"), **extra)


def predicted_sheet(home=PREDICTED_HOME, away=PREDICTED_AWAY, confirmed=False):
    side = lambda rows, team, shape: dict(team_id=team, name=team, confirmed=confirmed, type="standard" if confirmed else "predicted",
                                         formation=shape, starters=[dict(id="p" + str(i), name=n, pos=p) for i, (n, p) in enumerate(rows)])
    return dict(league="la-liga", match_id="m_0c0TBD", time_utc="2026-12-14T20:00:00Z", home_team="Espanyol", away_team="Celta Vigo",
                fetched_at="2026-12-14T19:55:57Z", home=side(home, "t_h", "3-5-2"), away=side(away, "t_a", "3-4-3"))


class SameSurname(unittest.TestCase):
    def test_initials_tell_two_fernandez_apart(self):
        self.assertEqual(CHECK._unmatched([n for n, _ in HOME], HUB_HOME), 0)
        self.assertEqual(CHECK._unmatched(HUB_HOME, [n for n, _ in HOME]), 0)

    def test_an_initial_that_fits_two_players_still_does_not_match(self):
        feed = ["Roberto Fernández", "Roger Fernández"]
        self.assertEqual(CHECK._unmatched(feed, ["R. Fernández", "Somebody Else"]), 2)

    def test_a_different_first_initial_is_a_different_player(self):
        self.assertEqual(CHECK._unmatched(["Marcos Fernández"], ["R. Fernández"]), 1)


class PredictedPositions(unittest.TestCase):
    def place(self, sheet=None, fixture=None):
        return CHECK.with_predicted_positions(fixture or board_fixture(), sheet or predicted_sheet(), ["home", "away"])

    def test_kept_players_keep_their_codes_and_newcomers_take_the_replaced_spot(self):
        placed = self.place()
        codes = {p["name"]: p["position_id"] for p in placed["home_starters"]}
        self.assertEqual(codes["Clemens Riedel"], 33)
        self.assertEqual(codes["Javier Hernández"], 73)               # Javi Hernández on the sheet
        self.assertEqual(codes["Alejandro Santiago Vargas"], 71)      # Alejandro Santiago on the sheet
        self.assertEqual(codes["Quilindschy Hartman"], 37)            # Cabrera's spot
        self.assertEqual(codes["Marcos Fernández"], 106)              # Milla's spot
        self.assertEqual({codes["Bryan Zaragoza"], codes["Roger Hinojo"]}, {77, 79})
        self.assertEqual(placed["home_formation"], "3-5-2")
        self.assertEqual(placed["away_formation"], "3-4-3")
        away = {p["name"]: p["position_id"] for p in placed["away_starters"]}
        self.assertEqual(away["Pablo Durán"], 107)
        self.assertEqual({away["Hugo Burcio"], away["Javi Galán"]}, {76, 78})
        for side in ("home", "away"):
            rows = placed[side + "_starters"]
            self.assertTrue(all(p["position_source"] == "PitchAPI estimated" for p in rows))
            self.assertEqual(len({(p["line_index"], p["slot_index"]) for p in rows}), 11)

    def test_roles_that_do_not_fit_the_freed_spots_change_nothing(self):
        fixture = board_fixture()
        fixture["home_starters"][3]["role_group"] = "FW"            # Hartman as a forward: Cabrera's defender spot does not fit
        placed = self.place(fixture=fixture)
        self.assertEqual(placed["home_starters"], fixture["home_starters"])
        self.assertTrue(all(p.get("position_source") == "PitchAPI estimated" for p in placed["away_starters"]))

    def test_more_than_four_changes_is_too_far_from_the_sheet(self):
        far = PREDICTED_HOME[:6] + [("Other " + str(i), p) for i, (_, p) in enumerate(PREDICTED_HOME[6:])]
        placed = self.place(predicted_sheet(home=far))
        self.assertEqual(placed["home_starters"], board_fixture()["home_starters"])

    def test_a_side_that_already_has_positions_is_left_alone(self):
        fixture = board_fixture()
        fixture["home_starters"] = [dict(p, line_index=0, slot_index=i) for i, p in enumerate(fixture["home_starters"])]
        self.assertEqual(self.place(fixture=fixture)["home_starters"], fixture["home_starters"])


class Board(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        base = self.root / "data/goalscorer"
        base.mkdir(parents=True)
        (base / "la-liga-confirmed-lineups.json").write_text(json.dumps({"fixtures": [board_fixture()]}))
        (base / "feed-event-lineups.json").write_text(json.dumps({"fixtures": [
            confirmed_sheet([n for n, _ in HOME], [n for n, _ in AWAY], fixture_id="m-1")]}))
        (base / "statshub-upcoming-lineups.json").write_text(json.dumps({"fixtures": [
            confirmed_sheet(HUB_HOME, HUB_AWAY, fixture_id="m-1")]}))
        self.base = base

    def build(self, sheet):
        (self.base / "pitchapi-upcoming-lineups.json").write_text(json.dumps({"fixtures": [sheet]}))
        with redirect_stdout(io.StringIO()):
            return BOARD.build_board(self.root, datetime(2026, 12, 14, 19, 30, tzinfo=timezone.utc))["fixtures"][0]

    def test_two_confirmed_sources_make_it_confirmed_with_estimated_roles(self):
        built = self.build(predicted_sheet())
        self.assertEqual(built["lineupStatus"], "confirmed")
        self.assertTrue(built["positionsEstimated"])
        for team, shape in zip(built["teams"], ("3-5-2", "3-4-3")):
            self.assertEqual(team["formation"], shape)
            self.assertEqual(team["formationSource"], "pitchapi-estimated")
            self.assertTrue(all(p["lineIndex"] is not None and p["slotIndex"] is not None for p in team["players"]))

    def test_pitchapis_confirmed_sheet_still_gives_exact_roles(self):
        exact_home = [(n, p) for (n, _), (_, p) in zip(HOME, PREDICTED_HOME)]
        exact_away = [(n, p) for (n, _), (_, p) in zip(AWAY, PREDICTED_AWAY)]
        built = self.build(predicted_sheet(exact_home, exact_away, confirmed=True))
        self.assertEqual(built["lineupStatus"], "confirmed")
        self.assertFalse(built["positionsEstimated"])
        self.assertEqual([t["formationSource"] for t in built["teams"]], ["pitchapi", "pitchapi"])


if __name__ == "__main__":
    unittest.main()


class AfterKickoff(unittest.TestCase):
    """PitchAPI is asked again for up to 15 minutes after kick-off while its sheet is still predicted."""

    def setUp(self):
        import pitchapi_upcoming_lineups as F
        self.F = F
        self.fixture = dict(fixture_id="m-1", match_date="2026-12-14", kickoff_utc=KICKOFF, home_team="Espanyol", away_team="Celta Vigo")
        self.saved = predicted_sheet()
        self.saved["home"]["starters"] = [dict(id=r["id"], name=r["name"], pos=r["pos"]) for r in self.saved["home"]["starters"]]
        self.saved["away"]["starters"] = [dict(id=r["id"], name=r["name"], pos=r["pos"]) for r in self.saved["away"]["starters"]]
        self.calls = []
        confirmed = {side: dict(confirmed=True, lineup_type="standard", formation=self.saved[side]["formation"],
                                starters=self.saved[side]["starters"], subs=[]) for side in ("home", "away")}

        def get(path, **params):
            self.calls.append(path)
            return confirmed if path == "/matches/m_0c0TBD/lineups" else []
        self.get = get

    def run_at(self, minute, saved=None):
        now = datetime(2026, 12, 14, 20, minute, tzinfo=timezone.utc)
        return self.F.collect([("la-liga", self.fixture)], self.get, now, [saved or self.saved], scope={"m-1"})

    def test_the_saved_match_is_asked_for_directly_after_kick_off(self):
        out = self.run_at(10)
        self.assertEqual(self.calls, ["/matches/m_0c0TBD/lineups"])        # no "upcoming" listing after kick-off
        self.assertTrue(out[0]["home"]["confirmed"] and out[0]["away"]["confirmed"])
        self.assertEqual(out[0]["home"]["team_id"], "t_h")

    def test_not_after_fifteen_minutes(self):
        self.assertEqual(self.run_at(16), [self.saved])
        self.assertEqual(self.calls, [])

    def test_a_confirmed_sheet_is_not_asked_for_again(self):
        done = json.loads(json.dumps(self.saved))
        for side in ("home", "away"):
            done[side]["confirmed"] = True
        self.assertEqual(self.run_at(5, done), [done])
        self.assertEqual(self.calls, [])


class PrematchRunner(unittest.TestCase):
    def test_pitchapi_step_covers_started_fixtures_then_pricing_scope_is_restored(self):
        import os
        import goalscorer_prematch as RUN
        seen = []

        class Pitch:
            @staticmethod
            def main():
                seen.append(json.loads(os.environ[RUN.SCOPE_ENV]))
        due = [("la-liga", {"fixture_id": "started"}), ("epl", {"fixture_id": "later"})]
        from unittest.mock import patch
        with patch.dict(os.environ):
            RUN.pitch_refresh(Pitch, due, [due[1]])
            self.assertEqual(json.loads(os.environ[RUN.SCOPE_ENV]), ["later"])
        self.assertEqual(seen, [["later", "started"]])


class ShortFirstName(unittest.TestCase):
    """Hull v Tottenham, 14 Dec 2026: PitchAPI's confirmed sheet said "Andrew Robertson", the board "Andy Robertson",
    so none of the Tottenham eleven got a position."""

    BOARD = [("Antonín Kinský", "GK"), ("Pedro Porro", "DEF"), ("Tosin Adarabioyo", "DEF"), ("Micky van de Ven", "DEF"),
             ("Andy Robertson", "DEF"), ("Archie Gray", "MID"), ("James Maddison", "MID"), ("Rodrigo Bentancur", "MID"),
             ("Mohammed Kudus", "MID"), ("Dominic Solanke", "FW"), ("Luca Williams-Barnett", "MID")]
    SHEET = [("Antonín Kinský", 11), ("Pedro Porro", 32), ("Tosin Adarabioyo", 34), ("Micky van de Ven", 36),
             ("Andrew Robertson", 38), ("Archie Gray", 64), ("Rodrigo Bentancur", 66), ("Mohammed Kudus", 83),
             ("James Maddison", 85), ("Lucá Williams-Barnett", 87), ("Dominic Solanke", 115)]

    def test_same_surname_and_first_letter_pairs_a_short_first_name(self):
        fixture = {"away_starters": [dict(name=n, role_group=r, line_index=-1, position_id="") for n, r in self.BOARD]}
        sheet = {"away": {"formation": "4-2-3-1", "starters": [dict(name=n, pos=p) for n, p in self.SHEET]}}
        placed = CHECK.with_sheet_positions(fixture, sheet, ["away"])
        codes = {p["name"]: p.get("position_id") for p in placed["away_starters"]}
        self.assertEqual(codes["Andy Robertson"], 38)
        self.assertEqual(placed["away_formation"], "4-2-3-1")
