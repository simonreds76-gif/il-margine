import gzip
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fable_dataset import capture_rows, setup, store_offer, finish, observation

class DatasetTest(unittest.TestCase):
    def test_scratch_lives_on_disposable_drive(self):
        from fable_dataset import BUILD_SCRATCH
        self.assertEqual(BUILD_SCRATCH.parent,Path("D:/IlMargine/tmp"))

    def test_overlapping_sources_retain_separate_offers_and_missing_outcomes(self):
        db = sqlite3.connect(":memory:")
        setup(db)
        db.execute("insert into player_match values (?,?,?,?,?,?,?,?)", ("7",3,4,"P",1,0,0,42))
        row = dict(source="paddy-power",event="31",kickoff="2026-12-04T18:00:00Z",home="C",away="D",
                   name="Test Player",club=None,source_id=None,player="P",linked_club="C",reason="verified-sheet",
                   status="probable",fixture="7")
        q = dict(market="shots",line=1.5,direction="over",book="Paddy Power",price=2.0,captured="2026-12-04T17:30:00Z")
        store_offer(db,row,q,3,4)
        store_offer(db,row,q,3,4)
        store_offer(db,dict(row,source="statshub",event="x",fixture=None),q,3,4)
        finish(db)
        self.assertEqual(db.execute("select count(*) from offers").fetchone()[0],2)
        self.assertEqual(db.execute("select count(*) from joined_offers where shots=0").fetchone()[0],1)
        self.assertEqual(db.execute("select count(*) from confirmed_only").fetchone()[0],0)
        self.assertEqual(db.execute("select count(*) from offer_audit where shots is null").fetchone()[0],1)

    def test_native_observations_require_matching_route_provider_and_digest(self):
        import hashlib,zlib
        db=sqlite3.connect(":memory:")
        db.executescript("create table body(sha,raw); create table observation(id,provider,route,status,sha);")
        raw=b'{"event_id":7}'
        sha=hashlib.sha256(raw).hexdigest()
        db.execute("insert into body values(?,?)",(sha,zlib.compress(raw)))
        db.execute("insert into observation values(1,'x','/api/v2/events/7/lineups/',200,?)",(sha,))
        self.assertEqual(observation(db,1,"x","/api/v2/events/7/lineups/"),{"event_id":7})
        with self.assertRaises(ValueError):
            observation(db,1,"x","/api/v2/events/8/lineups/")
        db.execute("update body set raw=?",(zlib.compress(b'{}'),))
        with self.assertRaises(ValueError):
            observation(db,1,"x","/api/v2/events/7/lineups/")

    def test_input_columns_mapped_by_name_and_other_bookmakers_ignored(self):
        with TemporaryDirectory() as t:
            root=Path(t)
            month=root/"prices/odds-api-io/epl/2026-12.json.gz"
            month.parent.mkdir(parents=True)
            market={"name":"Player Shots","updatedAt":"2026-12-04T17:30:00Z",
                    "odds":[{"label":"Pat Fernández","hdp":0.5,"over":"2.10"}]}
            doc={"events":{"1":{"id":1,"date":"2026-12-04T18:00:00Z","home":"Home","away":"Away",
                                "books":{"Paddy Power":[market,{"name":"Player Props","odds":[
                                {"label":"Max Test (Player Shots Created)","over":"1.53","hdp":1.5}]}],"Another":[market]}}}}
            month.write_bytes(gzip.compress(json.dumps(doc).encode()))
            columns=["teamName","books","line","eventId","playerName","oddsType","statType","playerId"]
            sh={"source":"statshub prop screener (logged-in website)","at":"2026-12-04T17:30:00Z",
                "columns":columns,"fixtures":[dict(id=2,tournamentId=1,start=1796407200,home="Home",away="Away")],
                "rows":[["Home",{"Another":2.1},0.5,2,"Pat Fernandez","over","shots",77]]}
            (root/"statshub-props-test.json.gz").write_bytes(gzip.compress(json.dumps(sh).encode()))
            rows=list(capture_rows(root,root,lambda scope,name:name))
            self.assertEqual([(r["source"],q["book"]) for r,q in rows if q],
                             [("paddy-power","Paddy Power"),("statshub","Another")])
            self.assertIn("Max Test",[r["name"] for r,q in rows if not q])
