import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from identity_map import IdentityMap
from shots_fable_identity_shadow import Matchers, compare, match_inputs


def club(name, team_id, *, status="confirmed"):
    return {"name": name, "status": "confirmed", "current_league": "IML-0001",
            "ids": {"pitchapi": {"value": team_id, "status": status}}}


class Shadow(unittest.TestCase):
    def setUp(self):
        self.names = {"epl": {"t_home": "Home Town", "t_away": "Away Club"}}
        self.identity = IdentityMap({
            "version": 1, "players": {},
            "leagues": {"IML-0001": {"name": "Premier League", "country": "England", "status": "confirmed"}},
            "clubs": {"IMC-00001": club("Home Town", "t_home"),
                      "IMC-00002": club("Away Club", "t_away", status="probable")},
        })

    def test_probable_pitchapi_link_is_live_only(self):
        m = Matchers(self.identity, self.names)
        self.assertEqual(m.team_id("epl", "Home Town"), "t_home")
        self.assertIsNone(m.team_id("epl", "Away Club"))
        self.assertEqual(m.team_id("epl", "Away Club", mode="live"), "t_away")
        self.assertIsNone(m.team_id("ligue-1", "Home Town", mode="live"))

    def test_refuses_a_team_outside_the_archive_roster(self):
        self.identity = IdentityMap(dict(self.identity.data, clubs={
            **self.identity.data["clubs"], "IMC-00003": club("Outside Town", "t_outside")}))
        self.assertIsNone(Matchers(self.identity, self.names).team_id("epl", "Outside Town"))

    def test_same_unmatched_is_distinct_from_same_matched(self):
        summary, differences = compare(
            self.identity, self.names,
            {("epl", "Home Town"): 10, ("epl", "Away Club"): 2, ("epl", "Unknown"): 3})
        self.assertEqual(summary["confirmed-only"], {"same_match": 1, "both_unmatched": 1, "lost": 1})
        self.assertEqual(summary["live"], {"same_match": 2, "both_unmatched": 1})
        self.assertEqual(len(differences), 1)
        self.assertEqual(differences[0]["occurrences"], 2)

    def test_saved_input_fields_follow_the_market_lookups(self):
        row = {"competition": "Premier League", "home_team": "Home Town",
               "away_team": "Away Club", "team": "Home Town", "line": "2.5"}
        self.assertEqual(list(match_inputs([dict(row, market="MATCH_GOALS")], team_shots=False)),
                         [("epl", "Home Town"), ("epl", "Away Club")])
        self.assertEqual(len(list(match_inputs([dict(row, market="TEAM_SHOTS")], team_shots=True))), 3)
        self.assertEqual(list(match_inputs([dict(row, market="MATCH_GOALS", line="3.5")],
                                           team_shots=False)), [])
