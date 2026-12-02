import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from football_settlement_evidence import CacheOnlyFeed, Evidence, keeper, scorer, validate
from football_settlement_job import review_status, case_id
from soccer_data_feed import LEAGUES, Pending


def player(pid, name, started=True, minutes=90, goals=0):
    return dict(player_id=pid,player_name=name,started=started,played=started or minutes>0,
                minutes_played=minutes,position="G",team_id="A",shooting={"goals":goals},
                general={"player_subbed_on":None},goalkeeping={"saves":0})

class Tests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,2,12,tzinfo=timezone.utc)
        self.fixture=dict(id="match_abc",competition_id=LEAGUES["epl"][0],status="finished",
                          utc_date=self.now.isoformat(),home_team=dict(id="H",name="Home"),
                          away_team=dict(id="A",name="Away"),score={"home":0,"away":0,
                          "regulation":{"home":0,"away":0},"went_to_extra_time":False,"went_to_penalties":False})
        self.r=dict(venue="away",contract_scope="team_goalkeeper_away",bookmaker="Grosvenor")
        self.k1=player("a","First Keeper",minutes=52)
        self.k2=player("b","Second Keeper",False,38)
        self.k1["goalkeeping"]["saves"]=3
        self.k2["goalkeeping"]["saves"]=2
        self.shots=[dict(team_id="H",result="save",goalkeeper={"id":i},is_blocked_shot=False)
                    for i in ["a","a","a","b","b"]]

    def test_team_accumulates_both_keepers(self):
        self.assertEqual(keeper(self.r,[self.k1,self.k2],self.shots,"A"),5)

    def test_named_and_team_not_interchangeable(self):
        self.r.update(contract_scope="named_player",bookmaker="Bet365",goalkeeper="First Keeper")
        with self.assertRaises(Pending):keeper(self.r,[self.k1,self.k2],self.shots,"A")
        self.r["goalkeeper"]="Second Keeper"
        self.assertIsNone(keeper(self.r,[self.k1,self.k2],self.shots,"A"))

    def test_disputed_or_missing_total_even_if_zero(self):
        for v in (None,0,4):
            with self.subTest(v=v):
                self.k1["goalkeeping"]["saves"]=v
                with self.assertRaises(Pending):keeper(self.r,[self.k1,self.k2],self.shots,"A")

    def test_proven_zero_and_full_coverage(self):
        p=player("a","First Keeper")
        self.assertEqual(keeper(self.r,[p],[],"A"),0)
        p["minutes_played"]=89
        with self.assertRaises(Pending):keeper(self.r,[p],[],"A")

    def test_bench_scoring_and_bookmaker(self):
        p=player("a","Bench Player",False,15,1)
        for book in ("Grosvenor","Bet365"):
            self.assertEqual(scorer({"best_bookmaker":book},[p],["Bench Player"])[0],"void")

    def test_bookmaker_replacement_offer(self):
        a,b=player("a","First",minutes=52),player("b","Replacement",False,38,1)
        a["general"]["player_subbed_on"]="b"
        with self.assertRaisesRegex(Pending,"offer"):scorer({"best_bookmaker":"Bet365"},[a,b],["First"])
        self.assertEqual(scorer({"best_bookmaker":"Grosvenor"},[a,b],["First"])[0],"lost")
        b["shooting"]["goals"]=0
        self.assertEqual(scorer({"best_bookmaker":"Bet365"},[a,b],["First"])[0],"lost")

    def test_exact_kickoff_competition_sides(self):
        f=Mock()
        f.clock.return_value=self.now
        f.calendar.return_value=([self.fixture],"")
        e=Evidence(f)
        self.assertEqual(e.fixture("epl",self.now,"Home","Away"),self.fixture)
        for home,away,delay in [("Away","Home",0),("Home","Away",1)]:
            with self.assertRaises(Pending):e.fixture("epl",self.now+timedelta(minutes=delay),home,away)

    def test_final_and_complete_evidence(self):
        ps=[dict(player(str(i),str(i)),team_id="H" if i<11 else "A") for i in range(22)]
        st={"data":ps,"meta":{"detailed_stats":"available"}}
        shots={"meta":{"is_final":True},"data":[dict(id="s",team_id="H",is_goal=False,result="miss")]}
        self.assertEqual(len(validate(self.fixture,shots,st)[0]),22)
        for field,value in [("is_goal",True),("team_id","X"),("id","")]:
            bad=deepcopy(shots);bad["data"][0][field]=value
            if field=="is_goal":bad["data"][0]["goal_type"]="own"
            with self.assertRaises(Pending):validate(self.fixture,bad,st)
        self.fixture["score"]["went_to_extra_time"]=True
        with self.assertRaises(Pending):validate(self.fixture,shots,st)

    def test_review_deadlines(self):
        n=self.now
        self.assertEqual(review_status(n,n-timedelta(hours=71),None,n.isoformat(),""),"retry")
        self.assertEqual(review_status(n,n-timedelta(hours=72),None,n.isoformat(),""),"review")
        self.assertEqual(review_status(n,n-timedelta(hours=60),(n-timedelta(hours=48)).isoformat(),n.isoformat(),""),"review")
        self.assertEqual(review_status(n,None,None,(n-timedelta(hours=48)).isoformat(),""),"review")

    def test_case_identity_is_stable(self):
        self.assertEqual(case_id("keeper","epl",{"signal_id":"one"}),case_id("keeper","epl",{"signal_id":"one","status":"won"}))

    def test_cloud_preview_has_no_network_feed_or_writes(self):
        store=Mock();store.get.return_value=None
        f=CacheOnlyFeed(store=store,http=Mock(),clock=lambda:self.now)
        with self.assertRaises(Pending):f.read("matches")
        store.put.assert_not_called()
        f.http.get.assert_not_called()
