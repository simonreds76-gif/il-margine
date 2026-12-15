"""Espanyol 1-1 Celta, 14 Dec 2026: Javi Puado missed a penalty at 90+7. PitchAPI says "Javi Puado", the ESPN report
"Javier Puado", so the hot capture held the match ("Penalty reports disagree"), the saved review stayed without it and
the weekly check failed at 01:57 UK. The same rule as the weekly check (#821) now applies to the hot capture and to
Penalty News, and the News article keeps its saved PitchAPI detail."""
from collections import Counter
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_football_feed_news import CASES, NewsSourceTest
from test_penalty_match_reports import PenaltyMatchReports
from penalty_news_pitch import pitch_context


class HotCapture(PenaltyMatchReports):
    def test_javi_and_javier_are_one_penalty(self):
        self.goal['participants'][0]['athlete']['displayName'] = 'Javier Player'
        self.archive.return_value = Counter({("home", "javi player", 45, 10, "scored"): 1})
        shots, _ = self.source.evidence(self.fixture)
        self.assertEqual((shots[0]['fullName'], shots[0]['minAdded']), ('Javier Player', 10))

    def test_another_first_name_still_disagrees(self):
        self.goal['participants'][0]['athlete']['displayName'] = 'Javier Player'
        self.archive.return_value = Counter({("home", "pedro player", 45, 10, "scored"): 1})
        with self.assertRaisesRegex(ValueError, 'reports disagree'):
            self.source.evidence(self.fixture)


class News(NewsSourceTest):
    def test_short_first_name_in_pitchapi_still_publishes(self):
        def short_name(inputs):
            inputs[4]["players"][0]["name"] = "Kan Diawara"     # ESPN: Kandet Diawara
        report, articles, _ = self.run_capture(CASES[2:3], corrupt=short_name)
        self.assertEqual((report["added"], report["waitingForFinalData"]), (1, []))
        self.assertEqual(articles[0]["player"], "Kandet Diawara")


class PitchContext(unittest.TestCase):
    def test_the_saved_shot_is_found_under_the_short_first_name(self):
        match = {"home": {"id": "h", "score": 1}, "away": {"id": "a", "score": 1}, "players": [{"id": "p", "name": "Javi Puado", "s": {
                     "minutes_played": 90, "goals": 0, "total_shots": 2, "ShotsOnTarget": 0, "chances_created": 1}}],
                 "shots": [{"p": "p", "team": "h", "sit": "Penalty", "ev": "Miss", "min": 90, "add": 7}]}
        self.assertIsNotNone(pitch_context(match, "home", "javier puado", 90, 7, "missed"))
        self.assertIsNone(pitch_context(match, "home", "pedro puado", 90, 7, "missed"))


del PenaltyMatchReports, NewsSourceTest

if __name__ == '__main__':
    unittest.main()
