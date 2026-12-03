import copy
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lineup_paper_job import build_row, period_reports, sot_offers
from lineup_paper_model import blended, composition, prob, report


class LineupPaper(unittest.TestCase):
    now=datetime(2026,12,3,17,tzinfo=timezone.utc)

    def setUp(self):
        self.game=dict(id=123,league_id=1,event_date="2026-12-03T20:00:00+00:00",
                       home_team="Home",away_team="Away")
        self.sot=dict(captured_at=self.now.isoformat(),line=3.5,side="over",bookmaker="Example",odds_decimal=2.2)
        self.x=dict(factor=1.04)

    def row(self, **changes):
        return build_row("sot",dict(self.sot,**changes),self.game,"home","predicted",self.x,self.now,0,0,4)

    def test_reproduce_known_distributions(self):
        self.assertAlmostEqual(prob(3,2.5),1-8.5*math.exp(-3))
        self.assertAlmostEqual(prob(1,2.5,1),.125)
        self.assertAlmostEqual(blended(.4,.6,0),.6)
        self.assertAlmostEqual(blended(.4,.6,1),.4)

    def test_xi_replacement_exposure_and_coverage(self):
        xi=[dict(id=i,position="M",shots=i) for i in range(11)]
        other=xi[:10]+[dict(id=11,position="M",shots=0)]
        hist=[dict(starters=t,shots=22) for t in (xi,other,other)]
        a=composition(hist,xi,"shots","predicted")
        b=composition(hist,xi,"shots","confirmed")
        self.assertGreater(a["factor"],1)
        self.assertAlmostEqual(a["factor"]**2,b["factor"])
        self.assertIsNone(composition(hist[:1],xi,"shots","confirmed"))
        self.assertIsNone(composition(hist,[dict(id=i+90,position="M") for i in range(11)],"shots","predicted"))

    def test_stale_missing_and_post_lineup_prices(self):
        self.assertTrue(self.row()["fresh"])
        old=self.now-timedelta(minutes=10,seconds=1)
        self.assertFalse(self.row(captured_at=old.isoformat())["base_bet"])
        row=build_row("sot",dict(line=3.5),self.game,"home","confirmed",self.x,self.now,0,0,4)
        self.assertIsNone(row["odds"])
        old_offer=dict(self.sot,captured_at=(self.now-timedelta(minutes=1)).isoformat())
        self.assertFalse(build_row("sot",old_offer,self.game,"home","predicted",self.x,self.now,0,0,4,
                                  lineup_seen=self.now)["fresh"])
        with self.assertRaises(ValueError):
            self.row(captured_at=(self.now+timedelta(seconds=1)).isoformat())

    def test_keeper_displayed_milestone(self):
        import json
        v=dict(version="keeper_display_cell_v1",event_id="42",venue="home",kickoff=self.game["event_date"],
               player="Full Name",milestone="4+",fraction="5/4",home="Home",away="Away",observed_at=self.now.isoformat())
        r=dict(contract_scope="named_player",bookmaker="Bet365",generated_at=self.now.isoformat(),goalkeeper="Full Name",
               captured_at=self.now.isoformat(),event_id="42",line=3.5,side="over",odds_decimal=2.25,model_mean=3,
               model_probability=prob(3,3.5,.07),blockers="",candidate_status="no_value",quote_verification=json.dumps(v))
        def build():
            return build_row("saves",r,self.game,"home","predicted",self.x,self.now,.07,0)
        self.assertTrue(build()["fresh"])
        r["line"]=2.5
        with self.assertRaisesRegex(ValueError,"Unverified keeper line"):
            build()

    def test_exact_team_sot_market_requires_both_halves(self):
        label="Total Shots on Target by Home (Settled using Opta data)"
        event=dict(id="3",group="Premier League",homeName="Home",awayName="Away",state="NOT_STARTED",start=self.game["event_date"])
        offer=dict(id=8,eventId=3,tags=["OFFERED_PREMATCH"],betOfferType={"englishName":"Over/Under"},
                   criterion=dict(englishLabel=label,lifetime="FULL_TIME"),
                   outcomes=[dict(type="OT_"+s.upper(),englishLabel=s,status="OPEN",betOfferId=8,line=3500,odds=p)
                             for s,p in (("over",2000),("under",1800))])
        data={"3":dict(captured_at=self.now.isoformat(),data=dict(events=[event],betOffers=[offer]))}
        self.assertEqual([r["odds_decimal"] for r in sot_offers(data)],[2,1.8])
        offer["outcomes"][1]["status"]="CLOSED"
        self.assertEqual(list(sot_offers(data)),[])
        offer["outcomes"][1]["status"]="OPEN"
        for wrong in ("Total shots on target","Total Shots by Home (Settled using Opta data)",
                      "Total Shots on Target by Someone Else (Settled using Opta data)"):
            offer["criterion"]["englishLabel"]=wrong
            self.assertEqual(list(sot_offers(data)),[])

    def test_single_position_and_paired_calibration(self):
        r=self.row()
        r.update(actual=5,settled_at=self.game["event_date"])
        second=self.row(line=4.5,odds_decimal=3.5)
        second.update(actual=5,settled_at=self.game["event_date"])
        later=copy.deepcopy(second)
        later.update(at=(self.now+timedelta(minutes=5)).isoformat(),stage="confirmed")
        a=report([second,r,later])["sot_first"]
        self.assertEqual((a["scored_matches"],a["paired_contracts"],a["price_opportunities"]),(1,2,2))
        self.assertEqual((a["base"]["selected"],a["candidate"]["selected"]),(1,1))
        self.assertEqual(a["base"]["roi"],a["base"]["net_units"])
        self.assertFalse(a["paired_95pct"]["ready"])
        r.pop("actual")
        b=report([r])["sot_first"]["candidate"]
        self.assertEqual(b["pending"],1)
        self.assertIsNone(b["roi"])
        r["void"]=True
        b=report([r])["sot_first"]["candidate"]
        self.assertEqual((b["voids"],b["losses"]),(1,0))
        self.assertIsNone(b["roi"])

    def test_week_bootstrap_preserves_paired_identical_arms(self):
        rows=[]
        for i in range(100):
            r=self.row()
            r.update(id=i,kick=(self.now+timedelta(days=i)).isoformat(),key=str(i),contract=str(i),
                     candidate=r["base"],candidate_mean=r["base_mean"],candidate_bet=r["base_bet"],actual=i%8)
            rows.append(r)
        c=report(rows)["sot_first"]["paired_95pct"]
        self.assertTrue(c["ready"])
        for name in ("brier_delta","log_loss_delta","net_delta_per_common_opportunity"):
            self.assertEqual(c[name],[0,0])

    def test_profit_curves_use_selected_settled_stakes_and_reconcile(self):
        rows=[]
        for i,(day,actual,void) in enumerate(((1,6,False),(1,1,False),(2,6,True),(3,None,False))):
            r=self.row()
            r.update(id=i,kick=self.now.replace(day=day).isoformat(),contract=str(i),key=str(i),
                     actual=actual,void=void,base_bet=True,candidate_bet=(i!=1))
            rows.append(r)
        result=report(rows)["sot_first"]
        for arm,expected in (("base",.2),("candidate",1.2)):
            a=result[arm]
            history=a["profit_history"]
            self.assertEqual(len(history["days"]),1)
            self.assertEqual(history["days"][0]["date"],"2026-12-01")
            self.assertEqual(history["days"][0]["settled"],a["wins"]+a["losses"])
            self.assertEqual((a["pending"],a["voids"]),(1,1))
            self.assertAlmostEqual(history["days"][-1]["cumulative"],expected)
            self.assertAlmostEqual(history["profit"],a["net_units"])

    def test_completed_uk_calendar_periods(self):
        previous=dict(self.row(),kick="2026-11-30T22:00:00Z")
        current=dict(self.row(),id=500,kick="2026-12-03T20:00:00Z")
        periods=period_reports([previous,current],self.now)
        self.assertEqual(periods["last_week"]["start"],"2026-11-26")
        self.assertEqual(periods["previous_month"]["end_exclusive"],"2026-12-01")
        self.assertEqual(periods["previous_month"]["metrics"]["sot_first"]["paired_contracts"],1)
        self.assertEqual(periods["last_week"]["metrics"]["sot_first"]["paired_contracts"],1)


if __name__=="__main__":
    unittest.main()
