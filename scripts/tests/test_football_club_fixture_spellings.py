import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from football_club_fixture_spellings import proofs
from football_public_export import exported


class FixtureSpellings(unittest.TestCase):
    def setUp(self):
        self.first = "2026-12-01T19:00:00Z"
        self.second = "2026-12-02T19:00:00Z"
        self.fixtures = {
            (kickoff, "A", "B"): {"id": ref, "sheet": {"A": [[1, "One"]], "B": [[2, "Two"]]}}
            for kickoff, ref in ((self.first, "1"), (self.second, "2"))
        }
        self.known = {"A", "B", "C"}

    def row(self, kickoff, event, home="North FC", away="South", scope="epl", team=""):
        return ("odds_api_io", event, scope, kickoff, home, away, team)

    def candidates(self, scope, name):
        names = {"North FC": {"A"}, "North": {"A"}, "North Town": {"A"}, "South": {"B"}}
        if scope == "serie-a" and name == "North FC":
            return {"C"}
        return names.get(name, set())

    def verify(self, rows):
        return proofs(rows, self.fixtures, self.known, self.candidates)

    def test_two_distinct_confirmed_fixtures_count_even_with_multiple_captures(self):
        first = self.row(self.first, "1")
        second = self.row(self.second, "2", team="North Town")
        self.assertEqual(self.verify([first, first]), {})
        result = self.verify([first, first, second, second])
        self.assertEqual(result["A", "North FC"], ("1", "2"))
        self.assertEqual(result["B", "South"], ("1", "2"))
        self.assertNotIn(("A", "North Town"), result)

    def test_rejects_unconfirmed_side_held_fixture_and_time_or_order_mismatch(self):
        first = self.row(self.first, "1")
        for other in (self.row(self.second, "2", "South", "North FC"),
                      self.row("2026-12-02T19:01:00Z", "2"),
                      self.row(self.second, "1")):
            self.assertEqual(self.verify([first, other]), {})
        second = self.row(self.second, "2")
        self.fixtures[self.second, "A", "B"]["error"] = "held-sheet"
        self.assertEqual(self.verify([first, second]), {})
        del self.fixtures[self.second, "A", "B"]["error"]
        self.known.remove("B")
        self.assertEqual(self.verify([first, second]), {})

    def test_cross_club_spelling_vetoes_promotion_even_without_a_third_verified_sheet(self):
        rows = [self.row(self.first, "1"), self.row(self.second, "2")]
        third = self.row("2026-12-03T19:00:00Z", "3", scope="serie-a")
        self.assertNotIn(("A", "North FC"), self.verify([*rows, third]))
        self.assertIn(("B", "South"), self.verify([*rows, third]))

    def test_fixture_with_same_opponent_can_reveal_a_conflicting_spelling(self):
        third = "2026-12-03T19:00:00Z"
        self.fixtures[third, "C", "B"] = {"id": "3", "sheet": {"C": [[3, "Three"]], "B": [[2, "Two"]]}}
        rows = [self.row(self.first, "1"), self.row(self.second, "2"), self.row(third, "3")]
        self.assertNotIn(("A", "North FC"), self.verify(rows))
        self.assertIn(("B", "South"), self.verify(rows))

    def test_only_actual_observations_veto_a_spelling_in_another_scope(self):
        rows = [self.row(self.first, "1"), self.row(self.second, "2")]
        def lookup(scope, name):
            if scope is None and name == "North FC":
                return {"A", "C"}  # An unscoped alias could name a different club.
            return self.candidates(scope, name)
        self.assertIn(("A", "North FC"), proofs(rows, self.fixtures, self.known, lookup))
        self.assertNotIn(("A", "North FC"), proofs(rows, self.fixtures, self.known, lookup,
                                                   known_names=[("C", "North FC")]))

    def test_public_projection_uses_fixture_proof_over_probable_duplicate_but_preserves_review(self):
        key = "IMC-00001"
        row = {"id": key, "name": "North", "status": "confirmed", "spellings": [
            {"text": "Nórth FC", "source": "form", "status": "probable"},
            {"text": "North FC", "source": "fixture-club-name", "status": "confirmed",
             "rule": "verified-club-spelling", "fixtures": ["private-1", "private-2"]},
        ]}
        maps = {"clubs": {key: row}, "players": {}, "leagues": {}}
        public = exported(maps, "clubs", key, row)["spellings"]
        self.assertEqual(public, [{"text": "North FC", "status": "confirmed", "rule": "verified-club-spelling"}])
        row["spellings"][0]["status"] = "review"
        self.assertEqual({s["status"] for s in exported(maps, "clubs", key, row)["spellings"]},
                         {"confirmed", "review"})
