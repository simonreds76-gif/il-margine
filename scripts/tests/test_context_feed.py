import hashlib
import os
import sys
import unittest
from datetime import date,datetime,timezone
from pathlib import Path
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from published_team_context_job import parse_detail,parse_fixture,get_state,save_state,refresh,PREFIX,FILL,FILL_READS,MAX_DAILY_READS,Reader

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

    def test_fill_reads_only_the_missing_weeks_and_never_touches_what_we_have(self):
        asked=[]
        early=dict(self.item,id=11,event_date="2026-11-01T14:00:00Z")
        known=dict(self.item,id=12,event_date="2026-11-07T14:00:00Z",home_team_id=3,away_team_id=4)
        class Stub:
            used=0
            def get(s,route,params=None):
                if params:
                    asked.append((params["date_from"],params["date_to"]))
                    return {"results":[early,known] if params["league_id"]==4 else []}
                asked.append(route)
                return dict(self.doc,event_id=11)
        have=dict(fixture={"kickoff":"2026-11-07T14:00:00+00:00"},checked="2026-11-08T10:00:00Z",record={"home_xg":9.9},availability="verified")
        state={"12":dict(have)}
        stats=refresh(Stub(),None,state,self.when,window=FILL)
        self.assertEqual({a for a in asked if type(a) is tuple},{("2026-10-30","2026-11-19")})
        self.assertEqual([a for a in asked if type(a) is str],["/api/v2/events/11/stats/"])
        self.assertEqual(state["12"],have)
        self.assertEqual((state["11"]["record"]["home_xg"],stats["checked"]),(1.10,1))

    def test_fill_has_its_own_request_limit_and_leaves_the_daily_one_alone(self):
        class Store(dict):
            def put(s,p,value,replace=True):
                s[p]=value;return True
        class Ready(Reader):
            def __init__(s,store,**more):
                with mock.patch("published_team_context_job.ORIGIN_HASH",hashlib.sha256(b"").hexdigest()),mock.patch.dict(os.environ,FOOTBALL_CONTEXT_KEY="x"):
                    super().__init__(store,**more)
        answer=mock.Mock(status_code=200,json=lambda:{})
        for more,folder,limit in (({},"reads/",MAX_DAILY_READS),(dict(folder="fill-reads",limit=FILL_READS),"fill-reads/",FILL_READS)):
            st=Store();reader=Ready(st,**more)
            with mock.patch("published_team_context_job.requests.get",return_value=answer):
                with self.assertRaises(StopIteration):
                    while True:reader.get("/x")
            self.assertEqual(reader.used,limit)
            self.assertTrue(all(k.startswith(PREFIX+folder) for k in st))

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

    def test_an_overwritten_checkpoint_may_be_served_stale_for_a_moment(self):
        # Storage can hand back the replaced object briefly after an overwrite. On 5 Dec 2026 that
        # failed the daily run the first time a checkpoint slot was reused.
        class Store(dict):
            stale=0
            def put(s,p,value,replace=True):
                if p in s and "checkpoint-" in p:s.old,s.stale=s[p],max(s.stale,2)
                s[p]=value;return True
            def get(s,p,default=None):
                if "checkpoint-" in p and s.stale:
                    s.stale-=1;return s.old
                return dict.get(s,p,default)
        st=Store();waits=[]
        first={"10":dict(fixture=self.f,record=parse_detail(self.f,self.doc,self.when),checked=self.when.isoformat(),availability="verified")}
        save_state(st,{},first,self.when,pause=waits.append)
        second={"10":dict(first["10"],checked="2026-12-04T15:00:00Z")}
        save_state(st,first,second,self.when,pause=waits.append)
        third={"10":dict(first["10"],checked="2026-12-05T15:00:00Z")}
        save_state(st,second,third,self.when,pause=waits.append)
        self.assertEqual(get_state(st),third)
        self.assertEqual(st[PREFIX+"current.json"]["slot"],"a")
        self.assertTrue(waits)
        # A write that never shows up still fails, and the pointer is left on the last good checkpoint.
        st.stale=10**6
        with self.assertRaises(ValueError):
            save_state(st,third,{"10":dict(first["10"],checked="2026-12-06T15:00:00Z")},self.when,pause=waits.append)

if __name__=="__main__":unittest.main()
