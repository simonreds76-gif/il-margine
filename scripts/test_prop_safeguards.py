import json
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from football_identity_review import prepare
from football_prop_names import apply_names
from football_prop_projection import archive_fixtures

class Safeguards(unittest.TestCase):
    def test_registry_links_are_source_ids_only_with_two_way_uniqueness(self):
        people={"p":{"id":"p","ids":{"feed":10},"status":"confirmed","name":"M A",
                     "clubs":[dict(club="h",status="confirmed",how="squad list",to=None,**{"from":"2026-01-01"})]}}
        row=dict(source="statshub",event="e",kickoff="2026-12-10T10:00:00Z",home="h",away="a",
                 name="M A",club="h",source_id="7")
        apply_names(people,{},[row],[],"2026-12-10")
        self.assertEqual(people["p"]["ids"]["statshub"],"7")
        self.assertEqual(people["p"]["links"]["statshub"]["status"],"probable")
        results=apply_names(people,{},[row,dict(row,source_id="8")],[],"2026-12-10")
        self.assertNotIn("statshub",people["p"]["ids"])
        self.assertTrue(all(r["status"]=="review" for r in results))

    def test_board_review_dates_serialize(self):
        now=datetime(2026,12,10,tzinfo=timezone.utc)
        row={"kind":"paddy-power-player","managed_by":"prop-names","fixtures":{"e":"2026-12-11T12:00:00Z"}}
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            report,_,_=prepare(p,p,{},{},{"item":row},{},now)
        self.assertIn("2026-12-11T12:00:00+00:00",json.dumps(report))

    def test_held_missing_pointer_and_forthcoming_unverified_body_cannot_fall_back(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            game=dict(id="9",kickoff="2026-12-11T15:00:00Z",home="h",away="a",sheet=None)
            rows=archive_fixtures(p,[game],{1:"h",2:"a"},{},{"bad-sheet/9":{"active_failure":True}})
            self.assertEqual(rows[0]["error"],"held-sheet")
            f=p/"match-evidence-v1/fixtures/9/current.json"
            f.parent.mkdir(parents=True)
            f.write_text(json.dumps({"fixture":{"id":9,"event_date":game["kickoff"],"home_team_id":1,"away_team_id":2},
                                     "lineup_stages":{"confirmed":{"path":"bad"}}}))
            rows=archive_fixtures(p,[game],{1:"h",2:"a"},{},{})
            self.assertEqual(rows[0]["error"],"held-sheet")
