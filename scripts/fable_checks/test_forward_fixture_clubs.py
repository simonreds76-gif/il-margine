import unittest
from unittest.mock import Mock

from fable_forward import fixture_club_lookup


KICKOFF = "2026-12-09T20:00:00Z"
COMPETITION = "champions-league"


class FixtureClubLookupTests(unittest.TestCase):
    def setUp(self):
        aliases = {
            "Liverpool": {"liverpool", "afc-liverpool"},
            "Porto": {"porto"},
            "FC Porto": {"porto"},
            "RC Lens": {"lens", "other-lens"},
        }
        names = Mock()
        names.find.side_effect = lambda scope, label: aliases.get(label, set())
        clubs = {
            "liverpool": {"name": "Liverpool FC"},
            "afc-liverpool": {"name": "AFC Liverpool"},
            "porto": {"name": "FC Porto"},
            "lens": {"name": "RC Lens"},
            "other-lens": {"name": "RC Lens"},
            "bodo": {"name": "Bod\u00f8/Glimt"},
        }
        self.schedule = {(COMPETITION, KICKOFF): {("liverpool", "porto"), ("lens", "bodo")}}
        self.names = names
        self.clubs = clubs
        self.lookup = fixture_club_lookup(names, clubs, self.schedule)

    def test_uses_both_ordered_club_ids_on_the_exact_fixture(self):
        self.assertEqual(self.lookup(COMPETITION, KICKOFF, "Liverpool", "FC Porto", "Liverpool"),
                         ("liverpool", "porto", "liverpool"))
        self.assertEqual(self.lookup(COMPETITION, KICKOFF, "RC Lens", "Bod\u00f8/Glimt", "Bod\u00f8/Glimt"),
                         ("lens", "bodo", "bodo"))

    def test_holds_ambiguity_when_kickoff_competition_or_side_differs(self):
        self.assertIsNone(self.lookup(COMPETITION, "2026-12-09T20:01:00Z", "Liverpool", "FC Porto", None)[0])
        self.assertIsNone(self.lookup("epl", KICKOFF, "Liverpool", "FC Porto", None)[0])
        self.assertIsNone(self.lookup(COMPETITION, KICKOFF, "FC Porto", "Liverpool", None)[1])
        self.assertIsNone(self.lookup(COMPETITION, KICKOFF, "Liverpool", "Unknown", None)[0])

    def test_two_compatible_fixtures_cannot_settle_the_ambiguity(self):
        self.schedule[COMPETITION, KICKOFF].add(("afc-liverpool", "porto"))
        lookup = fixture_club_lookup(self.names, self.clubs, self.schedule)
        self.assertEqual(lookup(COMPETITION, KICKOFF, "Liverpool", "FC Porto", "Liverpool"),
                         (None, "porto", "unknown"))

    def test_stated_player_club_cannot_be_guessed(self):
        self.assertEqual(self.lookup(COMPETITION, KICKOFF, "Liverpool", "FC Porto", "RC Lens"),
                         ("liverpool", "porto", "unknown"))
        self.assertEqual(self.lookup(COMPETITION, KICKOFF, "Liverpool", "FC Porto", None),
                         ("liverpool", "porto", None))
