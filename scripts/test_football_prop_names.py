import unittest
from football_prop_names import NameIndex, decide, apply_names, match_game, fixture_index

def person(i, name, club):
    return {"id": i, "ids": {"feed": int(i)}, "name": name, "status": "confirmed",
            "clubs": [{"club": club, "status": "confirmed", "how": "squad list", "from": "2026-09-01", "to": None}]}

class PropNamesTest(unittest.TestCase):
    def setUp(self):
        self.people = {"1": person("1", "Fábio Vieira", "H"), "2": person("2", "Other", "A")}
        self.index = NameIndex(self.people)
        self.sheet = {"H": [[1, "Fábio Vieira"]], "A": [[2, "Other"]]}
        self.game = ("2026-12-01T18:00:00Z", "H", "A")

    def link(self, sheet, name="Fabio Vieira", side=None):
        return decide(self.index, self.game, sheet, name, side)

    def test_sheet_searches_both_teams_including_when_side_supplied(self):
        self.assertEqual(self.link(self.sheet), ("1", "H", "verified-sheet"))
        self.sheet["A"].append([2, "Fabio Vieira"])
        self.assertEqual(self.link(self.sheet, side="H")[0], None)
        self.sheet["A"].pop()
        self.sheet["H"].append([9, "Fabio Vieira"])
        self.assertIsNone(self.link(self.sheet)[0])

    def test_no_registry_rescue_on_bad_or_negative_sheet(self):
        self.assertIsNone(self.link(self.sheet, side="A")[0])
        self.assertIsNone(self.link({"H": [], "A": [[2, "Other"]]})[0])
        self.assertIsNone(self.link({"H": [[None, "Fabio Vieira"]], "A": [[2, "Other"]]})[0])
        self.assertIsNone(self.link({"H": [[3, "Not him"]], "A": [[2, "Other"]]})[0])
        self.assertIsNone(self.link(self.sheet, "F. Vieira")[0])

    def test_fallback_unique_across_both_clubs_and_on_date(self):
        self.assertEqual(self.link(None), ("1", "H", "dated-registry"))
        self.people["2"]["name"] = "Fabio Vieira"
        self.index = NameIndex(self.people)
        self.assertIsNone(self.link(None, side="H")[0])
        self.people["2"]["clubs"][0]["to"] = "2026-11-30"
        self.index = NameIndex(self.people)
        self.assertEqual(self.link(None)[0], "1")
        self.people["1"]["clubs"][0]["status"] = "review"
        self.index = NameIndex(self.people)
        self.assertIsNone(self.link(None)[0])

    def test_fixture_key_includes_full_kickoff_order_and_unique_event(self):
        f = {"id":"3","kickoff":self.game[0],"home":"H","away":"A","sheet":self.sheet}
        catalog = fixture_index([f])
        self.assertEqual(match_game(catalog, self.game), f)
        self.assertIsNone(match_game(catalog, (self.game[0],"A","H")))
        self.assertIsNone(match_game(catalog, ("2026-12-01T15:00:00Z","H","A")))
        self.assertEqual(match_game(fixture_index([f, dict(f,id="4")]), self.game)["error"], "ambiguous-fixture")

    def test_registry_fallback_needs_a_dated_squad_observation_in_that_spell(self):
        self.people["1"]["clubs"][0]["how"]="line-up"
        self.index=NameIndex(self.people)
        self.assertIsNone(self.link(None)[0])
        self.index=NameIndex(self.people,{(1,"H"):["2026-12-02"]})
        self.assertIsNone(self.link(None)[0])
        self.index=NameIndex(self.people,{(1,"H"):["2026-11-20"]})
        self.assertEqual(self.link(None)[0],"1")

    def test_incomplete_or_cross_listed_sheet_cannot_prove_uniqueness(self):
        self.sheet["A"].append([10,None])
        self.assertIsNone(self.link(self.sheet)[0])
        self.sheet["A"][-1]=[1,"Different spelling"]
        self.assertIsNone(self.link(self.sheet)[0])

    def test_projection_replay_spot_check_and_id_collision(self):
        base = dict(source="statshub", event="e", kickoff=self.game[0], home="H", away="A")
        fixture = dict(id="3",kickoff=self.game[0],home="H",away="A",sheet=self.sheet)
        names = [dict(base, name="Fabio Vieira", club="H", source_id="77"),
                 dict(base, name="Other", club="A", source_id="77")]
        review = {}
        results = apply_names(self.people,review,names,[fixture],"2026-12-01")
        self.assertTrue(all(r["reason"]=="source-id-collision" for r in results))
        names.pop()
        results = apply_names(self.people,review,names,[fixture],"2026-12-02")
        self.assertEqual(results[0]["status"], "probable")
        self.assertEqual(self.people["1"]["spellings"][0]["rule"], "verified-sheet")
        from football_identity_review import fingerprint
        review["dispute"]={"kind":"spot-check","link":{"key":fingerprint("1","spelling","statshub","Fabio Vieira","H")}}
        self.assertIsNone(apply_names(self.people,review,names,[fixture],"2026-12-03")[0]["player"])

    def test_paddy_fixture_evidence_checks_bookmaker_shirt_or_position(self):
        fixture = self.paddy_fixture()
        for fields, expected in [
            ({"shirt": 8}, ("confirmed", "fixture-name-shirt")),
            ({"position": "MF"}, ("confirmed", "fixture-name-position")),
            ({}, ("probable", "verified-sheet")),
        ]:
            with self.subTest(fields=fields):
                result, = self.paddy_links(fixture, **fields)
                self.assertEqual((result["status"], result["reason"]), expected)
                saved, = self.people["1"]["spellings"]
                self.assertEqual((saved["status"], saved["rule"]), expected)
                if fields:
                    self.assertEqual(saved["evidence"]["fixture"], "3")
                    self.assertEqual(saved["evidence"]["side"], "home")

    def test_paddy_unique_compatible_name_is_probable_and_counts_as_coverage(self):
        from football_prop_coverage import starter_report

        fixture = self.paddy_fixture()
        quote = dict(self.paddy_row(name="F. Vieira"), priced_markets=["shots"])
        review = {}
        results = apply_names(self.people, review, [quote], [fixture], "2026-12-01")
        result, = results
        self.assertEqual((result["player"], result["linked_club"], result["status"], result["reason"]),
                         ("1", "H", "probable", "fixture-compatible-name"))
        coverage = starter_report(self.people, review, results, [fixture], [quote], "2026-12-01")
        self.assertEqual(coverage["totals"]["missing"], 1)
        self.assertEqual(coverage["totals"]["missing_exact_only"], 2)
        self.assertEqual(coverage["totals"]["recovered_by_fixture"], 1)
        self.assertIsNotNone(next(r for r in review.values() if r["text"] == "Other"))

    def test_paddy_compatible_name_with_independent_shirt_is_confirmed(self):
        result, = self.paddy_links(self.paddy_fixture(), name="Vieira, F.", shirt=8)
        self.assertEqual((result["player"], result["status"], result["reason"]),
                         ("1", "confirmed", "fixture-name-shirt"))

    def test_paddy_rejects_shirt_only_or_contradictory_evidence(self):
        fixture = self.paddy_fixture()
        for fields, expected in [
            ({"name": "João Vieira", "shirt": 8}, "shirt-only"),
            ({"name": "Somebody Else", "shirt": 8}, "shirt-only"),
            ({"shirt": 4}, "conflicting-shirt"),
            ({"shirt": 8, "position": "GK"}, "conflicting-position"),
            ({"club": "A", "shirt": 8}, "source-club-conflict"),
        ]:
            with self.subTest(fields=fields):
                result, = self.paddy_links(fixture, **fields)
                self.assertEqual((result["player"], result["status"], result["reason"]), (None, "review", expected))

    def test_paddy_rejects_ambiguous_side_even_if_the_shirt_favours_one(self):
        fixture = self.paddy_fixture()
        self.sheet["A"] = [[2, "Filipe Vieira"]]
        result, = self.paddy_links(fixture, name="F. Vieira", shirt=8, club=None)
        self.assertIsNone(result["player"])
        self.sheet["H"].append([3, "Freddie Vieira"])
        result, = self.paddy_links(fixture, name="F. Vieira", shirt=8)
        self.assertIsNone(result["player"])

    def test_paddy_sheet_proof_cannot_come_from_another_kickoff_fixture_or_source(self):
        fixture = self.paddy_fixture()
        for fixture, fields in [
            (dict(fixture, kickoff="2026-12-01T19:00:00Z"), {}),
            (dict(fixture, error="held-sheet"), {}),
            (fixture, {"away": "B"}),
            (fixture, {"source": "statshub"}),
        ]:
            with self.subTest(fields=fields, fixture=fixture["kickoff"]):
                result, = self.paddy_links(fixture, shirt=8, **fields)
                self.assertNotEqual(result["status"], "confirmed")
                self.assertNotIn(result["reason"], {"fixture-name-shirt", "fixture-name-position"})

    def test_paddy_confirmation_is_retracted_when_independent_proof_disappears(self):
        fixture = self.paddy_fixture()
        self.paddy_links(fixture, shirt=8)
        result, = self.paddy_links(fixture)
        self.assertEqual(result["status"], "probable")
        self.assertFalse(self.people["1"]["spellings"][0].get("evidence"))

    def test_compatible_fixture_spelling_preserves_existing_repeated_links(self):
        fixtures, rows = [], []
        for day, label in enumerate(("Vieira Fábio", "Vieira Fábio", "Vieira Fábio"), 1):
            kick = f"2026-12-0{day}T18:00:00Z"
            fixtures.append(dict(self.paddy_fixture(), id=str(day), kickoff=kick,
                                 sheet={"H": [[1, label]], "A": [[2, "Other"]]}))
            rows.append(self.paddy_row(kickoff=kick, event=str(day), club=None))
        results = apply_names(self.people, {}, rows, fixtures, "2026-12-04")
        self.assertTrue(all(r["player"] == "1" and r["reason"] == "repeated-near-match" for r in results))

    def test_unsided_abbreviation_cannot_create_single_fixture_link(self):
        result, = self.paddy_links(self.paddy_fixture(), name="F. Vieira", club=None)
        self.assertEqual(result["status"], "absent")

    def paddy_fixture(self):
        return dict(id="3", kickoff=self.game[0], home="H", away="A", sheet=self.sheet,
                    starters={"H": [[1, "Fábio Vieira", "M"]], "A": [[2, "Other", "D"]]},
                    kit={"H": [["Fábio Vieira", "M", 8]], "A": [["Other", "D", 4]]})

    def paddy_row(self, **fields):
        return dict({"source": "paddy-power", "event": "pp", "kickoff": self.game[0], "home": "H",
                     "away": "A", "name": "Fabio Vieira", "club": "H", "source_id": None}, **fields)

    def paddy_links(self, fixture, **fields):
        return apply_names(self.people, {}, [self.paddy_row(**fields)], [fixture], "2026-12-01")
