import gzip
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gk_saves_fable as K

BETA = [-0.0774, 0.2326, 0.1946, 0.3193, -0.1077, 0.1804, 0.0885]


def raw_match(i, home_saved=3, away_saved=2):
    shot = lambda team, ev, xgot: {"ev": ev, "team": team, "xgot": xgot, "own": False}
    shots = ([shot("H", "AttemptSaved", 0.3)] * home_saved + [shot("H", "AttemptSaved", 0)] * 2 + [shot("H", "Goal", 0.8), shot("H", "Miss", 0)]
             + [shot("A", "AttemptSaved", 0.2)] * away_saved + [shot("A", "Post", 0)])
    side = lambda tid, name: {"id": tid, "name": name, "score": 1}
    line_up = lambda keeper: {"starters": [{"id": keeper, "name": keeper.title() + " Keeper", "pos": 11}, {"id": keeper + "2", "name": "Outfield", "pos": 32}]}
    return {"id": f"m{i:03d}", "date": f"2026-{8 + i // 28:02d}-{i % 28 + 1:02d}", "status": "finished", "home": side("H", "Harbour Town"), "away": side("A", "Avon Rovers"),
            "shots": shots, "lineups": {"home": line_up("home"), "away": line_up("away")},
            "players": [{"id": "home", "name": "Home Keeper", "s": {"saves": away_saved}}, {"id": "away", "name": "Away Keeper", "s": {"saves": home_saved}}]}


def folder(matches):
    path = Path(tempfile.mkdtemp())
    with gzip.open(path / "epl.json.gz", "wt") as handle:
        json.dump({"matches": {m["id"]: m for m in matches}}, handle)
    return path


class History(unittest.TestCase):
    def test_only_an_on_target_shot_that_is_not_a_goal_is_a_save(self):
        self.assertTrue(K.is_save({"ev": "AttemptSaved", "xgot": 0.3}))
        self.assertFalse(K.is_save({"ev": "AttemptSaved", "xgot": 0}))
        self.assertFalse(K.is_save({"ev": "Goal", "xgot": 0.9}))
        self.assertFalse(K.is_save({"ev": "AttemptSaved", "xgot": 0.3, "own": True}))

    def test_each_side_carries_its_saved_shots_all_shots_and_its_starting_keeper(self):
        match = K.load_league(folder([raw_match(0)]), "epl")[0]
        self.assertEqual((match["home"]["saved"], match["home"]["shots_all"], match["away"]["saved"], match["away"]["shots_all"]), (3, 7, 2, 3))
        self.assertEqual(match["home"]["keeper"], {"id": "home", "name": "Home Keeper", "saves": 2})

    def test_an_unfinished_match_is_left_out(self):
        self.assertEqual(K.load_league(folder([dict(raw_match(0), status="scheduled")]), "epl"), [])


class Model(unittest.TestCase):
    def form(self):
        return K.Form(K.load_league(folder([raw_match(i) for i in range(60)]), "epl"), 3, 240)

    def test_the_mean_follows_the_registered_formula(self):
        form, day = self.form(), 740000
        base, attack, defence = form.saved.parts("H", "A", "home", day)
        _, shot_attack, shot_defence = form.shots.parts("H", "A", "home", day)
        expected = base * math.exp(BETA[0] + BETA[1] * math.log(attack) + BETA[2] * math.log(defence) + BETA[3] * math.log(1.6) + BETA[4] * math.log(1.1)
                                   + BETA[5] * math.log(shot_attack) + BETA[6] * math.log(shot_defence))
        # the away goalkeeper faces the home side's shots
        self.assertAlmostEqual(form.saves_mean("A", "H", "away", day, 1.1, 1.6, BETA), expected, places=9)

    def test_a_keeper_facing_the_busier_attack_is_given_more_saves(self):
        form, day = self.form(), 740000
        self.assertGreater(form.saves_mean("A", "H", "away", day, 1.2, 1.2, BETA), form.saves_mean("H", "A", "home", day, 1.2, 1.2, BETA))

    def test_no_price_before_the_league_has_a_level(self):
        form = K.Form(K.load_league(folder([raw_match(i) for i in range(4)]), "epl"), 3, 240)
        self.assertIsNone(form.saves_mean("A", "H", "away", 740000, 1.2, 1.2, BETA))


if __name__ == "__main__":
    unittest.main()
