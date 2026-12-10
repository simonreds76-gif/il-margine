import unittest
from football_shots_extract import shot_counts, outcome, market_quotes, verified_roster
class ExtractTest(unittest.TestCase):
    def test_exact_fixture_side_player_and_measured_stats(self):
        r={"event_id":7,"player_id":19,"team_id":2,"total_shots":0,"shots_on_target":0,"minutes_played":15}
        self.assertEqual(shot_counts(7, {2,3},r), (19,2,15,0,0))
        for changes in ({"event_id":8},{"team_id":4},{"player_id":None},{"total_shots":None},{"shots_on_target":1}):
            self.assertIsNone(shot_counts(7,{2,3},dict(r,**changes)))

    def test_outcome_uses_exact_player_and_club_and_native_fixture(self):
        facts={("m",19,2):(15,0,0)}
        self.assertEqual(outcome(facts,"m",19,2), (15,0,0))
        for key in (("other",19,2),("m",18,2),("m",19,3)):
            self.assertIsNone(outcome(facts,*key))

    def test_only_standard_markets_with_separate_sides(self):
        m={"name":"Player Shots","odds":[{"label":"A B","hdp":1.5,"over":"2","under":"1.91"}],"updatedAt":"2026-12-01T10:00:00Z"}
        self.assertEqual([(q["market"], q["direction"],q["price"]) for q in market_quotes(m)],
                         [("shots","over",2),("shots","under",1.91)])
        self.assertEqual(list(market_quotes(dict(m,name="Player Shots on Target Outside Box incl. Substitute"))),[])

    def test_either_wrong_side_or_partial_sheet_is_held(self):
        s={"event_id":7,"lineup_status":"confirmed","lineups":{
            "home":{"team_id":2,"players":[{"id":19,"name":"A B"}],"substitutes":[{"id":20,"name":"C D"}]},
            "away":{"team_id":3,"players":[{"id":1,"name":"E F"}]}}}
        self.assertEqual(verified_roster(7,2,3,s)["home"][-1], [20,"C D"])
        self.assertEqual(verified_roster(8,2,3,s),{})
        self.assertEqual(verified_roster(7,3,2,s),{})
        s["lineups"]["away"]["players"]=[]
        self.assertEqual(verified_roster(7,2,3,s),{})
