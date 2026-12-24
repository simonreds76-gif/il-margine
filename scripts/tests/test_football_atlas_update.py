import copy
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

spec = importlib.util.spec_from_file_location('update', Path(__file__).parents[1] / 'football_atlas_update.py')
u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)
NOW = datetime(2026, 9, 24, 12, tzinfo=timezone.utc)


class AtlasUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = u.database(Path(self.temp.name))
        self.fixture = dict(id='100', league='premier-league', season='2026-2027', home='A', away='B',
                            kickoff=NOW.isoformat(), status=-1, score=[1, 1])
        self.old = dict(teams=['A','B'], leagues=['premier-league'], seasons=['2026-2027'], crests={}, fixtures=[])
        self.config = {'startedAt': (NOW-timedelta(days=1)).isoformat()}

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def quote(self, minutes, kickoff=NOW):
        with self.db:
            self.db.execute('INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?)',
               ('pin1','premier-league','A','B',kickoff.isoformat(),(NOW-timedelta(minutes=minutes)).isoformat(),'v1','[2.5,3.2,3.1]'))

    def test_rejects_at_start_inplay_old_and_rescheduled_prices(self):
        self.quote(0); self.quote(-1); self.quote(31); self.quote(10,NOW+timedelta(days=1))
        self.assertIsNone(u.select_quote(self.db,self.fixture))
        self.quote(30)
        self.assertEqual(u.select_quote(self.db,self.fixture),[2.5,3.2,3.1])

    def test_latest_eligible_price_wins(self):
        self.quote(29);self.quote(2)
        self.db.execute("UPDATE quotes SET odds='[2.6,3.2,3.0]' WHERE captured=?",((NOW-timedelta(minutes=2)).isoformat(),))
        self.assertEqual(u.select_quote(self.db,self.fixture),[2.6,3.2,3.0])

    def test_requires_stable_completed_result_and_keeps_original(self):
        self.quote(5)
        u.observe_results(self.db,[self.fixture],NOW+timedelta(hours=4))
        with self.assertRaisesRegex(ValueError,'stable'):
            u.candidate(self.old,[self.fixture],self.db,self.config,NOW+timedelta(hours=4))
        u.observe_results(self.db,[self.fixture],NOW+timedelta(hours=6))
        out,n=u.candidate(self.old,[self.fixture],self.db,self.config,NOW+timedelta(hours=6))
        self.assertEqual(n,1);self.assertEqual(out['fixtures'][0][6:8],[1,1]);self.assertEqual(out['fixtures'][0][-1],2)
        self.assertEqual(self.old['fixtures'],[])
        again,n=u.candidate(out,[self.fixture],self.db,self.config,NOW+timedelta(hours=7))
        self.assertEqual(n,0);self.assertEqual(out,again)

    def test_missing_price_blocks_publication_and_no_backfill_before_start(self):
        u.observe_results(self.db,[self.fixture],NOW+timedelta(hours=4))
        u.observe_results(self.db,[self.fixture],NOW+timedelta(hours=6))
        with self.assertRaisesRegex(ValueError,'near-close'):
            u.candidate(self.old,[self.fixture],self.db,self.config,NOW+timedelta(hours=6))
        out,n=u.candidate(self.old,[self.fixture],self.db,{'startedAt':(NOW+timedelta(days=1)).isoformat()},NOW+timedelta(days=2))
        self.assertEqual(n,0)

    def test_correction_never_silently_rewrites_existing_result(self):
        self.quote(5);u.observe_results(self.db,[self.fixture],NOW+timedelta(hours=4))
        u.observe_results(self.db,[self.fixture],NOW+timedelta(hours=6))
        out,_=u.candidate(self.old,[self.fixture],self.db,self.config,NOW+timedelta(hours=6))
        corrected={**self.fixture,'score':[2,1]}
        u.observe_results(self.db,[corrected],NOW+timedelta(hours=7))
        u.observe_results(self.db,[corrected],NOW+timedelta(hours=9))
        with self.assertRaisesRegex(ValueError,'correction'):
            u.candidate(out,[corrected],self.db,self.config,NOW+timedelta(hours=9))

    def test_market_selection_fulltime_only_and_home_draw_away_order(self):
        match={'id':1,'type':'matchup','status':'pending','startTime':NOW.isoformat(),
               'participants':[{'alignment':'home','name':'A'},{'alignment':'away','name':'B'}]}
        market={'matchupId':1,'period':0,'type':'moneyline','status':'open','version':123,
                'prices':[{'designation':'away','price':220},{'designation':'home','price':-150},{'designation':'draw','price':350}]}
        args=([match],[market],'premier-league',{'a':'A','b':'B'},NOW-timedelta(minutes=5))
        quotes=u.extract_quotes(*args)
        self.assertEqual(len(quotes),1)
        self.assertEqual(u.json.loads(quotes[0][-1]),[1+100/150,4.5,3.2])
        for patch in [{'period':1},{'status':'suspended'},{'type':'total'},{'isAlternate':True},
                      {'prices':market['prices'][:2]}]:
            self.assertEqual(u.extract_quotes([match],[{**market,**patch}],*args[2:]),[])
        self.assertEqual(u.extract_quotes([{**match,'isLive':True}],[market],*args[2:]),[])
        self.assertEqual(u.extract_quotes([match],[market],*args[2:4],NOW),[])


