"""The weekly Atlas job gives the manager step the private football feed's stored fixture records."""
import unittest
from pathlib import Path

import yaml

FLOW = Path(__file__).resolve().parents[2] / ".github/workflows/football-atlas-weekly.yml"


class Workflow(unittest.TestCase):
    def setUp(self):
        self.steps = yaml.safe_load(FLOW.read_text())["jobs"]["refresh"]["steps"]
        self.names = [s.get("name") for s in self.steps]

    def test_records_are_opened_kept_outside_and_passed_on(self):
        opened = self.names.index("Open the stored feed match records")
        moved = self.names.index("Keep the feed match records outside the publication checkout")
        update = self.names.index("Download, reconcile and update Atlas")
        self.assertLess(opened, moved)
        self.assertLess(moved, update)
        step = self.steps[opened]
        self.assertEqual(step["with"]["repository"], "simonreds76-gif/il-margine-match-archive")
        self.assertEqual(step["with"]["token"], "${{ secrets.MATCH_ARCHIVE_BACKUP_TOKEN }}")
        self.assertIs(step["with"]["persist-credentials"], False)
        # Only the small current fixture records: no bodies, no history.
        self.assertEqual(step["with"]["sparse-checkout"].split(), ["/match-evidence-v1/fixtures/*/current.json"])
        self.assertIs(step["with"]["sparse-checkout-cone-mode"], False)
        self.assertIn("rm -rf .feed-match-records", self.steps[moved]["run"])
        self.assertEqual(self.steps[update]["env"]["MANAGER_FEED_FIXTURES"], "${{ runner.temp }}/feed-match-records")

    def test_missing_records_leave_the_manager_step_retained_not_the_club_update_failed(self):
        # The manager step already retains the last archive on any error; the club update must still run.
        opened = self.steps[self.names.index("Open the stored feed match records")]
        self.assertIs(opened.get("continue-on-error"), True)


if __name__ == "__main__":
    unittest.main()
