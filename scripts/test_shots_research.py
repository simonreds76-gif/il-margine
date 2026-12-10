import sqlite3
import unittest
from football_shots_extract import research_views, exclude_mismatches

class ResearchTest(unittest.TestCase):
    def test_permission_is_limited_to_fable_and_matching_fixture_is_removed_in_full(self):
        db=sqlite3.connect(":memory:")
        db.executescript("""
            create table match_checks(fixture text,team_totals text);
            create table offers(fixture text,status text,rule text);
            create table player_match(fixture text);
            insert into match_checks values('good','agree'),('bad','differ');
            insert into offers values ('good','probable','verified-sheet'),('good','probable','dated-registry'),
                                      ('good','confirmed','manual'),('bad','probable','verified-sheet');
            insert into player_match values('good'),('bad');
            create view clean_prematch as select * from offers;
            create view confirmed_only as select * from clean_prematch where status='confirmed';
        """)
        exclude_mismatches(db)
        research_views(db)
        self.assertEqual(db.execute("select count(*) from offers where fixture='bad'").fetchone()[0],0)
        self.assertEqual(db.execute("select count(*) from player_match where fixture='bad'").fetchone()[0],0)
        self.assertEqual(db.execute("select count(*) from match_checks where team_totals='differ'").fetchone()[0],1)
        self.assertEqual(db.execute("select count(*) from confirmed_only").fetchone()[0],1)
        self.assertEqual(db.execute("select count(*) from fable_research").fetchone()[0],2)
        self.assertEqual(db.execute("select count(*) from fable_dated_registry").fetchone()[0],1)
