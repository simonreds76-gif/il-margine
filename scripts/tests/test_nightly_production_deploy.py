import contextlib
import importlib.util
import io
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    'nightly_deploy', Path(__file__).resolve().parents[1] / 'nightly-production-deploy.py')
nd = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nd)

GOOD_PAGE = '<html><head><title>Il Margine</title></head><body>' + 'x' * 3000 + '</body></html>'


class FakeVercel(nd.Vercel):
    """Scripted Vercel API: alias answers in turn, builds in turn."""

    def __init__(self, live_answers, build_states=('READY',), promoted_alias=True):
        super().__init__('token', session=object(), sleep=lambda s: None)
        self.live_answers = list(live_answers)
        self.build_states = list(build_states)
        self.calls = []
        self.alias = None
        self.promoted_alias = promoted_alias

    def call(self, method, path, body=None):
        self.calls.append((method, path.split('?')[0], body))
        if path == f'/v4/aliases/{nd.DOMAIN}':
            if self.alias:
                return {'deploymentId': self.alias}
            dep_id, _ = self.live_answers[0] if len(self.live_answers) == 1 else self.live_answers.pop(0)
            self._last_live = self.live_answers[0] if len(self.live_answers) == 1 else None
            self.current = dep_id
            return {'deploymentId': dep_id}
        if path.startswith('/v13/deployments/') and path.endswith(tuple(d for d, _ in self.all_live())):
            dep_id = path.rsplit('/', 1)[1]
            return {'id': dep_id, 'meta': {'githubCommitSha': dict(self.all_live())[dep_id]}}
        if method == 'POST' and path == '/v13/deployments':
            return {'id': 'dpl_new'}
        if path == '/v13/deployments/dpl_new':
            state = self.build_states.pop(0) if len(self.build_states) > 1 else self.build_states[0]
            return {'id': 'dpl_new', 'readyState': state, 'url': 'il-margine-new.vercel.app'}
        if method == 'POST' and path.endswith('/promote/dpl_new'):
            if self.promoted_alias:
                self.alias = 'dpl_new'
            return {}
        raise AssertionError('unexpected call ' + method + ' ' + path)

    def all_live(self):
        return getattr(self, '_known', [])


def fake(live_answers, **kw):
    v = FakeVercel(live_answers, **kw)
    v._known = list(dict.fromkeys(live_answers))
    return v


def ancestor_of(order):
    """Commits in history order; a is an ancestor of b when it comes first."""
    return lambda a, b: order.index(a) <= order.index(b)


ORDER = ['old', 'live', 'head']


