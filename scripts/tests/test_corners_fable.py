import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import corners_fable as C

BETA = [-0.026, 0.334, 0.370, 0.153, -0.122, 0.242, 0.265]


def rows(n=30, corners=("6", "4"), shots=("15", "10"), year=2025, home="Harbour Town", away="Avon Rovers"):
    """Football-data result rows for one pairing, played every few days."""
    out = []
    for i in range(n):
        out.append({"Date": f"{(i % 28) + 1:02d}/{9 + i // 28:02d}/{year}", "HomeTeam": home, "AwayTeam": away,
                    "HC": corners[0], "AC": corners[1], "HS": shots[0], "AS": shots[1], "FTHG": "1", "FTAG": "0"})
    return out


class History(unittest.TestCase):
    def test_a_season_file_becomes_dated_matches_with_corners_and_shots(self):
        matches = C.read_season(rows(2), "epl", "2025-2026")
        self.assertEqual(matches[0]["date"], "2025-09-01")
        self.assertEqual(matches[0]["home"], {"tid": "epl|Harbour Town", "name": "Harbour Town", "corners": 6, "shots_taken": 15})
        self.assertEqual(matches[0]["away"]["corners"], 4)

    def test_a_fixture_without_corner_counts_is_left_out(self):
        unplayed = rows(1) + [{"Date": "20/09/2025", "HomeTeam": "Harbour Town", "AwayTeam": "Avon Rovers", "HC": "", "AC": "", "HS": "", "AS": ""}]
        self.assertEqual(len(C.read_season(unplayed, "epl", "2025-2026")), 1)


class Model(unittest.TestCase):
    def form(self, **kwargs):
        return C.Form(C.read_season(rows(60, **kwargs), "epl", "2025-2026"), 3, 240)

    def test_the_match_mean_is_the_sum_of_the_two_team_means(self):
        form = self.form()
        day = 739600
        home, away = "epl|Harbour Town", "epl|Avon Rovers"
        total = form.match_mean(home, away, day, 1.6, 1.1, BETA)
        each = form.team_mean(home, away, "home", day, 1.6, 1.1, BETA) + form.team_mean(away, home, "away", day, 1.1, 1.6, BETA)
        self.assertAlmostEqual(total, each, places=9)
        self.assertGreater(total, 8)
        self.assertLess(total, 12)

    def test_a_side_that_shoots_more_is_given_more_corners(self):
        quiet, busy = self.form(shots=("15", "10")), self.form(shots=("15", "10"))
        # same corner history; the busy version saw the home side outshoot its own expectation late on
        late = C.read_season(rows(60) + rows(6, shots=("26", "10"), year=2026), "epl", "2025-2026")
        busy = C.Form(late, 3, 240)
        day = 740100
        args = ("epl|Harbour Town", "epl|Avon Rovers", "home", day, 1.5, 1.2, BETA)
        self.assertGreater(busy.team_mean(*args) / busy.corners.parts("epl|Harbour Town", "epl|Avon Rovers", "home", day)[0],
                           quiet.team_mean(*args) / quiet.corners.parts("epl|Harbour Town", "epl|Avon Rovers", "home", day)[0])

    def test_no_price_before_the_league_has_a_level(self):
        form = C.Form(C.read_season(rows(5), "epl", "2025-2026"), 3, 240)
        self.assertIsNone(form.match_mean("epl|Harbour Town", "epl|Avon Rovers", 739600, 1.5, 1.2, BETA))


class Lines(unittest.TestCase):
    def test_a_half_line_has_no_push_and_the_chances_add_to_one(self):
        over, push, under = C.chances(9.5, 10.2, 0.015)
        self.assertEqual(push, 0.0)
        self.assertAlmostEqual(over + under, 1.0, places=9)
        self.assertGreater(over, 0.5)

    def test_a_whole_line_pushes_on_the_exact_total(self):
        over, push, under = C.chances(10, 10.2, 0.015)
        exact = math.exp(C.SHOTS.nb_logpmf(10, 10.2, 0.015))
        self.assertAlmostEqual(push, exact, places=12)
        self.assertAlmostEqual(over + push + under, 1.0, places=9)

    def test_expected_return_counts_a_push_as_stake_back(self):
        self.assertAlmostEqual(C.expected_return(2.0, 0.45, 0.40), 0.05, places=12)

    def test_fair_price_on_a_whole_line_ignores_the_push(self):
        self.assertAlmostEqual(C.fair_price(0.45, 0.40), 1 + 0.40 / 0.45, places=12)


if __name__ == "__main__":
    unittest.main()
