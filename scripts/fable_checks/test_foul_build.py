import sqlite3
import unittest
from fable_dataset import setup, finish, store_offer
from fable_fouls import write_fouls, exclude_fouls
from football_shots_extract import market_quotes,HUB_MARKETS
from football_prop_inputs import priced_markets

class FoulBuild(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        setup(self.db)
        self.stats={"stats":{"home":{"fouls":3},"away":{"fouls":1}},"event_id":7}
        self.players=[dict(event_id=7,team_id=1,player_id=11,minutes_played=90,fouls=3,was_fouled=1),
                      dict(event_id=7,team_id=2,player_id=22,minutes_played=65,fouls=1,was_fouled=3)]
    def build(self):
        write_fouls(self.db,"7",1,2,self.players,self.stats,{11:"P",22:"Q"},99)
        return dict(self.db.execute("select market,status from foul_checks"))
    def test_both_sides_and_opposite_fouls(self):
        self.assertEqual(set(self.build().values()),{"agree"})
        self.db.execute("insert into match_checks values('7','2026-12-04','C','D','ok',2,0,'agree')")
        for m in ("fouls_committed","fouls_won"):
            store_offer(self.db,dict(source="paddy-power",event="31",kickoff="2026-12-04",home="C",away="D",name="Pat",club=None,source_id=None,player="P",linked_club="C",status="probable",reason="verified-sheet",fixture="7"),
                       dict(market=m,line=0.5,direction="over",book="Paddy Power",price=2.0,captured="2026-12-03"),11,1)
        finish(self.db)
        self.assertEqual(dict(self.db.execute("select market,outcome_value from fable_research")),{"fouls_committed":3,"fouls_won":1})
    def test_disagreement_excludes_only_affected_market(self):
        self.players[0]["was_fouled"]=2
        self.assertEqual(self.build(),{"fouls_committed":"agree","fouls_won":"differ"})
        exclude_fouls(self.db)
        self.assertEqual(set(self.db.execute("select distinct market from foul_outcomes")),{("fouls_committed",)})
    def test_won_gap_is_signed_and_applies_to_each_side_independently(self):
        for home,away,expected in ((0,0,"agree"),(0,1,"agree"),(1,2,"agree"),(2,2,"agree"),
                                  (3,0,"differ"),(0,3,"differ"),(-1,2,"differ"),(1,-1,"differ")):
            with self.subTest(home=home,away=away):
                self.db.execute("delete from foul_checks")
                self.db.execute("delete from foul_outcomes")
                self.stats["stats"]={"home":{"fouls":7},"away":{"fouls":9}}
                self.players[0].update(fouls=7,was_fouled=9-home)
                self.players[1].update(fouls=9,was_fouled=7-away)
                self.assertEqual(self.build(),{"fouls_won":expected,"fouls_committed":"agree"})

    def test_committed_still_requires_exact_own_team_total(self):
        self.players[0]["fouls"]=2
        self.assertEqual(self.build(),{"fouls_won":"agree","fouls_committed":"differ"})

    def test_gap_report_counts_each_fixture_and_both_sides(self):
        from fable_fouls import won_gap_report
        for fid,h,a,shot in (("a",0,0,"agree"),("b",1,2,"agree"),("c",-1,3,"differ")):
            self.db.execute("insert into match_checks values(?,?,?,?,'ok',2,0,?)",(fid,"2026-12-04","C","D",shot))
            self.db.execute("insert into foul_checks values(?,'fouls_won',?,5,5,?,?,0)",
                            (fid,"differ" if h<0 else "agree",5+h,5+a))
        report=won_gap_report(self.db)
        self.assertEqual(report["fixtures"],{"negative":1,"0":1,"1":0,"2":1,"3+":0})
        self.assertEqual(report["sides"],{"negative":1,"0":2,"1":1,"2":1,"3+":1})
        self.assertEqual(report["fixtures_after_shot_exclusions"]["negative"],0)

    def test_missing_won_or_reference_stays_unavailable(self):
        self.players[1]["was_fouled"]=None
        self.assertEqual(self.build()["fouls_won"],"unavailable")
        self.players[1]["was_fouled"]=2
        self.stats["stats"]["home"]["fouls"]=None
        self.db.execute("delete from foul_checks")
        self.db.execute("delete from foul_outcomes")
        self.assertEqual(self.build()["fouls_won"],"unavailable")
    def test_missing_value_is_not_zero(self):
        self.players[1]["fouls"]=None
        self.assertEqual(self.build(),{"fouls_committed":"unavailable","fouls_won":"agree"})
    def test_wrong_event_and_duplicate_id_never_validate(self):
        self.players[1]["player_id"]=11
        self.stats["event_id"]=8
        self.assertEqual(set(self.build().values()),{"unavailable"})
    def test_market_direction_and_shot_coverage(self):
        for name,m,hub in [("Player Fouls","fouls_committed","fouls"),("Player To Be Fouled","fouls_won","wasFouled")]:
            market=dict(name=name,updatedAt="2026-12-03T15:00:00Z",odds=[dict(label="Pat",hdp=1.5,over=2.0)])
            self.assertEqual(list(market_quotes(market))[0]["market"],m)
            self.assertEqual(HUB_MARKETS[hub],m)
            self.assertFalse(priced_markets([market],"2026-12-04T15:00:00Z"))
