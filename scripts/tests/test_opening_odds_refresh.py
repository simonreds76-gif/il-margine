"""Opening odds follow each release, and can never stop or damage one."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import opening_odds_refresh as opening

GOOD = '''import json, sys
from pathlib import Path
root = Path(sys.argv[sys.argv.index('--root') + 1])
(root / 'public/return-atlas/opening/atp-new.json').write_text(sys.argv[1] + sys.argv[2])
(root / 'public/return-atlas/opening/atp-old.json').unlink()
(root / 'src/data/return-atlas-opening.json').write_text('{"new":1}')
'''
BAD = GOOD + "raise SystemExit('saved opening prices changed')\n"


def run(args, cwd=None, env=None, timeout=60):
    done = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout


class OpeningOddsRefresh(unittest.TestCase):
    def release(self, folder, builder):
        root = Path(folder)
        for path, text in {'scripts/build_opening_odds.py': builder, 'src/data/return-atlas-opening.json': '{"old":1}',
                           'public/return-atlas/opening/atp-old.json': 'old', 'page.txt': 'page'}.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        for args in (['init', '-q'], ['config', 'user.name', 't'], ['config', 'user.email', 't@example.invalid'], ['add', '.'], ['commit', '-qm', 'x']):
            run(['git', *args], root)
        return root

    def test_a_good_refresh_returns_only_its_own_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.release(folder, GOOD)
            paths, report = opening.refresh(run, root, root / 'cache', '2026-12-24')
            self.assertEqual(report['status'], 'refreshed')
            run(['git', 'add', '--', *paths], root)
            self.assertEqual(sorted(run(['git', 'diff', '--cached', '--name-only', '--no-renames'], root).split()),
                             ['public/return-atlas/opening/atp-new.json', 'public/return-atlas/opening/atp-old.json', 'src/data/return-atlas-opening.json'])

    def test_a_failed_refresh_restores_the_last_good_files_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.release(folder, BAD)
            paths, report = opening.refresh(run, root, root / 'cache', '2026-12-24')
            self.assertEqual(paths, [])
            self.assertEqual(report['status'], 'retained_previous')
            self.assertIn('saved opening prices changed', report['error'])
            self.assertEqual(run(['git', 'status', '--porcelain'], root), '')

    def test_nothing_happens_before_the_site_has_opening_odds(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(opening.refresh(run, Path(folder), Path(folder), '2026-12-24'), ([], {'status': 'not_installed'}))

    def test_the_release_step_uses_it_before_the_size_check(self):
        source = (SCRIPTS / 'refresh-return-atlas.py').read_text(encoding='utf-8')
        stage = source[source.index('def stage_on_production'):source.index('def validate_deployment_identity')]
        self.assertLess(stage.index('refresh_opening_odds('), stage.index('check_static_budget(destination)'))
        self.assertLess(stage.index('trim_release_archives('), stage.index('refresh_opening_odds('))


if __name__ == '__main__':
    unittest.main()
