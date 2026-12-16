import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import date
from types import SimpleNamespace
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tennis_pricing_context as c

class ContextTest(unittest.TestCase):
    def setUp(self):
        self.names={1:"A",2:"B",3:"C"}
        self.tours={10:{"court_id":"1"},11:{"court_id":"3"}}
    def game(self,w=1,l=2,tid=10,day="2026-10-19",result="6-3 6-3"):
        return dict(winner_id=w,loser_id=l,tour_id=tid,round_id=4,date=day,result=result)
    def run_records(self,games,alt=300):
        return c.compile_records(games,self.names,self.tours,{2},{(2,"Hard")},
            lambda t,d:(alt,"checked","club"),date(2026,10,20),
            lambda score:score=="6-3 6-3",lambda rnd:"main" if rnd==4 else None)
    def test_existing_big_definition_no_experimental_minimum(self):
        rows=[{"player_id":1,"surface":"Hard","hold_pct":.68,"service_pts":1},
            {"player_id":2,"surface":"Hard","hold_pct":.679}]
        self.assertEqual(c.profile_big_set(rows,.68),{(1,"Hard")})
    def test_stale_classifier_source_rejected(self):
        with self.assertRaises(ValueError):
            c.profile_freshness([{"updated_at":"2026-10-20"}],date(2026,10,20),"2026-02-28")
    def test_weekly_classifier_with_legacy_rows_explicit(self):
        health=c.profile_freshness([{"updated_at":"2026-02-28"}],date(2026,10,20),"2026-10-18")
        self.assertEqual(health["newest"],"2026-10-18")
        self.assertTrue(health["database_row_updated_at_is_not_refresh_timestamp"])
    def test_win_counts_and_missing_neutral(self):
        rows,_,_=self.run_records([self.game()])
        self.assertEqual(rows[0]["left_pct"],1)
        self.assertEqual(rows[0]["big_pct"],1)
        self.assertEqual(rows[1]["alt_pct"],0)
        self.assertIsNone(rows[1]["big_pct"])
    def test_same_day_future_excluded(self):
        rows,a,_=self.run_records([self.game(),self.game(w=3,day="2026-10-20"),
            self.game(w=3,day="2026-10-21")])
        self.assertEqual(a["valid_matches"],1);self.assertEqual(a["same_day_or_future"],2)
    def test_reversed_winner_conflict_removed(self):
        rows,a,_=self.run_records([self.game(),self.game(w=2,l=1),self.game(w=3)])
        self.assertEqual(a["conflicting_fixtures"],1);self.assertEqual(a["valid_matches"],1)
    def test_duplicates_count_once(self):
        _,a,_=self.run_records([self.game(),self.game()])
        self.assertEqual(a["valid_matches"],1)
    def test_indoor_distinct(self):
        rows,_,_=self.run_records([self.game(),self.game(tid=11)])
        indoor=next(r for r in rows if r["player_id"]==1 and r["surface"]=="I.hard")
        self.assertIsNone(indoor["big_pct"])
    def test_unknown_altitude_not_zero(self):
        rows,_,missing=self.run_records([self.game()],None)
        self.assertIsNone(rows[0]["alt_pct"]);self.assertEqual(missing[10],1)
    def test_stale_results_rejected(self):
        with self.assertRaises(ValueError):
            self.run_records([self.game(day="2026-09-20")])
    def test_unfinished_excluded(self):
        _,a,_=self.run_records([self.game(),self.game(w=3,result="RET")])
        self.assertEqual(a["unfinished_or_invalid"],1)
    def test_exact_challenger_venue_and_identity(self):
        t=dict(id=10,name="Challenger",country="ITA",court_id="2",rank="1")
        r=dict(tour_id=10,name="Challenger",country="ITA",court_id="2",
            valid_from="2026-10-01",valid_to="2026-10-25",altitude_m=500,
            confidence="primary_venue_terrain",venue="Club")
        geo=SimpleNamespace(elevation=lambda *a:(None,"unknown",""))
        self.assertEqual(c.venue(t,"2026-10-20",{10:r},[],{},geo)[0],500)
        self.assertIsNone(c.venue(t,"2025-10-20",{10:r},[],{},geo)[0])
        with self.assertRaises(ValueError):
            c.venue(dict(t,country="FRA"),"2026-10-20",{10:r},[],{},geo)

class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.root=Path(self.tmp.name);self.out=self.root/"data/tennis-context-live"
        self.out.mkdir(parents=True);(self.root/"config").mkdir()
        self.editions=self.root/"config/tennis-context-challenger-editions.json";self.editions.write_text("[]")
        self.day=date(2026,10,20)
        self.data={"as_of":str(self.day),"source_hashes":{},"edition_sha256":c.sha(self.editions),
            "profile_freshness":{"newest":str(self.day)},
            "builder_sha256":c.sha(c.__file__),"left_ids":[2],"big_server_keys":[[2,"Hard"]],
            "records":[{"player_id":1,"surface":"Hard","left_pct":1.0,"big_pct":None,"alt_pct":0.0}]}
        self.path=self.out/"snapshot.json";c.atomic(self.path,self.data)
        self.status={"status":"READY","version":c.VERSION,"as_of":str(self.day),
            "snapshot":self.path.name,"snapshot_sha256":c.sha(self.path)}
        c.atomic(self.out/"status.json",self.status)
        self.mock=patch.object(c,"freshness",return_value=None);self.mock.start()
    def tearDown(self):
        self.mock.stop()
        assert self.root.resolve().parent == Path(__file__).resolve().parent
        self.tmp.cleanup()
    def test_valid_null_and_zero_distinct(self):
        _,_,_,lookup=c.load_inputs(self.root,self.day)
        self.assertNotIn((1,"Hard"),lookup["big"]);self.assertEqual(lookup["alt"][1,"Hard"],0)
    def test_stale_rejected(self):
        with self.assertRaises(ValueError):c.load_inputs(self.root,date(2026,10,21))
    def test_failed_refresh_does_not_use_old_snapshot(self):
        c.atomic(self.out/"status.json",dict(self.status,status="FAILED"))
        with self.assertRaises(ValueError):c.load_inputs(self.root,self.day)
        self.assertTrue(self.path.exists())
    def test_tampering_rejected(self):
        self.path.write_text("{}")
        with self.assertRaises(ValueError):c.load_inputs(self.root,self.day)
    def test_venue_change_requires_refresh(self):
        self.editions.write_text("[{}]")
        with self.assertRaises(ValueError):c.load_inputs(self.root,self.day)

if __name__=="__main__":unittest.main()
