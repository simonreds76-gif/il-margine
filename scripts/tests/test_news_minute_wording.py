"""Puado (Espanyol v Celta, 14 Dec 2026) came on late: the article read "in 1 minutes"."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from football_feed_news import context_sentences


class MinuteWording(unittest.TestCase):
    def sentence(self, minutes):
        stats = {"minutes": minutes, "goals": 0, "shots": 1, "onTarget": 0}
        return context_sentences("Javier Puado", "Espanyol", stats, [])[0]

    def test_one_minute(self):
        self.assertTrue(self.sentence(1).endswith("in 1 minute."))

    def test_more_minutes(self):
        self.assertTrue(self.sentence(90).endswith("in 90 minutes."))


if __name__ == "__main__":
    unittest.main()
