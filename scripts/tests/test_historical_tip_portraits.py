import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from historical_tip_portraits import choose, evidence, index_names


class HistoricalPortraitTest(unittest.TestCase):
    def setUp(self):
        self.sight = {"p": {"2026-02-01": {"a"}, "2026-02-10": {"a"}}}
        self.people = {"p": {"name": "João Silva", "status": "confirmed", "clubs": []}}

    def match(self, day="2026-02-05", name="Silva", clubs=("a",)):
        return choose(day, name, clubs, index_names(self.people), self.people, self.sight)

    def test_dated_spell_needs_no_opponent_or_exact_fixture(self):
        self.assertEqual(self.match(), ("p","a","bounded-spell"))
        self.assertEqual(self.match("2026-02-01","Joao Silva"), ("p","a","dated-appearance"))
        self.assertIsNone(self.match(name="Ilva"))
        self.assertIsNone(self.match(clubs=("b",)))

    def test_never_project_backwards_or_across_a_transfer_or_long_gap(self):
        self.assertIsNone(self.match("2026-01-31"))
        self.assertIsNone(self.match("2026-02-11"))
        self.sight["p"]["2026-02-06"] = {"b"}
        self.assertIsNone(self.match())
        self.sight["p"] = {"2025-12-01":{"a"}, "2026-04-30":{"a"}}
        self.assertIsNone(self.match())

    def test_namesakes_and_disputed_spells_are_held(self):
        self.people["q"] = dict(self.people["p"], name="Another Silva")
        self.sight["q"] = {"2026-02-05":{"b"}}
        self.assertIsNone(self.match(clubs=("a","b")))
        self.people["p"]["clubs"] = [{"club":"a","from":"2026-02-03","to":None,"status":"review"}]
        self.assertIsNone(self.match())

    def test_confirmed_map_spell_and_club_specific_spelling(self):
        self.sight.clear()
        self.people["p"].update(clubs=[{"club":"a","from":"2026-01-01","to":"2026-02-08","status":"confirmed"}],
            spellings=[{"text":"Silvinho","club":"a","status":"confirmed"},
                       {"text":"Other","club":"b","status":"confirmed"}])
        self.assertEqual(self.match(name="Silvinho"), ("p","a","map-spell"))
        self.assertIsNone(self.match(name="Other"))
        self.assertIsNone(self.match("2026-02-09"))
        self.people["p"]["merged_into"]="q"
        self.assertIsNone(self.match())

    def test_one_player_with_conflicting_teams_cannot_be_picked(self):
        self.sight["p"]["2026-02-05"] = {"a","b"}
        self.assertIsNone(self.match())

    def test_sightings_near_the_tip_must_not_disagree_within_fourteen_days(self):
        self.sight["p"]["2026-01-28"] = {"b"}
        self.assertIsNone(self.match())

    def test_a_confirmed_registration_can_close_a_short_gap(self):
        self.sight["p"].pop("2026-02-10")
        self.people["p"]["clubs"] = [{"club":"a","from":"2026-02-12","to":None,"status":"confirmed"}]
        self.assertEqual(self.match(), ("p","a","bounded-spell"))

    def test_club_scoped_qualified_spelling_needs_direct_appearance(self):
        self.people["p"]["spellings"] = [{"text":"Test Alias","club":"a","rule":"repeated-near-match",
                                          "status":"probable","qualified_at":"2026-01-29T09:00:00Z"}]
        self.assertIsNone(self.match(name="Test Alias"))
        self.assertEqual(self.match("2026-02-01","Test Alias"), ("p","a","dated-appearance"))

    def test_cup_evidence_requires_unique_full_name_and_club_and_respects_hold(self):
        from historical_tip_portraits import cup_sightings
        row = {"name":"João Silva", "slug":"joao-silva"}
        cups = {"team":{"members":[row], "players":{"joao-silva":[{"date":"2026-01-31T19:00:00Z"}]}}}
        self.people["p"]["clubs"] = [{"club":"a","from":"2026-02-12","to":None,"status":"confirmed"}]
        self.people["p"]["name"] = "Joao Silva"
        self.sight.clear()
        cup_sightings(cups, {"team":{"a"}}, self.people, self.sight, {"atlas-portrait/2026-27/team/joao-silva":None})
        self.assertFalse(self.sight)
        cup_sightings(cups, {"team":{"a"}}, self.people, self.sight, {})
        self.assertEqual(self.match("2026-01-31"), ("p","a","dated-appearance"))
