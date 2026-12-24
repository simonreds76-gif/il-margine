import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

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


if __name__ == '__main__':
    unittest.main()
