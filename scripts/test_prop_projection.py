import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from football_prop_projection import archive_fixtures, load_projection, PROJECTION
from football_identity_evidence import packed

class ProjectionTest(unittest.TestCase):
    def test_newer_archived_confirmed_sheet_wins_and_a_held_one_fails_closed(self):
        import json
        with TemporaryDirectory() as t:
            root=Path(t)
            target=root/"match-evidence-v1/fixtures/9/current.json"
            target.parent.mkdir(parents=True)
            f={"id":9,"home_team_id":1,"away_team_id":2,"event_date":"2026-12-01T18:00:00Z"}
            target.write_text(json.dumps({"fixture":f}))
            old={"id":"9","home":"A","away":"B","kickoff":f["event_date"],"sheet":None}
            sides={"home":[1,[[31,"A B",None]]],"away":[2,[[32,"C D",None]]]}
            args=(root,[old],{1:"A",2:"B"},{"9":["2026-12-01",sides]})
            result=archive_fixtures(*args,{})[0]
            self.assertEqual(result["sheet"],{"A":[[31,"A B"]],"B":[[32,"C D"]]})
            self.assertEqual(archive_fixtures(*args,{"bad-sheet/9":{"active_failure":True}})[0]["error"],"held-sheet")

    def test_wrong_projection_is_not_an_empty_refresh(self):
        with TemporaryDirectory() as t:
            root=Path(t)
            path=root/PROJECTION
            path.parent.mkdir()
            path.write_bytes(packed({"version": 9, "names": [],"fixtures":[]}))
            with self.assertRaises(ValueError):
                load_projection(root)
