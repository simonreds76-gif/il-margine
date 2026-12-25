"""Tennis-Data's files are for private use, not for automated downloads. No job of ours may fetch them. Saved files stay."""
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import tennis_input_freshness as freshness  # noqa: E402

# A plain mention as the source of a saved file is fine. A file or list-page address is a download.
DOWNLOAD = re.compile(r'tennis-data\.co\.uk/[^\s\'"]*(\.php|\.xlsx?|\.zip|\{)', re.I)


class NoDownloadTest(unittest.TestCase):
    def test_no_script_or_workflow_holds_a_download_address(self):
        files = [p for folder in (SCRIPTS, ROOT / '.github') for p in folder.rglob('*')
                 if p.suffix in ('.py', '.ps1', '.yml', '.mjs', '.cjs') and p != Path(__file__).resolve()]
        self.assertGreater(len(files), 100)
        self.assertEqual([p.name for p in files if DOWNLOAD.search(p.read_text(encoding='utf-8-sig', errors='replace'))], [])

    def test_the_weekly_job_has_no_download_step(self):
        text = (SCRIPTS / 'oncourt-weekly.ps1').read_text(encoding='utf-8-sig')
        self.assertNotIn('fetch-tennis-data-atp', text)
        self.assertIn('Step 11/12', text)


class FreshnessRowTest(unittest.TestCase):
    def test_the_row_says_it_is_stopped_on_purpose_and_never_alarms(self):
        item = next(i for i in freshness.INPUTS if i.id == 'tennis_data_closes')
        for day in (datetime(2026, 12, 27, 12, tzinfo=timezone.utc), datetime(2027, 6, 1, 12, tzinfo=timezone.utc)):
            row = freshness.check_input(ROOT, item, day)
            self.assertEqual(row['state'], 'FROZEN')
            self.assertNotIn(row['state'], freshness.PROBLEMS)
        self.assertIn('Saved files stay', row['detail'])


if __name__ == '__main__':
    unittest.main()
