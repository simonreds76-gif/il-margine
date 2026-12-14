"""Hamburg: the match calendar says "Hamburg SV", PitchAPI and the private feed say "Hamburger SV".

Union Berlin 1-2 Hamburg (5 Dec 2026) could not be re-verified after the 13 Dec proof upgrade:
the saved PitchAPI match was never paired with the fixture, so the penalty job stalled and
failed every hourly run from 14 Dec evening.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from penalty_weekly import aliases, saved_match


def event():
    comp = {"date": "2026-12-05T14:30Z", "competitors": [
        {"homeAway": "home", "score": "1", "team": {"id": "598", "displayName": "1. FC Union Berlin", "name": "Union Berlin"}},
        {"homeAway": "away", "score": "2", "team": {"id": "127", "displayName": "Hamburg SV", "name": "Hamburg SV"}}]}
    return {"id": "4298907647161520885", "date": comp["date"], "competitions": [comp]}


def match():
    return {"status": "finished", "time_utc": "2026-12-05T14:30:00Z",
            "home": {"id": "h", "name": "1. FC Union Berlin", "score": 1},
            "away": {"id": "a", "name": "Hamburger SV", "score": 2}}


class HamburgAlias(unittest.TestCase):
    def test_hamburg_sv_is_also_hamburger_sv(self):
        self.assertIn("hamburger sv", aliases({"id": "127", "displayName": "Hamburg SV"}))

    def test_the_saved_pitchapi_match_is_paired_with_the_fixture(self):
        self.assertEqual(saved_match("bundesliga", event(), {"bundesliga": [match()]}), match())

    def test_other_clubs_still_need_their_own_name(self):
        other = dict(match(), away={"id": "a", "name": "Hertha BSC", "score": 2})
        self.assertIsNone(saved_match("bundesliga", event(), {"bundesliga": [other]}))


if __name__ == "__main__":
    unittest.main()
