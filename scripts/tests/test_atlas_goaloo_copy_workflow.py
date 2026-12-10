"""The atlas job opens the PC's goaloo calendar copies outside the publication checkout and points the script at them."""
import unittest
from pathlib import Path

import yaml

FLOW = Path(__file__).resolve().parents[2] / ".github/workflows/football-atlas-weekly.yml"


class Workflow(unittest.TestCase):
    def test_calendar_copies_are_opened_kept_outside_and_passed_on(self):
        jobs = yaml.safe_load(FLOW.read_text())["jobs"]
        steps = [s for job in jobs.values() for s in job.get("steps", [])]
        names = [s.get("name") for s in steps]
        opened = names.index("Open the PC's goaloo calendar copies")
        moved = names.index("Keep the calendar copies outside the publication checkout")
        update = names.index("Download, reconcile and update Atlas")
        self.assertLess(opened, moved)
        self.assertLess(moved, update)
        self.assertEqual(steps[opened]["with"]["sparse-checkout"], "/calendars/goaloo/")
        self.assertIn("rm -rf .goaloo-calendars", steps[moved]["run"])
        self.assertEqual(steps[update]["env"]["GOALOO_CALENDAR_DIR"], "${{ runner.temp }}/goaloo-calendars")


    def test_the_championship_job_gets_the_copies_too(self):
        jobs = yaml.safe_load(FLOW.read_text())["jobs"]
        steps = [s for job in jobs.values() for s in job.get("steps", [])]
        step = next(s for s in steps if s.get("name") == "Refresh separate Championship database checkpoint")
        self.assertEqual(step["env"]["GOALOO_CALENDAR_DIR"], "${{ runner.temp }}/goaloo-calendars")
        self.assertIn("Open the PC's goaloo calendar copies (Championship)", [s.get("name") for s in steps])


if __name__ == "__main__":
    unittest.main()
