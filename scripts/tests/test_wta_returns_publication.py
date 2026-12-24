"""The women's Return Atlas follows each release, and can never stop or damage one."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import wta_returns_publication as women

POINTER, FOLDER = 'src/data/wta-atlas-release.json', 'public/return-atlas/wta/data'
# Stands in for golden's own script: it writes a new version, drops an old one and answers on one line.
GOOD = '''import json, subprocess, sys
from pathlib import Path
args = sys.argv
root = Path(args[args.index('--release') + 1])
assert '--refresh' in args and args[args.index('--live-sha') + 1] == 'abc123' and args[args.index('--today') + 1] == '2027-01-05'
assert Path(args[args.index('--oncourt') + 1]).name == 'oncourt' and Path(args[args.index('--state') + 1]).is_dir()
(root / 'public/return-atlas/wta/data/20270104-bbbbbbbbbbbb').mkdir(parents=True)
(root / 'public/return-atlas/wta/data/20270104-bbbbbbbbbbbb/main.json').write_text('new')
subprocess.run(['git', 'rm', '-r', '-q', '--', 'public/return-atlas/wta/data/20261220-aaaaaaaaaaaa'], cwd=root, check=True)
(root / 'src/data/wta-atlas-release.json').write_text('{"version":"20270104-bbbbbbbbbbbb"}')
print('some log line')
print('WTA_RETURNS_RESULT ' + json.dumps({'paths': ['src/data/wta-atlas-release.json', 'public/return-atlas/wta/data/20270104-bbbbbbbbbbbb'],
      'removed': ['public/return-atlas/wta/data/20261220-aaaaaaaaaaaa'], 'report': {'status': 'built', 'version': '20270104-bbbbbbbbbbbb'}}))
'''
CRASH = GOOD.replace("print('some log line')", "raise SystemExit('women crashed half way')")
SAID_FAILED = '''import json
print('WTA_RETURNS_RESULT ' + json.dumps({'paths': [], 'removed': [], 'report': {'status': 'failed', 'error': 'results too old'}}))
'''
ESCAPES = '''import json
print('WTA_RETURNS_RESULT ' + json.dumps({'paths': ['src/data/return-atlas-release.json'], 'removed': [], 'report': {'status': 'built'}}))
'''


def run(args, cwd=None, env=None, timeout=60):
    done = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout


class WomensReturnsPublication(unittest.TestCase):
    def release(self, folder, script, config=True):
        root, state = Path(folder) / 'release', Path(folder) / 'state'
        files = {'src/data/wta-atlas-release.json': '{"version":"20261220-aaaaaaaaaaaa"}',
                 'public/return-atlas/wta/data/20261220-aaaaaaaaaaaa/main.json': 'old', 'page.txt': 'page'}
        if script:
            files['scripts/wta_returns_refresh.py'] = script
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        state.mkdir()
        if config:
            (state / 'config.json').write_text(json.dumps({'oncourt': str(Path(folder) / 'data' / 'oncourt')}))
        for args in (['init', '-q'], ['config', 'user.name', 't'], ['config', 'user.email', 't@example.invalid'], ['add', '.'], ['commit', '-qm', 'x']):
            run(['git', *args], root)
        return root, state

    def refresh(self, root, state):
        return women.refresh(run, root, state, 'abc123', '2027-01-05')

    def test_a_good_refresh_returns_its_own_paths_and_the_folders_it_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            root, state = self.release(folder, GOOD)
            paths, removed, report = self.refresh(root, state)
            self.assertEqual(report['status'], 'built')
            self.assertEqual([p.as_posix() for p in paths], [POINTER, FOLDER + '/20270104-bbbbbbbbbbbb'])
            self.assertEqual([p.as_posix() for p in removed], [FOLDER + '/20261220-aaaaaaaaaaaa'])
            run(['git', 'add', '--', *paths], root)
            self.assertEqual(sorted(run(['git', 'diff', '--cached', '--name-only', '--no-renames'], root).split()),
                             [FOLDER + '/20261220-aaaaaaaaaaaa/main.json', FOLDER + '/20270104-bbbbbbbbbbbb/main.json', POINTER])

    def test_a_crash_half_way_restores_the_last_good_files_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            root, state = self.release(folder, CRASH)
            paths, removed, report = self.refresh(root, state)
            self.assertEqual((paths, removed, report['status']), ([], [], 'retained_previous'))
            self.assertIn('women crashed half way', report['error'])
            self.assertEqual(run(['git', 'status', '--porcelain'], root), '')

    def test_a_refresh_that_reports_its_own_failure_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            root, state = self.release(folder, SAID_FAILED)
            paths, removed, report = self.refresh(root, state)
            self.assertEqual((paths, removed, report['status'], report['error']), ([], [], 'retained_previous', 'results too old'))
            self.assertEqual(run(['git', 'status', '--porcelain'], root), '')

    def test_paths_outside_the_womens_files_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root, state = self.release(folder, ESCAPES)
            paths, removed, report = self.refresh(root, state)
            self.assertEqual((paths, removed, report['status']), ([], [], 'retained_previous'))
            self.assertIn('outside', report['error'])

    def test_missing_machine_config_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as folder:
            root, state = self.release(folder, GOOD, config=False)
            paths, removed, report = self.refresh(root, state)
            self.assertEqual((paths, removed, report['status']), ([], [], 'retained_previous'))
            self.assertEqual(run(['git', 'status', '--porcelain'], root), '')

    def test_nothing_happens_before_golden_has_the_womens_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            root, state = self.release(folder, None)
            self.assertEqual(self.refresh(root, state), ([], [], {'status': 'not_installed'}))

    def test_the_release_step_uses_it_after_opening_odds_and_before_the_size_check(self):
        source = (SCRIPTS / 'refresh-return-atlas.py').read_text(encoding='utf-8')
        stage = source[source.index('def stage_on_production'):source.index('def validate_deployment_identity')]
        self.assertLess(stage.index('refresh_opening_odds('), stage.index('refresh_wta_returns('))
        self.assertLess(stage.index('refresh_wta_returns('), stage.index('check_static_budget(destination)'))
        self.assertLess(stage.index('removed += wta_removed'), stage.index('validate_release_diff('))


if __name__ == '__main__':
    unittest.main()
