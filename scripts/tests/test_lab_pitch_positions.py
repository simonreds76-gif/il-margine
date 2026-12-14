"""Confirmed Fair Odds Lab line-ups take their pitch positions from the PitchAPI sheet.

14 Dec 2026, Atalanta v Genoa: the private feed confirmed the eleven at 16:54 with roles only
(no positions), PitchAPI confirmed the same names at 17:09 with position codes, and because the
names agreed nothing copied PitchAPI's positions across. The pitch view had no positions.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lineup_cross_check as CHECK

HOME = [("Marco Sportiello", 11), ("Raoul Bellanova", 32), ("Thomas Kristensen", 34), ("Giorgio Scalvini", 36),
        ("Davide Zappacosta", 38), ("Franck Kessié", 64), ("Mario Pašalić", 66), ("Eljif Elmas", 83),
        ("Charles De Ketelaere", 85), ("Nicola Zalewski", 87), ("Nikola Krstović", 115)]


def board_side(rows):
    roles = ["GK"] + ["DEF"] * 4 + ["MID"] * 5 + ["FW"]
    return [dict(name=n, line_index=-1, position_id="", role_group=r) for (n, _), r in zip(rows, roles)]


def fixture():
    return {"home_players": [n for n, _ in HOME], "away_players": [], "home_starters": board_side(HOME),
            "away_starters": [], "home_formation": "", "away_formation": ""}


def sheet(rows=HOME, formation="4-2-3-1"):
    return {"home": {"formation": formation, "starters": [dict(name=n, pos=p) for n, p in rows]}}


class Positions(unittest.TestCase):
    def test_board_without_positions_takes_them_from_the_pitchapi_sheet(self):
        placed = CHECK.with_sheet_positions(fixture(), sheet(), ["home"])
        spots = {p["name"]: (p["line_index"], p["slot_index"], p["position_id"]) for p in placed["home_starters"]}
        self.assertEqual(spots["Marco Sportiello"], (-1, 0, 11))
        self.assertEqual([n for n, s in sorted(spots.items(), key=lambda kv: kv[1][:2]) if s[0] == 0],
                         ["Davide Zappacosta", "Giorgio Scalvini", "Thomas Kristensen", "Raoul Bellanova"])
        self.assertEqual({s[0] for s in spots.values()}, {-1, 0, 1, 2, 3})
        self.assertEqual(spots["Nikola Krstović"][:2], (3, 0))
        self.assertEqual(placed["home_formation"], "4-2-3-1")
        # Roles and order on the board are kept.
        self.assertEqual([p["role_group"] for p in placed["home_starters"]][:2], ["GK", "DEF"])
        self.assertEqual(placed["home_players"], fixture()["home_players"])

    def test_existing_positions_are_not_replaced(self):
        f = fixture()
        f["home_starters"] = [dict(p, line_index=9, slot_index=9) for p in f["home_starters"]]
        self.assertEqual(CHECK.with_sheet_positions(f, sheet(), ["home"])["home_starters"], f["home_starters"])

    def test_a_different_eleven_or_missing_codes_changes_nothing(self):
        other = HOME[:-1] + [("Ademola Lookman", 115)]
        self.assertEqual(CHECK.with_sheet_positions(fixture(), sheet(other), ["home"]), fixture())
        no_codes = [(n, None) for n, _ in HOME]
        self.assertEqual(CHECK.with_sheet_positions(fixture(), sheet(no_codes), ["home"]), fixture())

    def test_names_match_without_accents(self):
        plain = [("Franck Kessie" if n == "Franck Kessié" else n, p) for n, p in HOME]
        placed = CHECK.with_sheet_positions(fixture(), sheet(plain), ["home"])
        self.assertEqual({p["name"]: p["line_index"] for p in placed["home_starters"]}["Franck Kessié"], 1)

    def test_genoa_short_names_match_and_the_shape_follows_the_positions(self):
        away = [("Justin Bijlow", 11), ("Kingsley Ehizibue", 33), ("Alessandro Marcandalli", 35), ("Johan Vásquez", 37),
                ("Mikael Egill Ellertsson", 62), ("Djibril Sow", 64), ("Morten Frendrup", 66), ("Mario Mitaj", 68),
                ("Junior Messias", 84), ("Hamed Traorè", 86), ("Milutin Osmajić", 105)]
        board = ["Justin Bijlow", "Kingsley Ehizibue", "Johan Vásquez", "Alessandro Marcandalli", "Mikael Ellertsson",
                 "Morten Frendrup", "Djibril Sow", "Hamed Junior Traoré", "Mario Mitaj", "Junior Messias", "Milutin Osmajić"]
        f = {"home_players": board, "home_starters": [dict(name=n, line_index=-1, position_id="", role_group="") for n in board],
             "home_formation": "4-4-2"}
        placed = CHECK.with_sheet_positions(f, sheet(away, "3-4-2-1"), ["home"])
        spots = {p["name"]: (p["line_index"], p["position_id"]) for p in placed["home_starters"]}
        self.assertEqual(spots["Mikael Ellertsson"], (1, 62))
        self.assertEqual(spots["Hamed Junior Traoré"], (2, 86))
        self.assertEqual(placed["home_formation"], "3-4-2-1")
        self.assertTrue(all(p["position_source"] == "PitchAPI" for p in placed["home_starters"]))


if __name__ == "__main__":
    unittest.main()