class NightlyDeployTests(unittest.TestCase):
    def test_nothing_new_builds_nothing(self):
        v = fake([('dpl_live', 'head')])
        self.assertEqual(nd.deploy(v, 'head', fetch=lambda u: GOOD_PAGE, ancestor=ancestor_of(ORDER))['status'], 'nothing_new')
        self.assertFalse([c for c in v.calls if c[0] == 'POST'])

    def test_live_commit_not_in_golden_stops(self):
        v = fake([('dpl_live', 'elsewhere')])
        with self.assertRaisesRegex(nd.Stop, 'not in golden'):
            nd.deploy(v, 'head', fetch=lambda u: GOOD_PAGE, ancestor=lambda a, b: False)
        self.assertFalse([c for c in v.calls if c[0] == 'POST'])

    def test_happy_path_builds_checks_every_page_then_promotes(self):
        v = fake([('dpl_live', 'live')])
        seen = []
        result = nd.deploy(v, 'head', fetch=lambda u: seen.append(u) or GOOD_PAGE, ancestor=ancestor_of(ORDER))
        self.assertEqual(result['status'], 'deployed')
        self.assertEqual([u.split('.app')[1] or '/' for u in seen], [r if r != '/' else '/' for r in nd.ROUTES])
        build = next(c for c in v.calls if c[:2] == ('POST', '/v13/deployments'))[2]
        self.assertEqual(build['gitSource'], {'type': 'github', 'repoId': nd.REPO_ID, 'ref': nd.BRANCH, 'sha': 'head'})
        self.assertIs(build['autoAssignCustomDomains'], False)
        self.assertEqual(build['target'], 'production')
        promote = [i for i, c in enumerate(v.calls) if c[1].endswith('/promote/dpl_new')]
        self.assertEqual(len(promote), 1)

    def test_pages_saved_by_the_data_jobs_are_checked_before_going_live(self):
        # Those jobs stopped building the site themselves on 24 Dec 2026, so nobody else looks at these pages.
        for route in ('/penalty-news', '/football-atlas', '/football-atlas/fixtures', '/manager-atlas', '/return-atlas',
                      '/tennis-matchup', '/tennis-matchday'):
            with self.subTest(route):
                v = fake([('dpl_live', 'live')])
                with self.assertRaisesRegex(nd.Stop, route):
                    nd.deploy(v, 'head', fetch=lambda u: '<html>broken</html>' if u.endswith('.app' + route) else GOOD_PAGE,
                              ancestor=ancestor_of(ORDER))
                self.assertFalse([c for c in v.calls if c[1].endswith('/promote/dpl_new')])

    def test_a_failed_build_never_promotes(self):
        v = fake([('dpl_live', 'live')], build_states=('BUILDING', 'ERROR'))
        with self.assertRaisesRegex(nd.Stop, 'ERROR'):
            nd.deploy(v, 'head', fetch=lambda u: GOOD_PAGE, ancestor=ancestor_of(ORDER))
        self.assertFalse([c for c in v.calls if c[1].endswith('/promote/dpl_new')])

    def test_a_broken_page_never_promotes(self):
        for bad in ('<html>short</html>', GOOD_PAGE.replace('<head>', '<head><meta name="robots" content="noindex">')):
            v = fake([('dpl_live', 'live')])
            pages = iter([GOOD_PAGE, bad] + [GOOD_PAGE] * 10)
            with self.assertRaises(nd.Stop):
                nd.deploy(v, 'head', fetch=lambda u: next(pages), ancestor=ancestor_of(ORDER))
            self.assertFalse([c for c in v.calls if c[1].endswith('/promote/dpl_new')])

    def test_held_when_another_job_promoted_something_newer_meanwhile(self):
        order = ['live', 'head', 'newer']  # a news job promoted 'newer' during our build
        v = fake([('dpl_live', 'live'), ('dpl_news', 'newer')])
        result = nd.deploy(v, 'head', fetch=lambda u: GOOD_PAGE, ancestor=ancestor_of(order))
        self.assertEqual(result['status'], 'held')
        self.assertFalse([c for c in v.calls if c[1].endswith('/promote/dpl_new')])

    def test_promotes_when_the_meanwhile_build_is_older_than_ours(self):
        order = ['live', 'mid', 'head']
        v = fake([('dpl_live', 'live'), ('dpl_mid', 'mid')])
        self.assertEqual(nd.deploy(v, 'head', fetch=lambda u: GOOD_PAGE, ancestor=ancestor_of(order))['status'], 'deployed')

    def test_promotion_not_confirmed_is_reported_as_a_stop(self):
        v = fake([('dpl_live', 'live')], promoted_alias=False)
        ticks = iter(range(0, 10000, 60))
        v.promote_clock = None
        with self.assertRaisesRegex(nd.Stop, 'does not serve'):
            vercel_promote = v.promote
            v.promote = lambda dep: vercel_promote(dep, clock=lambda: next(ticks))
            nd.deploy(v, 'head', fetch=lambda u: GOOD_PAGE, ancestor=ancestor_of(ORDER))

    def test_one_window_a_night_in_winter_and_summer(self):
        from datetime import datetime, timezone
        utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
        self.assertTrue(nd.in_window(utc(2026, 12, 21, 21, 3)))    # GMT: 21:03 UK
        self.assertFalse(nd.in_window(utc(2026, 12, 21, 20, 3)))   # GMT: 20:03 UK
        self.assertTrue(nd.in_window(utc(2027, 7, 1, 20, 3)))      # BST: 21:03 UK
        self.assertFalse(nd.in_window(utc(2027, 7, 1, 21, 3)))     # BST: 22:03 UK

    def test_errors_never_echo_response_bodies(self):
        class Session:
            def request(self, *a, **k):
                return SimpleNamespace(status_code=403, content=b'{"secret":"abc"}', json=lambda: {'secret': 'abc'})
        v = nd.Vercel('tok', session=Session(), sleep=lambda s: None)
        with self.assertRaises(nd.Stop) as stop:
            v.call('GET', '/v4/aliases/ilmargine.bet')
        self.assertNotIn('abc', str(stop.exception))
        self.assertIn('HTTP 403', str(stop.exception))



