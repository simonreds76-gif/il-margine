import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from football_settlement_evidence import CacheOnlyFeed, Evidence, archived_keeper, keeper, lineup_scorer, reviewed_scorer, scorer, validate
from football_settlement_job import review_status, case_id, inspect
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

    def test_reviewed_football_facts_are_bound_to_the_ticket(self):
        r=dict(home="Home",away="Away",team="Home",league="epl",kickoff=self.now.isoformat(),
               player="First",started=True,regulation_final=True,scope="anytime_goalscorer",
               named_goals=0,team_goals=2,substitute_goals=0,evidence_refs=["match-report","team-sheet"])
        row=dict(team="Home",home_team="Home",away_team="Away",best_bookmaker="Bet365")
        self.assertEqual(reviewed_scorer(row,"epl",self.now,[r],["First"])[0],"lost")
        for change in ({"team":"Away"},{"started":False},{"evidence_refs":["one"]},{"substitute_goals":1}):
            with self.assertRaises(Pending):reviewed_scorer(row,"epl",self.now,[dict(r,**change)],["First"])

    def test_cloud_preview_has_no_network_feed_or_writes(self):
        store=Mock();store.get.return_value=None
        f=CacheOnlyFeed(store=store,http=Mock(),clock=lambda:self.now)
        with self.assertRaises(Pending):f.read("matches")
        store.put.assert_not_called()
        f.http.get.assert_not_called()

    def test_independent_final_keeper_archive(self):
        row=dict(self.r,home_team="Home",away_team="Away",team="Away",league="epl")
        p=dict(side="away",player="A",goal_player_id="1",espn_player_id="2",flags=[],
               saves={"goal":3,"espn":3},goal_minutes_diagnostic_only=90)
        record=dict(self.fixture,kickoff=self.now.isoformat(),league_id="47",home={"name":"Home"},
                    away={"name":"Away"},status="agreement",keepers=[p],flags=[])
        self.assertEqual(archived_keeper(row,[record],self.now),3)
        for key,value in (("flags",["missing appearance"]),("status","quarantined")):
            with self.assertRaises(Pending):archived_keeper(row,[dict(record,**{key:value})],self.now)
        p["saves"]["espn"]=2
        with self.assertRaises(Pending):archived_keeper(row,[record],self.now)

    def test_fallback_only_uses_confirmed_xis_and_reconciled_goals(self):
        xi=lambda t:[{"name":t+str(i),"id":t+str(i)} for i in range(11)]
        lineup=dict(match_id=self.fixture["id"],confirmed=True,type="played",
                    home={"id":"H","starting_xi":xi("H")},away={"id":"A","starting_xi":xi("A")})
        shots=dict(meta={"is_final":True},data=[dict(id="s",team_id="H",is_goal=False,result="miss")])
        row=dict(best_bookmaker="Bet365",team="Home")
        self.assertEqual(lineup_scorer(self.fixture,row,["H0"],shots,lineup)[0],"lost")
        lineup["confirmed"]=False
        with self.assertRaises(Pending):lineup_scorer(self.fixture,row,["H0"],shots,lineup)

    def test_retry_escalation_and_automatic_removal(self):
        path=Path("signals.csv")
        start=self.now-timedelta(days=9)
        row=dict(signal_id="a",home_team="Home",away_team="Away",team="Away",league="epl",
                 match_date=start.date().isoformat(),kickoff_at=start.isoformat(),goalkeeper="A",
                 status="pending",line="2.5",side="over",odds_decimal="2.10",stake_units="0.5",**self.r)
        old=dict(recorded_quote_issue=lambda r:False,apply_reviewed_voids=lambda *a,**k:0,odds=[],
                 latest_close=lambda *a:None,settle_row=lambda r,*a:r.update(status="won"))
        store=Mock()
        with patch("football_settlement_job.ledgers",return_value=[("epl",path)]),patch("football_settlement_job.csv_rows",side_effect=lambda p:(list(row),[row])),patch("football_settlement_job.Evidence") as mocked:
            mocked.return_value.fixture.side_effect=Pending("final result unconfirmed")
            _,changes,cases,settled,_=inspect("keeper",store,old,{},self.now)
            self.assertEqual((len(changes),settled),(0,0))
            cid,=cases
            self.assertEqual((cases[cid]["priority"],cases[cid]["stage"]),("escalated","review"))
            _,_,retry,_,_=inspect("keeper",store,old,cases,self.now+timedelta(days=1))
            self.assertEqual(retry[cid]["first_seen"],cases[cid]["first_seen"])
            with patch("football_settlement_job.approved_keeper",return_value=(3,"private-feed")):
                _,changes,resolved,n,_=inspect("keeper",store,old,retry,self.now+timedelta(days=2))
                self.assertEqual((resolved,changes,n),({},{path},1))
                _,changes,resolved,n,_=inspect("keeper",store,old,resolved,self.now+timedelta(days=2))
                self.assertEqual((resolved,changes,n),({},set(),0))
