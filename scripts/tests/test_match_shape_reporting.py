"""The weekly Match Shape text never breaks the weekly report when the snapshot is partial (KeyError 'fixtures')."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from match_shape_reporting import weekly_text


class PartialSnapshot(unittest.TestCase):
    def test_a_snapshot_without_counts_says_so_instead_of_crashing(self):
        text = weekly_text({"capture": {"state": "UNREADABLE"}, "operational": {"state": "UNREADABLE"}})
        self.assertIn("Match Shape", text)
        self.assertIn("incomplete", text)
        self.assertIn("health unreadable", text)

    def test_a_snapshot_with_counts_but_no_arms_still_reports_the_counts(self):
        text = weekly_text({"fixtures": 12, "contracts": 30, "settled_fixtures": 4})
        self.assertIn("12 fixtures / 30 contracts; 4 independently settled fixtures.", text)
        self.assertIn("incomplete", text)

    def test_an_empty_snapshot_keeps_its_old_line(self):
        self.assertEqual(weekly_text({}), "Match Shape: paper snapshot unavailable.")


if __name__ == "__main__":
    unittest.main()
