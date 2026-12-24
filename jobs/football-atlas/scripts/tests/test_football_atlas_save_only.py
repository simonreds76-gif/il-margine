"""The weekly job saves its checked archives to golden; the 21:00 job publishes them (24 Dec 2026).

Every build is paid for, and golden moves every few minutes, so daytime builds were often thrown away."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_atlas_update as u
import football_atlas_weekly as w


class SaveOnly(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('PUBLISHER_DEPLOYS_NOW', None)

    def test_checked_archives_are_saved_and_nothing_is_built(self):
        live = {'id': 'dpl_old', 'projectId': 'project', 'ownerId': 'team', 'target': 'production',
                'meta': {'githubCommitSha': 'c' * 40}}
        asked = []

        def api(route, body=None):
            asked.append((route, body))
            return {'deploymentId': 'dpl_old'} if '/aliases/' in route else live

        helper = SimpleNamespace(run=Mock(side_effect=AssertionError('no build or git command after saving')), fetch=Mock(),
                                 PROJECT='project', TEAM='team', project_scoped_api=api,
                                 validate_deployment_identity=Mock(), check_static_budget=Mock())
        status = {}
        with patch.object(u.shutil, 'which', return_value='vercel'), \
             patch.object(u, 'stage_football', return_value=(self.root, u.GOLDEN, 'b' * 40, 'a' * 40)) as stage:
            u.publish({'checkout': self.root, 'stateDirectory': self.root}, helper, 'football-test',
                      Path('public/football-atlas/index-test.json'), status)
        stage.assert_called_once()
        self.assertEqual([r for r, _ in asked], ['/v4/aliases/ilmargine.bet', '/v13/deployments/dpl_old'])
        self.assertTrue(all(body is None for _, body in asked))
        self.assertEqual((status['status'], status['releaseSha']), ('saved', 'a' * 40))
        self.assertTrue(status['savedAt'])
        self.assertNotIn('publishedAt', status)
        self.assertEqual(json.loads((self.root / 'publish-status.json').read_text())['status'], 'saved')

    def test_a_recovered_fixture_board_reports_saved_not_published(self):
        import atlas_fixture_board
        helper = SimpleNamespace(run=Mock(return_value=''))
        for outcome in ('saved', 'published'):
            with self.subTest(outcome):
                report = {}
                with patch.object(w.legacy, 'load_module', return_value=helper), patch.object(w, 'synchronize_release'), \
                     patch.object(atlas_fixture_board, 'refresh', return_value={'report': {}, 'changed': False}), \
                     patch.object(w, 'publish', side_effect=lambda s, m, r: r.update(status=outcome)):
                    w.recover_fixture_board(self.root, {}, report)
                self.assertEqual(report['fixtureRecovery'], outcome)


if __name__ == '__main__':
    unittest.main()
