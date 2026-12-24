"""The daily freshness check must read every public tennis release file it reports on."""
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / '.github/workflows/tennis-input-freshness.yml'
# One per public tennis row in scripts/tennis_input_freshness.py on golden-with-speed-insights.
RELEASE_FILES = (
    '/src/data/return-atlas-release.json',
    '/src/data/challenger-atlas-release.json',
    '/src/data/tennis-matchup-release.json',
    '/public/tennis-matchday/context.json',
    '/src/data/wta-atlas-release.json',
)


class FreshnessWorkflowTest(unittest.TestCase):
    def setUp(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
        steps = workflow['jobs']['check']['steps']
        self.checkout = next(step for step in steps if str(step.get('uses', '')).startswith('actions/checkout'))

    def test_every_release_file_is_checked_out_including_the_womens(self):
        listed = self.checkout['with']['sparse-checkout'].split()
        for path in RELEASE_FILES:
            self.assertIn(path, listed)

    def test_it_still_reads_golden_without_credentials(self):
        self.assertEqual(self.checkout['with']['ref'], 'golden-with-speed-insights')
        self.assertIs(self.checkout['with']['persist-credentials'], False)
        self.assertIs(self.checkout['with']['sparse-checkout-cone-mode'], False)


if __name__ == '__main__':
    unittest.main()
