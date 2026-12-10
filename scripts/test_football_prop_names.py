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
