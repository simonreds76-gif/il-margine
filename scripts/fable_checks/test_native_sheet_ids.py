import unittest
from fable_dataset import sheet_id_evidence

class NativeSheetIDs(unittest.TestCase):
    def test_requires_exact_fixture_side_name_and_independent_native_id(self):
        stats={"event_id":8,"average_positions":{"home":[{"name":"D. Grey","player_id":4}],
                                                  "away":[{"name":"A B","player_id":9}]}}
        players={"event_id":8,"player_stats":[{"event_id":8,"player_id":4,"team_id":1},{"event_id":8,"player_id":9,"team_id":2}]}
        roster={"home":[[None,"D. Grey"]],"away":[[9,"A B"]]}
        self.assertEqual(sheet_id_evidence(8,1,2,roster,stats,players),{"home":[[4,"D. Grey"]],"away":[]})
        self.assertFalse(sheet_id_evidence(7,1,2,roster,stats,players))
        players["player_stats"][0]["team_id"]=2
        self.assertEqual(sheet_id_evidence(8,1,2,roster,stats,players)["home"],[])
        players["player_stats"][0]["team_id"]=1
        stats["average_positions"]["home"].append({"name":"D. Grey","player_id":10})
        self.assertEqual(sheet_id_evidence(8,1,2,roster,stats,players)["home"],[])
