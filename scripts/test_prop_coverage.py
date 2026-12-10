import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from football_prop_names import apply_names
from football_prop_inputs import paddy_rows

DAY = "2026-12-09"
KICK = DAY + "T18:00:00Z"


def person(i, name):
    return dict(id=str(i), ids={"feed":i}, name=name,status="confirmed")


def row(name, **extra):
    return dict(dict(name=name,source="paddy-power",event="pp",home="H",away="A",kickoff=KICK,
                     priced_markets=["shots"],club=None,source_id=None),**extra)


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.people = {str(i):person(i,n) for i,n in enumerate(("unused","Ána Méndez","Dan Grey","Joe Cole","Sub"),0)}
        self.sheet = {"H":[[1,"Ána Méndez"],[2,"Dan Grey"],[4,"Sub"]],"A":[[3,"Joe Cole"]]}
        self.game = dict(id="88",home="H",away="A",kickoff=KICK,sheet=self.sheet,
                         starters={"H":[[*p,"M"] for p in self.sheet["H"][:2]],"A":[[*p,"D"] for p in self.sheet["A"]]})
        self.review = {}

    def test_absent_names_counted_even_when_used_as_suggestions(self):
        rows=[row("Ana Mendez"),row("Dann Grey"),row("Outside",source="statshub")]
        results=apply_names(self.people,self.review,rows,[self.game],DAY)
        self.assertEqual([x["status"] for x in results],["probable","absent","absent"])
        self.assertEqual(self.review,{})
        from football_prop_coverage import starter_report
        summary=starter_report(self.people,self.review,results,[self.game],[],DAY)
        self.assertEqual(summary["absent_names_by_source"],{"paddy-power":1,"statshub":1})

    def test_decisions_group_all_fixtures_reasons_and_ids_at_the_club(self):
        a=row("Guess",source="statshub",club="H",source_id="7")
        b=dict(a,event="p2",away="B",source_id="8",error="source-fixture-conflict")
        apply_names(self.people,self.review,[a,b],[],DAY)
        item,=self.review.values()
        self.assertEqual(set(item["fixtures"]),{"statshub/pp","statshub/p2"})
        self.assertEqual(set(item["reasons"]),{"no-dated-name","source-fixture-conflict"})
        self.assertEqual(item["club"],"H")
        apply_names(self.people,self.review,[dict(a,club=None),dict(b,club=None)],[],DAY)
        self.assertEqual(sum(r["status"]!="resolved" for r in self.review.values()),1)

    def test_same_club_and_spelling_across_sources_is_one_decision(self):
        apply_names(self.people,self.review,[row("Guéss",club="H"),
                    row("Guess",source="statshub",club="H",source_id="9")],[],DAY)
        item,=self.review.values()
        self.assertEqual(set(item["sources"]),{"paddy-power","statshub"})
        self.assertEqual(len(item["fixtures"]),2)

    def test_count_only_on_sound_sheet(self):
        self.game["error"]="held-sheet"
        r,=apply_names(self.people,self.review,[row("Outside")],[self.game],DAY)
        self.assertEqual(r["status"],"review")

    def test_roles_from_original_sheet_fields(self):
        from football_shots_extract import verified_roster
        raw=dict(event_id=9,lineup_status="confirmed",lineups={
            "home":dict(team_id=1,players=[dict(id=4,name="Starter")],substitutes=[dict(id=5,name="Bench")]),
            "away":dict(team_id=2,players=[dict(id=6,name="Visitor")])})
        starters={}
        sheet=verified_roster(9,1,2,raw,starters=starters)
        self.assertEqual(starters["home"],[[4,"Starter",None]])
        self.assertEqual(len(sheet["home"]),2)
        from football_prop_projection import archive_fixtures
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            pointer=root/"match-evidence-v1/fixtures/9/current.json"
            pointer.parent.mkdir(parents=True)
            pointer.write_text(json.dumps(dict(fixture=dict(id=9,event_date=KICK,home_team_id=1,away_team_id=2),
                              lineup_stages={"confirmed":{"status":"confirmed"}})))
            with patch("football_identity_evidence.load_payload",return_value=raw):
                result,=archive_fixtures(root,[],{1:"H",2:"A"},{},{})
            self.assertEqual(result["starters"],{"H":[[4,"Starter",None]],"A":[[6,"Visitor",None]]})
            self.assertEqual(len(result["sheet"]["H"]),2)

    def test_missing_starters_grouped_and_suggestions_are_fixture_local(self):
        from football_prop_coverage import starter_report
        other=dict(self.game,id="89",kickoff="2026-12-10T18:00:00Z")
        names=[row("Ana Mendez"),row("Dann Grey"),row("Joe Cole",priced_markets=[]),
               row("Sub"),row("Joe Cole",source="statshub"),row("Ana Mendez",event="p2",kickoff=other["kickoff"])]
        boards=[row(None),row(None,event="p2",kickoff=other["kickoff"])]
        results=apply_names(self.people,self.review,names,[self.game,other],DAY)
        cov=starter_report(self.people,self.review,results,[self.game,other],boards,DAY)
        self.assertEqual(cov["totals"]["starters"],6)
        self.assertEqual(cov["totals"]["missing"],4)
        self.assertEqual(cov["totals"]["missing_shots_on_target"],6)
        self.assertEqual(len(cov["fixtures"]),2)
        by_name={r["text"]:r for r in self.review.values() if r["kind"]=="paddy-power-starter"}
        self.assertEqual(set(by_name),{"Dan Grey","Joe Cole"})
        self.assertEqual(set(by_name["Dan Grey"]["fixtures"]),{"88","89"})
        self.assertIn("Dann Grey",by_name["Dan Grey"]["suggestions"])
        self.assertEqual(cov["fixtures"][1]["missing_players"][0]["suggestions"],[])
        self.assertFalse(any(s["text"]=="Dann Grey" for s in self.people["2"].get("spellings",[])))
        starter_report(self.people,self.review,[],[],[],DAY)
        self.assertEqual(by_name["Dan Grey"]["status"],"resolved")

    def test_no_quote_or_no_sheet_and_duplicate_board_do_not_shrink_denominator(self):
        from football_prop_coverage import starter_report
        boards=[row(None),row(None,event="other"),row(None,event="next",kickoff="2026-12-11T18:00:00Z")]
        cov=starter_report(self.people,self.review,[],[self.game],boards,DAY)
        self.assertEqual(cov["totals"]["assessed_fixtures"],1)
        self.assertEqual(cov["totals"]["unassessed_fixtures"],1)
        self.assertEqual(cov["totals"]["missing"],3)

    def test_excluded_fixture_is_listed_without_opening_starter_bias_items(self):
        from football_prop_coverage import starter_report
        cov=starter_report(self.people,self.review,[],[dict(self.game,outcome_check="differ")],[row(None)],DAY)
        self.assertEqual(cov["fixtures"][0]["status"],"excluded-team-totals")
        self.assertEqual(cov["totals"]["excluded_fixtures"],1)
        self.assertEqual(cov["totals"]["starters"],0)
        self.assertFalse(self.review)

    def test_price_free_capture_marks_only_valid_prematch_shot_markets(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            f=root/"prices/odds-api-io/epl/2026-12.json.gz"
            f.parent.mkdir(parents=True)
            base=dict(home="Home",away="Away",date=KICK,asked=["Paddy Power"])
            odds=[{"label":"Ana Mendez","over":"1.91","hdp":0.5},{"label":"Dan Grey","over":"N/A","hdp":1.5}]
            m=dict(name="Player Shots",updatedAt=DAY+"T17:00:00Z",odds=odds)
            late=dict(m,name="Player Shots on Target",updatedAt=KICK)
            bad=dict(m,odds=[dict(odds[0],over="1.92")])
            f.write_bytes(gzip.compress(json.dumps(dict(events={
                "1":dict(base,id=1,books={"Paddy Power":[m,late]}),"2":dict(base,id=2,books={}),
                "3":dict(base,id=3,books={"Paddy Power":[m,bad]})})).encode()))
            boards=[]
            rows=list(paddy_rows(root,lambda scope,text:text,prices=False,boards=boards))
            found={(r["event"],r["name"]):r["priced_markets"] for r,q in rows}
            self.assertEqual(found["1","Ana Mendez"],["shots"])
            self.assertEqual(found["1","Dan Grey"],[])
            self.assertEqual(found["3","Ana Mendez"],[])
            self.assertEqual({r["event"] for r in boards},{"1","2","3"})
