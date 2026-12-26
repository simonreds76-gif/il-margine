"""The previous goalscorer model's picks were retired by the owner on 7 Dec 2026: the record stays, nothing new is issued."""
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import fair_odds_board as BOARD

PIPELINE = runpy.run_path(str(SCRIPTS / "run-goalscorer-pipeline.py"), run_name="retired_signals_pipeline_test")
LAB = runpy.run_path(str(SCRIPTS / "generate-fair-odds-lab.py"), run_name="retired_signals_lab_test")


class Setting(unittest.TestCase):
    def root(self, setting=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "data/goalscorer").mkdir(parents=True)
        if setting is not None:
            (root / BOARD.BOARD_MODEL_FILE).write_text(json.dumps(setting))
        return root

    def test_picks_are_retired_only_when_the_setting_says_so(self):
        self.assertTrue(BOARD.old_signals_retired(self.root({"model": "goalscorer_v3", "old_model_signals": "retired"})))
        self.assertFalse(BOARD.old_signals_retired(self.root({"model": "goalscorer_v3"})))
        self.assertFalse(BOARD.old_signals_retired(self.root()))

    def test_the_repository_setting_retires_them(self):
        self.assertTrue(BOARD.old_signals_retired(SCRIPTS.parent))


class Pipeline(unittest.TestCase):
    def test_a_retired_model_appends_no_new_picks(self):
        self.assertEqual(PIPELINE["signal_step"](track=True, settle=False, retired=True), "none")

    def test_open_picks_can_still_be_settled_after_retirement(self):
        self.assertEqual(PIPELINE["signal_step"](track=True, settle=True, retired=True), "settle")

    def test_before_retirement_tracking_appends_as_it_did(self):
        self.assertEqual(PIPELINE["signal_step"](track=True, settle=False, retired=False), "append")
        self.assertEqual(PIPELINE["signal_step"](track=False, settle=False, retired=False), "none")


class Site(unittest.TestCase):
    def test_a_retired_model_publishes_no_signals(self):
        entries = [("candidate", {"id": "a"}), ("candidate", {"id": "b"})]
        self.assertEqual(LAB["issued"](entries, retired=True), [])
        self.assertEqual(LAB["issued"](entries, retired=False), entries)


if __name__ == "__main__":
    unittest.main()
