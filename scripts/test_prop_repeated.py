import unittest
from football_prop_names import apply_names
from football_prop_coverage import starter_report
from football_prop_projection import restore_sheet_ids
from football_prop_repeated import near


class RepeatedTest(unittest.TestCase):
    def test_compound_names_and_punctuation_need_a_given_and_a_family_name(self):
        self.assertTrue(near("j. e. north","james ellis north"))
        self.assertTrue(near("j. e. north","ellis north"))
        self.assertTrue(near("jamie north brown","jamie north"))
        self.assertTrue(near("j. north","jamie north brown"))
        self.assertTrue(near("pat o'neill","pat oneill"))
        self.assertTrue(near("rafael junior","rafael jr."))
        self.assertFalse(near("jamie north","jamie west"))
        self.assertFalse(near("j. e. north","robin north"))
        self.assertFalse(near("j. north brown","j. north white"))
        self.assertFalse(near("e. north","james ellis north"))
        self.assertFalse(near("jamie north and robin white","jamie north"))
        self.assertFalse(near("jamie north to score","jamie north"))
        self.assertFalse(near("jamie north to have 1 or more shots","jamie north"))
        self.assertFalse(near("jamie north & robin white","jamie north"))

    def setUp(self):
        self.people={str(n):dict(id=str(n),ids={"feed":n},status="confirmed",name=s) for n,s in
                     ((1,"Dan Grey"),(2,"Alan Keep"),(3,"Bob Green"),(4,"Dane Gray"))}
        self.fs=[]; self.rows=[]
        for i in range(4):
            when=f"2026-01-0{i+1}T15:00:00Z"
            sheet={"H":[[1,"D. Grey"],[2,"Alan Keep"]],"A":[[3,"Bob Green"]]}
            starters={"H":[[1,"D. Grey","F"],[2,"Alan Keep","G"]],"A":[[3,"Bob Green","D"]]}
            self.fs.append(dict(id=str(i),kickoff=when,home="H",away="A",sheet=sheet,starters=starters))
            self.rows.append(dict(source="paddy-power",event=str(i),home="H",away="A",kickoff=when,
                                  name="Daniel Grey",priced_markets=["shots"],club=None,source_id=None))

    def resolve(self,rows=None):
        return apply_names(self.people,{},self.rows if rows is None else rows,self.fs,"2026-02-01")

    def test_distinct_native_fixtures_and_kickoff_for_research(self):
        r=self.resolve([self.rows[0],dict(self.rows[0],event="dup"),self.rows[1]])
        self.assertTrue(all(x["status"]=="absent" for x in r))
        results=self.resolve(list(reversed(self.rows)))
        for row in results:
            self.assertEqual((row["player"],row["reason"],row["status"]),("1","repeated-near-match","probable"))
            self.assertEqual(row["qualified_at"],self.fs[2]["kickoff"])
            self.assertEqual(row["support_fixtures"],["0","1","2","3"])
        self.assertEqual(self.people["1"]["spellings"][0]["rule"],"repeated-near-match")

    def test_club_scoped_threshold_and_both_teams_including_subs(self):
        self.fs[2]["sheet"]["A"].append([4,"Dane Grey"])
        self.assertFalse(any(r["player"] for r in self.resolve()))
        self.fs[2]["sheet"]["A"].pop()
        for i in (2,3):
            self.fs[i]["home"]=self.rows[i]["home"]="X"
            self.fs[i]["sheet"]["X"]=self.fs[i]["sheet"].pop("H")
        self.assertFalse(any(r["player"] for r in self.resolve()))

    def test_alternative_player_exact_elsewhere_vetoes_all_near_rows(self):
        self.fs[-1]["sheet"]["A"].append([4,"Daniel Grey"])
        self.assertEqual([r["player"] for r in self.resolve()],[None,None,None,"4"])

    def test_invalid_exact_or_ambiguous_rows_never_become_near(self):
        self.fs[3]["sheet"]["A"].append([None,"Daniel Grey"])
        self.assertFalse(any(r["reason"]=="repeated-near-match" for r in self.resolve()))
        self.fs[3]["sheet"]["A"].pop()
        self.fs[3]["error"]="held-sheet"
        r=self.resolve()
        self.assertEqual(r[3]["reason"],"held-sheet")
        self.assertTrue(all(x["reason"]=="repeated-near-match" for x in r[:3]))

    def test_other_spelling_already_linked_or_competing_aliases_block(self):
        self.people["1"]["spellings"]=[dict(source="paddy-power",text="Different Name",status="confirmed")]
        self.assertFalse(any(r["player"] for r in self.resolve()))
        self.people["1"]["spellings"]=[]
        rows=self.rows+[dict(self.rows[0],name="D. Grey")]
        self.assertTrue(all(r["player"] is None for r in self.resolve(rows)[:4]))
        self.people["1"]["spellings"]=[]
        self.assertFalse(any(r["player"] for r in self.resolve(self.rows+[dict(x,name="Dan Grey") for x in self.rows])))

    def test_no_other_source_or_unsided_guess_on_no_sheet(self):
        self.assertFalse(any(r["player"] for r in self.resolve([dict(x,source="statshub") for x in self.rows])))
        self.assertFalse(any(r["player"] for r in self.resolve([dict(x,club="A") for x in self.rows])))
        self.fs[-1]["sheet"]=None
        self.assertIsNone(self.resolve()[-1]["player"])

    def test_outfield_coverage_reports_both_samples_and_excludes_keeper_reviews(self):
        results=self.resolve()
        review={}
        report=starter_report(self.people,review,results,self.fs,self.rows,"2026-02-01")
        self.assertEqual(report["totals"]["starters"],8)
        self.assertEqual(report["totals"]["goalkeepers"],4)
        self.assertEqual(report["totals"]["missing_exact_only"],8)
        self.assertEqual(report["totals"]["missing"],4)
        self.assertEqual(report["totals"]["missing_at_kickoff"],6)
        self.assertEqual(report["fixtures"][0]["qualified_later"][0]["name"],"D. Grey")
        self.assertFalse(report["fixtures"][2]["qualified_later"])
        self.assertEqual({r["text"] for r in review.values()},{"Bob Green"})
        self.fs[0]["starters"]["H"][0]=[1,"D. Grey"]
        report=starter_report(self.people,{},results,self.fs,self.rows,"2026-02-01")
        self.assertEqual(report["fixtures"][0]["status"],"starter-position-unavailable")

    def test_disputed_spelling_stays_held(self):
        from football_identity_review import fingerprint
        review={"spot":{"kind":"spot-check","link":{"key":fingerprint("1","spelling","paddy-power","Daniel Grey","H")}}}
        self.assertFalse(any(r["player"] for r in apply_names(self.people,review,self.rows,self.fs,"2026-02-01")))

    def test_conflicting_native_proof_and_missing_ids_stay_unknown(self):
        f=self.fs[0]
        f["sheet"]["H"][0][0]=None
        f["native_sheet_ids"]={"H":[[1,"D. Grey"],[4,"D. Grey"]]}
        restore_sheet_ids(f)
        self.assertIsNone(f["sheet"]["H"][0][0])
        self.people["manual"]=dict(id="manual",ids={},status="confirmed",name="Another Player")
        self.assertIsNone(self.resolve([dict(self.rows[0],name="D. Grey")])[0]["player"])

    def test_replay_withdraws_a_previously_qualified_spelling(self):
        self.resolve()
        self.assertTrue(self.people["1"]["spellings"])
        self.assertTrue(all(not row["player"] for row in self.resolve(self.rows[:2])))
        self.assertFalse(self.people["1"]["spellings"])

    def test_sheet_mononym_needs_independent_full_name_and_three_unique_games(self):
        self.people["1"]["name"]="Daniel Grey"
        for fixture in self.fs:
            fixture["sheet"]["H"][0][1]="Daniel"
        self.assertTrue(all(r["reason"]=="repeated-near-match" for r in self.resolve()))
        self.people["1"]["name"]="Someone Else"
        self.assertFalse(any(r["player"] for r in self.resolve()))
        self.people["1"]["name"]="Daniel Grey"
        self.fs[-1]["sheet"]["H"][0][1]="Unrelated"
        self.assertIsNone(self.resolve()[-1]["player"])
