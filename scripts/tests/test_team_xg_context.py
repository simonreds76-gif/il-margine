import csv
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from team_xg_context import POLICY, count_view, load_context, scorer_summary, write_count_view


class TeamContext(unittest.TestCase):
    def setUp(self):
        self.fact=dict(league="serie-a",home="Torino",away="Lazio",home_xg=1.1,away_xg=2.43,
                       home_goals=1,away_goals=2,kickoff="2026-11-28T17:00:00Z",seen="2026-12-03T10:00:00Z")
        self.rows=[]
        for home in (True, False):
            t,o=("Torino","Lazio") if home else ("Lazio","Torino")
            self.rows.append(dict(league="serie-a",date="2026-11-28",venue="home" if home else "away",
                                  home_team="Torino",away_team="Lazio",team=t,opponent=o,
                                  goals_for=1 if home else 2,goals_against=2 if home else 1,xg_for="",xg_against=""))
    def load(self,facts,clock):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"context.json"
            path.write_text(json.dumps(dict(policy=POLICY,records=facts)))
            with patch.dict(os.environ,FOOTBALL_TEAM_XG_FILE=str(path)):
                return load_context(datetime.fromisoformat(clock).replace(tzinfo=timezone.utc))[0]
    def test_exact_pair_stays_in_memory_and_pre_observation_cannot_use(self):
        self.assertFalse(self.load([self.fact],"2026-12-03T09:59:00"))
        x=self.load([self.fact],"2026-12-03T10:00:00")
        out,n=count_view(self.rows,x)
        self.assertEqual((n,out[0]["xg_for"],out[1]["xg_for"],self.rows[0]["xg_for"]),(1,"1.1","2.43",""))
        self.rows[1]["goals_for"]=1
        self.assertEqual(count_view(self.rows,x)[1],0)
    def test_fixture_conflict_and_missing_side(self):
        self.assertFalse(self.load([self.fact,dict(self.fact,away="Inter")],"2026-12-04T00:00:00"))
        self.assertFalse(self.load([self.fact,self.fact],"2026-12-04T00:00:00"))
        self.assertEqual(count_view(self.rows[:1],self.load([self.fact],"2026-12-04T00:00:00"))[1],0)

    def test_clubs_the_feed_names_differently_join_by_their_id(self):
        for number,name,ours,league in ((93,"1. FSV Mainz 05","Mainz","bundesliga"),(105,"Stade Brestois","Brest","ligue-1"),
                                        (106,"LOSC Lille","Lille","ligue-1"),(1400,"Real Racing Club","Santander","la-liga")):
            fact=dict(self.fact,league=league,home=name,home_id=number,away_id=7)
            rows=[{k:(ours if v=="Torino" else v) for k,v in dict(r,league=league).items()} for r in self.rows]
            context=self.load([fact],"2026-12-04T00:00:00")
            out,joined=count_view(rows,context)
            self.assertEqual((joined,out[0]["xg_for"],out[1]["xg_for"]),(1,"1.1","2.43"),name)
            summary=scorer_summary(dict(xg_per_match=0.4,xga_per_match=0.3),[],context,league,ours,"2026-12-04",0.9)
            self.assertEqual(summary,dict(xg_per_match=1.1,xga_per_match=2.43),name)
            # The same name under another id is another club: never joined by the name.
            self.assertEqual(count_view(rows,self.load([dict(fact,home_id=8)],"2026-12-04T00:00:00"))[1],0)

    def test_disposable_publisher_copy_preserves_the_registered_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)/"source.csv"
            out=Path(tmp)/"forecast.csv"
            facts=Path(tmp)/"facts.json"
            with base.open("w", newline="") as target:
                writer=csv.DictWriter(target,fieldnames=[*self.rows[0],"xg_source"])
                writer.writeheader()
                writer.writerows(self.rows)
            original=base.read_bytes()
            facts.write_text(json.dumps(dict(policy=POLICY,records=[self.fact])))
            with patch.dict(os.environ,FOOTBALL_TEAM_XG_FILE=str(facts)):
                self.assertEqual(write_count_view(base,out,datetime(2026,12,3,9,tzinfo=timezone.utc)),0)
                self.assertFalse(out.exists())
                self.assertEqual(write_count_view(base,out,datetime(2026,12,4,tzinfo=timezone.utc)),1)
            with out.open() as source:
                result=list(csv.DictReader(source))
            self.assertEqual([r["xg_for"] for r in result],["1.1","2.43"])
            self.assertEqual(base.read_bytes(),original)
    def test_scorer_only_changes_team_xg_with_or_without_current_player_log(self):
        x=self.load([self.fact],"2026-12-03T10:00:00")
        old=dict(npxg_per_match=0.7,penalties_per_match=0.12,xga_per_match=0.3,xg_per_match=0.4)
        past=[("2026-11-28","Lazio",True,0.9,0.8)]
        for history in (past,[]):
            s=scorer_summary(old,history,x,"serie-a","Torino","2026-12-04",0.9)
            self.assertEqual(s,dict(old,xg_per_match=1.1,xga_per_match=2.43))
        self.assertEqual(scorer_summary(old,past,x,"epl","Torino","2026-12-04",0.9),old)
        self.assertEqual(scorer_summary(old,past,x,"serie-a","Torino","2026-11-28",0.9),old)

if __name__ == "__main__":unittest.main()