class ScopedPublicationTests(unittest.TestCase):
    def test_post_promotion_propagation_retries_only_stale_responses(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return b'current' if url == 'archive' or calls.count(url) == 3 else b'old'
        with patch.object(u.time, 'sleep') as sleep:
            u.verify_live(fetch, {'archive': lambda body: body == b'current', 'page': lambda body: body == b'current'})
        self.assertEqual(calls.count('archive'), 1)
        self.assertEqual(calls.count('page'), 3)
        self.assertEqual(sleep.call_count, 2)

    def test_persistent_stale_response_still_fails(self):
        with patch.object(u.time, 'monotonic', side_effect=[0, 181]), patch.object(u.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'propagation wait: page'):
                u.verify_live(lambda url: b'old', {'page': lambda body: body == b'current'})
        sleep.assert_not_called()

    def publication(self, *, corrupt=False, wrong_target=False, advanced=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / 'state'
            state.mkdir()
            payloads = {
                '/football-atlas/index-test.json': {'fixtures': [[1, 2]]},
                '/manager-atlas/index-test.json': {'fixtures': [[3, 4]]},
                '/football-atlas/fixtures/evidence-test.json': {'fixtures': [5]},
            }
            for route, data in payloads.items():
                destination = root / 'public' / route.lstrip('/')
                destination.parent.mkdir(parents=True, exist_ok=True)
                u.write(destination, data)
            (root / 'src/data').mkdir(parents=True)
            u.write(root / 'src/data/manager-atlas-release.json', {'version': 'manager-test', 'indexUrl': '/manager-atlas/index-test.json'})
            u.write(root / 'src/data/atlas-fixtures.json', {'version': 'board-test', 'evidenceUrl': '/football-atlas/fixtures/evidence-test.json'})
            sha = 'a' * 40
            golden = 'golden-with-speed-insights'
            git_ref = 'refs/heads/' + golden
            deployment = {'id': 'dpl_test', 'readyState': 'READY', 'projectId': 'project', 'ownerId': 'team',
                          'target': 'preview' if wrong_target else 'production',
                          'meta': {'githubCommitSha': sha, 'githubCommitRef': golden}, 'url': 'test.vercel.app'}
            u.write(state / 'deployment-state.json', {'ref': golden, 'sha': sha, 'id': 'dpl_test'})
            calls = []
            promoted = None
            staged = []
            def stage(checkout, state, live, run, *, validate):
                candidate = 'b' * 40 if advanced == 'once' and staged else sha
                staged.append(candidate)
                return root, golden, live['meta']['githubCommitSha'], candidate
            def run(args, *positional, **kwargs):
                nonlocal promoted
                calls.append(args)
                if args[:2] == ['git', 'rev-parse']:
                    return sha + '\n'
                if args[:2] == ['git', 'ls-remote']:
                    remote = 'b' * 40 if advanced and sum(c[:2] == ['git', 'ls-remote'] for c in calls) > 1 else sha
                    return remote + '\t' + git_ref + '\n'
                if args[1] == 'api':
                    route = args[2].split('?')[0]
                    if route == '/v4/aliases/ilmargine.bet':
                        return u.json.dumps({'deploymentId': promoted or 'dpl_old'})
                    if route == '/v13/deployments/dpl_old':
                        return u.json.dumps({**deployment, 'id': 'dpl_old', 'target': 'production'})
                    if route == '/v13/deployments/dpl_test':
                        return u.json.dumps(deployment)
                    if route == '/v13/deployments' and advanced == 'once':
                        request = u.read(args[args.index('--input') + 1])
                        self.assertEqual(request['gitSource']['sha'], 'b' * 40)
                        return u.json.dumps({**deployment, 'id': 'dpl_retry',
                                             'meta': {**deployment['meta'], 'githubCommitSha': 'b' * 40}})
                    if route.startswith('/v10/projects/project/promote/'):
                        self.assertIn('POST', args)
                        promoted = route.rsplit('/', 1)[1]
                        return ''  # Vercel may return an empty successful response.
                if args[1] == 'curl':
                    self.assertNotIn('--deployment', args)
                    self.assertTrue(args[2].startswith('https://test.vercel.app/'))
                    route = args[2].removeprefix('https://test.vercel.app')
                    if route in payloads:
                        return u.json.dumps({} if corrupt else payloads[route])
                    return {'/football-atlas': 'football-test', '/manager-atlas': 'manager-test',
                            '/football-atlas/fixtures': 'data-version="board-test"'}[route]
                self.fail(f'Unexpected command: {args}')
            def fetch(url):
                route = url.removeprefix('https://ilmargine.bet')
                return (u.json.dumps(payloads[route]) if route in payloads else 'data-version="board-test"').encode()
            helper = SimpleNamespace(run=run, fetch=fetch, PROJECT='project', TEAM='team', BRANCH='branch',
                                     validate_deployment_identity=Mock(), check_static_budget=Mock())
            status = {}
            with patch.dict(u.os.environ, {'PUBLISHER_DEPLOYS_NOW': '1'}), \
                 patch.object(u.shutil, 'which', return_value='vercel'), \
                 patch.object(u, 'stage_football', side_effect=stage), \
                 patch.object(u, 'request_publisher_ops_alert') as alert:
                config = {'checkout': root, 'stateDirectory': state}
                path = Path('public/football-atlas/index-test.json')
                if corrupt or wrong_target or advanced == 'always':
                    with self.assertRaises((ValueError, RuntimeError)):
                        u.publish(config, helper, 'football-test', path, status)
                    self.assertIsNone(promoted)
                    self.assertEqual(len(staged), 3 if advanced == 'always' else 1)
                    self.assertEqual(alert.call_count, 1 if advanced == 'always' else 0)
                else:
                    u.publish(config, helper, 'football-test', path, status)
                    self.assertEqual(promoted, 'dpl_retry' if advanced == 'once' else 'dpl_test')
                    self.assertEqual(staged, [sha, 'b' * 40] if advanced == 'once' else [sha])
                    self.assertEqual(status['status'], 'published')
                    self.assertEqual(len([args for args in calls if args[1] == 'curl']),
                                     12 if advanced == 'once' else 6)
                    alert.assert_not_called()

    def test_by_default_the_checked_data_is_saved_and_nothing_is_built(self):
        """The 21:00 job publishes it: one deploy a day instead of one per data job (24 Dec 2026)."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sha, calls = 'a' * 40, []
            live = {'id': 'dpl_old', 'projectId': 'project', 'ownerId': 'team', 'target': 'production',
                    'meta': {'githubCommitSha': 'c' * 40}}

            def run(args, *_, **__):
                calls.append(args)
                route = args[2].split('?')[0] if args[1] == 'api' else None
                if route == '/v4/aliases/ilmargine.bet':
                    return u.json.dumps({'deploymentId': 'dpl_old'})
                if route == '/v13/deployments/dpl_old':
                    return u.json.dumps(live)
                self.fail(f'Unexpected command: {args}')

            helper = SimpleNamespace(run=run, fetch=Mock(), PROJECT='project', TEAM='team', BRANCH='branch',
                                     validate_deployment_identity=Mock(), check_static_budget=Mock())
            status = {}
            with patch.dict(u.os.environ), patch.object(u.shutil, 'which', return_value='vercel'), \
                 patch.object(u, 'stage_football', return_value=(root, u.GOLDEN, 'b' * 40, sha)):
                u.os.environ.pop('PUBLISHER_DEPLOYS_NOW', None)
                u.publish({'checkout': root, 'stateDirectory': root}, helper, 'football-test',
                          Path('public/football-atlas/index-test.json'), status)
            self.assertEqual((status['status'], status['releaseSha']), ('saved', sha))
            self.assertTrue(status['savedAt'])
            self.assertNotIn('publishedAt', status)
            self.assertEqual(u.read(root / 'publish-status.json')['status'], 'saved')
            self.assertFalse([c for c in calls if 'POST' in c])

    def test_scoped_token_route_verifies_all_archives_before_promotion(self):
        self.publication()

    def test_bad_archive_never_promotes(self):
        self.publication(corrupt=True)

    def test_preview_target_never_promotes(self):
        self.publication(wrong_target=True)

    def test_newer_branch_never_gets_replaced(self):
        self.publication(advanced='always')

    def test_advance_before_promotion_restages_and_only_promotes_the_fresh_candidate(self):
        self.publication(advanced='once')


if __name__ == '__main__':
    unittest.main()
