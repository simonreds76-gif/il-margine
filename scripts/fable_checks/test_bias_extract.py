import sqlite3
import unittest
from fable_dataset import setup,finish,store_offer,remove_excluded
class BiasExtract(unittest.TestCase):
    def test_exclusion_list_has_both_sides_and_offers_are_removed_before_export(self):
        db=sqlite3.connect(":memory:")
        setup(db)
        db.execute("insert into match_checks values('a','2026-12-01T18:00:00Z','H','A','ok',20,0,'differ')")
        db.execute("insert into player_match values ('a',1,2,'P',90,2,1,30)")
        row=dict(source="paddy-power",event="e",kickoff="2026-12-01T18:00:00Z",home="H",away="A",
                 name="M A",player="P",linked_club="H",status="probable",reason="verified-sheet",fixture="a")
        q=dict(market="shots",line=1.5,direction="over",book="Paddy Power",price=2,captured="2026-12-01T17:00:00Z")
        store_offer(db,row,q,1,2)
        excluded=remove_excluded(db,{"H":{"name":"Home"},"A":{"name":"Away"}})
        finish(db)
        self.assertEqual([(r["fixture"],r["home_name"],r["away_name"],r["removed_quotes"]) for r in excluded],
                         [("a","Home","Away",1)])
        self.assertEqual(db.execute("select count(*) from player_match").fetchone()[0],0)
        self.assertEqual(db.execute("select count(*) from joined_offers").fetchone()[0],0)
