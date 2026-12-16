"""The Pinnacle feed key must never be written in code: the repo is public.

16 Dec 2026: the key was found hardcoded in three scripts on golden-with-speed-insights.
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import pinnacle_key  # noqa: E402

HARDCODED = re.compile(r'''PINNACLE_API_KEY\s*=\s*["'][A-Za-z0-9_\-]{12,}["']''')


class KeyNotInCode(unittest.TestCase):
    def test_no_script_holds_a_written_key(self):
        offenders = [p.name for p in (ROOT / 'scripts').rglob('*.py') if HARDCODED.search(p.read_text(encoding='utf-8', errors='ignore'))]
        self.assertEqual(offenders, [])

    def test_the_three_scrapers_use_the_shared_reader(self):
        for name in ('pinnacle-scrape-odds.py', 'pinnacle-scrape-corners.py', 'pinnacle-scrape-goalscorer.py'):
            self.assertIn('pinnacle_key.read_key()', (ROOT / 'scripts' / name).read_text(encoding='utf-8'), name)


class ReadKey(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_environment_wins(self):
        (self.root / '.env.local').write_text('PINNACLE_API_KEY=from-file\n')
        with patch.dict(os.environ, {'PINNACLE_API_KEY': 'from-env'}):
            self.assertEqual(pinnacle_key.read_key(self.root), 'from-env')

    def test_env_local_on_the_pc(self):
        (self.root / '.env.local').write_text('# note\nOTHER=1\nPINNACLE_API_KEY="from-file"\n')
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(pinnacle_key.read_key(self.root), 'from-file')

    def test_missing_key_is_empty_not_a_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(pinnacle_key.read_key(self.root), '')


if __name__ == '__main__':
    unittest.main()
