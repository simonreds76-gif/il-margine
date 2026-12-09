"""Bet365 player prop prices from MoviOdds go only to the private copy, never into the public repo."""
import unittest
from pathlib import Path

import yaml

FLOW = Path(__file__).resolve().parents[2] / ".github/workflows/goalscorer-hot-live.yml"


def steps():
    jobs = yaml.safe_load(FLOW.read_text())["jobs"]
    return {s.get("name"): s for job in jobs.values() for s in job.get("steps", [])}


class PropArchiveTests(unittest.TestCase):
    def test_prop_snapshots_are_written_outside_the_workspace(self):
        env = steps()["Refresh Bet365 scorer prices from MoviOdds"]["env"]
        self.assertEqual(env["MOVIODDS_PROP_SNAPSHOT_DIR"], "${{ runner.temp }}/bet365-props")

    def test_only_the_props_folder_of_the_private_copy_is_opened(self):
        step = steps()["Open the private copy for Bet365 player prop prices"]
        self.assertEqual(step["with"]["repository"], "simonreds76-gif/il-margine-match-archive")
        self.assertEqual(step["with"]["sparse-checkout"].strip(), "/prices/moviodds-bet365-props/")
        self.assertTrue(step["continue-on-error"])

    def test_the_private_copy_is_always_removed_and_never_stops_the_run(self):
        step = steps()["Save Bet365 player prop prices privately"]
        self.assertIn("trap 'rm -rf .bet365-props-archive' EXIT", step["run"])
        self.assertIn("git add prices/moviodds-bet365-props", step["run"])
        self.assertTrue(step["continue-on-error"])


if __name__ == "__main__":
    unittest.main()
