"""Cologne: the match calendar says "FC Cologne", PitchAPI says "1. FC Köln".

Mainz 2-2 FC Cologne (19 Dec 2026) was saved in PitchAPI but never paired with the
fixture, so the penalty job stalled and the hot live poll failed every run from 20 Dec 15:08 UK.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from penalty_weekly import aliases, saved_match


def event():
    comp = {"date": "2026-12-19T14:30Z", "competitors": [
        {"homeAway": "home", "score": "2", "team": {"id": "2950", "displayName": "Mainz", "name": "Mainz"}},
        {"homeAway": "away", "score": "2", "team": {"id": "122", "displayName": "FC Cologne", "name": "FC Cologne"}}]}
    return {"id": "2258730758104503824", "date": comp["date"], "competitions": [comp]}


def match():
    return {"status": "finished", "time_utc": "2026-12-19T14:30:00Z",
            "home": {"id": "h", "name": "Mainz 05", "score": 2},
            "away": {"id": "a", "name": "1. FC Köln", "score": 2}}


class CologneAlias(unittest.TestCase):
    def test_fc_cologne_is_also_koln(self):
        self.assertIn("koln", aliases({"id": "122", "displayName": "FC Cologne"}))

    def test_the_saved_pitchapi_match_is_paired_with_the_fixture(self):
        self.assertEqual(saved_match("bundesliga", event(), {"bundesliga": [match()]}), match())

    def test_other_clubs_still_need_their_own_name(self):
        other = dict(match(), away={"id": "a", "name": "Hertha BSC", "score": 2})
        self.assertIsNone(saved_match("bundesliga", event(), {"bundesliga": [other]}))


if __name__ == "__main__":
    unittest.main()