class HandStartedDeployLockTests(unittest.TestCase):
    """Three chats' work went live in the day on 24 Dec 2026, each a paid build. The rule is 21:00 only."""

    def start(self, *flags, word=None, window=False):
        """Run the script as the workflow does. Returns (what it deployed, printed text, Telegram messages)."""
        deployed, sent, out = [], [], io.StringIO()
        result = dict(status='nothing_new', live='head')
        env = {'VERCEL_TOKEN': 'token', **({} if word is None else {'DEPLOY_WORD': word})}
        with patch.dict(os.environ), patch.object(nd.sys, 'argv', ['deploy', *flags]), \
             patch.object(nd, 'in_window', return_value=window), patch.object(nd, 'git', return_value='head'), \
             patch.object(nd, 'Vercel', return_value=SimpleNamespace(live=lambda: ('dpl_live', 'head'))), \
             patch.object(nd, 'deploy', side_effect=lambda v, head: deployed.append(head) or result), \
             patch.object(nd, 'telegram', side_effect=sent.append), contextlib.redirect_stdout(out):
            for name in ('DEPLOY_WORD', 'GITHUB_STEP_SUMMARY'):
                os.environ.pop(name, None)
            os.environ.update(env)
            nd.main()
        return deployed, out.getvalue(), sent

    def test_a_daytime_start_without_the_words_builds_nothing_and_says_so(self):
        for word in (None, '', 'yes', 'live now', 'merge and live', 'deploy now please'):
            with self.subTest(word):
                deployed, printed, sent = self.start('--any-time', word=word)
                self.assertEqual(deployed, [])
                self.assertEqual(json.loads(printed.splitlines()[-1])['status'], 'refused')
                self.assertEqual(len(sent), 1)
                self.assertIn('nothing was built', sent[0])

    def test_deploy_now_still_works_in_an_emergency(self):
        for word in ('deploy now', ' Deploy Now '):
            with self.subTest(word):
                self.assertEqual(self.start('--any-time', word=word)[0], ['head'])

    def test_the_nightly_run_needs_no_words(self):
        self.assertEqual(self.start(window=True)[0], ['head'])
        self.assertEqual(self.start('--any-time', window=True)[0], ['head'])  # a hand restart inside the 21:00 hour

    def test_a_test_run_needs_no_words_and_deploys_nothing(self):
        deployed, printed, sent = self.start('--dry-run')
        self.assertEqual((deployed, sent), ([], []))
        self.assertEqual(json.loads(printed.splitlines()[-1])['status'], 'dry_run')

    def test_the_workflow_hands_the_typed_words_to_the_script(self):
        text = (Path(__file__).resolve().parents[2] / '.github/workflows/nightly-production-deploy.yml').read_text()
        self.assertIn('      deploy_word:\n', text)
        self.assertIn('DEPLOY_WORD: ${{ inputs.deploy_word }}', text)
        self.assertEqual(text.count('inputs.deploy_word'), 1)  # only through the environment, never inside the shell


if __name__ == '__main__':
    unittest.main()
