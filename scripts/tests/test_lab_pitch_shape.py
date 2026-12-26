"""A projected eleven keeps its club's last league shape: formation, line and side-to-side slot."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import goalscorer_v3_board as B

# Schalke 04, 6 Dec 2026: the stored line-up as the match data holds it.
SCHALKE = [("Karius", 11), ("Ayhan", 33), ("Katic", 35), ("Kurucay", 37), ("Becker", 62), ("El-Faouzi", 64),
           ("Ljubicic", 66), ("Gosens", 68), ("Karaman", 84), ("Aouchiche", 86), ("Sylla", 105)]


def eleven(spots):
    return [dict(name=name, pos=pos) for name, pos in spots]


class PitchShapeTests(unittest.TestCase):
    def test_reported_formation_and_lines(self):
        formation, placed = B.pitch_shape(eleven(SCHALKE), "3-4-2-1")
        self.assertEqual(formation, "3-4-2-1")
        line = {p["name"]: p["line_index"] for p in placed}
        self.assertEqual(line["Karius"], -1)
        self.assertEqual([line[n] for n in ("Ayhan", "Becker", "Gosens", "Karaman", "Sylla")], [0, 1, 1, 2, 3])

    def test_left_side_comes_first_in_each_line(self):
        # Position codes run right (2) to left (8): Gosens is the left wing-back, Becker the right.
        _, placed = B.pitch_shape(eleven(SCHALKE), "3-4-2-1")
        slot = {p["name"]: p["slot_index"] for p in placed}
        self.assertEqual((slot["Gosens"], slot["Becker"]), (0, 3))
        self.assertEqual((slot["Aouchiche"], slot["Karaman"]), (0, 1))
        self.assertEqual(slot["Sylla"], 0)

    def test_wing_backs_join_a_back_five(self):
        spots = [("K", 11), ("CB1", 33), ("CB2", 35), ("CB3", 37), ("RWB", 51), ("LWB", 59),
                 ("M1", 74), ("M2", 75), ("M3", 76), ("S1", 104), ("S2", 106)]
        formation, placed = B.pitch_shape(eleven(spots), "5-3-2")
        line = {p["name"]: p["line_index"] for p in placed}
        self.assertEqual(formation, "5-3-2")
        self.assertEqual({line[n] for n in ("CB1", "RWB", "LWB")}, {0})
        self.assertEqual(line["M2"], 1)

    def test_missing_formation_is_read_from_the_position_codes(self):
        formation, _ = B.pitch_shape(eleven(SCHALKE), "")
        self.assertEqual(formation, "3-4-2-1")

    def test_unusable_data_gives_no_shape(self):
        self.assertIsNone(B.pitch_shape(eleven(SCHALKE[:10]), "3-4-2-1"))
        broken = eleven(SCHALKE); broken[5] = dict(name="El-Faouzi", pos=None)
        self.assertIsNone(B.pitch_shape(broken, "3-4-2-1"))
        self.assertIsNone(B.pitch_shape(eleven(SCHALKE), "4-4-1"))   # adds up to 9 outfield players


if __name__ == "__main__":
    unittest.main()
