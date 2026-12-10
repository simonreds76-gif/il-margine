import sqlite3
import unittest
from fable_dataset import setup,finish,store_offer
from football_shots_extract import market_quotes

class Quality(unittest.TestCase):
    def test_blank_under_is_not_a_quote(self):
        m={"name":"Player Shots","odds":[{"label":"P","hdp":0.5,"over":"2.1","under":""}]}
        self.assertEqual([r["direction"] for r in market_quotes(m)],["over"])
        m["odds"][0]["under"]="N/A"
        self.assertEqual([r["direction"] for r in market_quotes(m)],["over"])

    def test_team_disagreement_sits_out_clean_prematch(self):
        db=sqlite3.connect(":memory:")
        setup(db)
        db.execute("insert into player_match values('x',1,2,'P',12,0,0,1)")
        db.execute("insert into match_checks values('x','2026-12-01T12:00:00Z','A','B','ok',1,0,'differ')")
        row=dict(source="paddy-power",event="e",kickoff="2026-12-01T12:00:00Z",home="A",away="B",
                 name="M A",player="P",linked_club="A",reason="verified-sheet",status="probable",fixture="x")
        q=dict(market="shots",line=0.5,direction="over",book="Paddy Power",price=2,captured="2026-12-01T11:00:00Z")
        store_offer(db,row,q,1,2)
        finish(db)
        self.assertEqual(db.execute("select count(*) from clean_prematch").fetchone()[0],0)
        db.execute("update match_checks set team_totals='agree'")
        self.assertEqual(db.execute("select count(*) from clean_prematch").fetchone()[0],1)
        self.assertEqual(db.execute("select count(*) from confirmed_only").fetchone()[0],0)
