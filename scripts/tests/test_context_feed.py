import sys
import unittest
from datetime import date,datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from published_team_context_job import parse_detail,parse_fixture,get_state,save_state,refresh,PREFIX

class CaptureContract(unittest.TestCase):
    def setUp(self):
        self.when=datetime(2026,12,3,12,tzinfo=timezone.utc)
        self.item=dict(id=10,league_id=4,season_id=6,status="finished",event_date="2026-11-28T17:00:00Z",
                       home_team="H",away_team="A",home_team_id=1,away_team_id=2,home_score=1,away_score=2)
        self.f=parse_fixture(self.item,4,date(2026,11,28),date(2026,12,3))
        self.doc=dict(event_id=10,xg_estimated=False,stats=dict(home=dict(expected_goals=1.10,xg=dict(actual=1.07,estimated=False)),
                       away=dict(expected_goals=2.43,xg=dict(actual=1.83,estimated=False))))
    def test_separate_pairs_and_flags(self):
        row=parse_detail(self.f,self.doc,self.when)
        self.assertEqual([row[k] for k in ("home_xg","away_xg","home_alternative_xg","away_alternative_xg")],[1.10,2.43,1.07,1.83])
        self.assertIs(row["home_alternative_estimated"],False)
    def test_missing_zero_conflict_and_invalid_scalar(self):
        self.assertIsNone(parse_detail(self.f,dict(self.doc,event_id=9),self.when))
        for invalid in (None,"1.10",True,-0.001,float("inf"),float("nan")):
            self.doc["stats"]["home"]["expected_goals"]=invalid
            self.assertIsNone(parse_detail(self.f,self.doc,self.when))
        self.doc["stats"]["home"]["expected_goals"]=0
        self.assertEqual(parse_detail(self.f,self.doc,self.when)["home_xg"],0)
        self.assertIsNone(parse_fixture(dict(self.item,status="scheduled"),4,date(2026,11,28),date(2026,12,3)))

    def test_missing_after_verified_preserves_only_identical_fixture(self):
        class Stub:
            used=2
            def get(s,route,params=None):
                if params:return {"results":[self.item] if params["league_id"]==4 else []}
                return dict(event_id=10,stats={})
        old={"fixture":self.f,"checked":"2026-11-30T10:00:00Z","record":parse_detail(self.f,self.doc,self.when)}
        state={"10":old}
        refresh(Stub(),None,state,self.when)
        self.assertEqual(state["10"]["availability"],"missing_at_recheck_retained_prior")
        self.assertEqual(state["10"]["record"],old["record"])
        state={"10":old}; self.item["away_score"]=3
        refresh(Stub(),None,state,self.when)
        self.assertIsNone(state["10"]["record"])

    def test_verified_checkpoints_and_immutable_revisions(self):
        class Store(dict):
            def put(s,p,value,replace=True):
                if replace or p not in s:s[p]=value;return True
                return False
        st=Store()
        state={"10":dict(fixture=self.f,record=parse_detail(self.f,self.doc,self.when),checked=self.when.isoformat(),availability="verified")}
        save_state(st,{},state,self.when)
        self.assertEqual(get_state(st),state)
        checked={"10":dict(state["10"],checked="2026-12-04T15:00:00Z")}
        save_state(st,state,checked,self.when)
        self.assertEqual(len([k for k in st if "/changes/" in k]),1)
        head=st[PREFIX+"current.json"]
        self.assertEqual(head["previous"]["slot"],"a")
        st[PREFIX+"checkpoint-b.json"]={}
        with self.assertRaises(ValueError):get_state(st)

if __name__=="__main__":unittest.main()
