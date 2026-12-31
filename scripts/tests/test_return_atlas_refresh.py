import importlib.util
from pathlib import Path
import unittest
import json
import tempfile
import urllib.error
from copy import deepcopy
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('refresh', Path(__file__).parents[1] / 'refresh-return-atlas.py')
refresh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refresh)


class PublicationAccessTests(unittest.TestCase):
    def setUp(self):
        auth = patch.object(refresh, 'publication_auth_args', side_effect=lambda args, env: args)
        auth.start(); self.addCleanup(auth.stop)

    def test_missing_auth_is_specific_and_noninteractive(self):
        result = Mock(returncode=1, stderr='No existing credentials found', stdout='')
        with patch.object(refresh.subprocess, 'run', return_value=result) as process:
            with self.assertRaises(refresh.PublicationAuthRequired):
                refresh.run(['vercel.cmd', 'api', '/v9/projects/test'])
        self.assertEqual(process.call_args.kwargs['env']['CI'], '1')
        self.assertNotIn('login', process.call_args.args[0])

    def test_network_error_is_not_mislabelled_as_missing_auth(self):
        result = Mock(returncode=1, stderr='Network unavailable', stdout='')
        with patch.object(refresh.subprocess, 'run', return_value=result):
            with self.assertRaises(RuntimeError) as failure:
                refresh.run(['vercel.cmd', 'api', '/v9/projects/test'])
        self.assertNotIsInstance(failure.exception, refresh.PublicationAuthRequired)

    def test_auth_preflight_requires_the_exact_project_and_team(self):
        for project in [{'id':refresh.PROJECT, 'accountId':refresh.TEAM},
                        {'id':'wrong', 'accountId':refresh.TEAM},
                        {'id':refresh.PROJECT, 'accountId':'wrong'}]:
            with patch.object(refresh.shutil, 'which', return_value='vercel.cmd'), \
                 patch.object(refresh, 'run', return_value=json.dumps(project)) as run:
                if project['id'] == refresh.PROJECT and project['accountId'] == refresh.TEAM:
                    refresh.check_publication_access(None)
                else:
                    with self.assertRaises(RuntimeError): refresh.check_publication_access(None)
                self.assertEqual(run.call_args.kwargs['timeout'], 30)

    def test_missing_auth_records_failure_before_any_archive_or_git_work(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            config={'stateDirectory':str(state), 'checkout':str(state/'checkout')}
            with patch.object(refresh, 'check_publication_access', side_effect=refresh.PublicationAuthRequired('Sign in')), \
                 patch.object(refresh, 'run') as run:
                with self.assertRaises(refresh.PublicationAuthRequired): refresh.refresh(config)
            run.assert_not_called()
            status=refresh.read_json(state/'status.json')
            self.assertEqual(status['errorType'], 'PublicationAuthRequired')
            self.assertEqual(status['status'], 'failed')
            self.assertFalse((state/'candidate').exists())


class PublicationGateTests(unittest.TestCase):
    def setUp(self):
        self.old = {'players': [{'id': 'a'}, {'id': 'b'}], 'matches': [['m1', '2026-09-13', 0, 1, 1.7, 2.4, 0, 0, 0]]}

    def test_unchanged_history_does_not_deploy(self):
        self.assertFalse(refresh.validate_transition(self.old, deepcopy(self.old), '2026-09-19'))

    def test_new_completed_match_can_publish(self):
        new = deepcopy(self.old)
        new['matches'].append(['m2', '2026-09-19', 1, 0, 2.1, 1.8, 1, 1, 0])
        self.assertTrue(refresh.validate_transition(self.old, new, '2026-09-19'))

    def test_price_edit_and_missing_history_are_blocked(self):
        for operation in ['price', 'missing', 'winner']:
            with self.subTest(operation=operation):
                new = deepcopy(self.old)
                if operation == 'missing': new['matches'] = []
                elif operation == 'price': new['matches'][0][4] = 1.9
                else: new['matches'][0][6] = 1
                with self.assertRaises(ValueError):
                    refresh.validate_transition(self.old, new, '2026-09-19')

    def test_player_order_can_change_without_changing_records(self):
        new = deepcopy(self.old)
        new['players'].reverse()
        new['matches'][0][2:4] = [1, 0]
        self.assertFalse(refresh.validate_transition(self.old, new, '2026-09-19'))

    def test_future_and_invalid_odds_block_publication(self):
        for value in [['m2', '2026-09-20', 0, 1, 1.7, 2.4, 0, 0, 0], ['m2', '2026-09-19', 0, 1, 1, 2.4, 0, 0, 0]]:
            new = deepcopy(self.old)
            new['matches'].append(value)
            with self.assertRaises(ValueError):
                refresh.validate_transition(self.old, new, '2026-09-19')

    def test_html_response_is_not_accepted_as_csv(self):
        with self.assertRaises(ValueError): refresh.source_csv(b'<html>Unavailable</html>', 2026)

    COLUMNS = ('genre;categorie;date;match_id;joueur1;joueur2;joueur1_id;joueur2_id;vainqueur_id;'
               'tournoi;tour;surface;score;cote1_cloture;cote2_cloture')

    def season(self, get, year=2027, before=None):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            (cache / 'valuebetennis-2026.csv').write_text(self.COLUMNS + '\natp;ATP;2026-01-01;1;A;B;1;2;1;T;4;dur;6-4 6-4;1.5;2.5\n', encoding='utf-8')
            target = cache / f'valuebetennis-{year}.csv'
            if before is not None: target.write_text(before, encoding='utf-8')
            ready = refresh.season_file(cache, year, get=get)
            return ready, target.read_text(encoding='utf-8')

    @staticmethod
    def answer(code):
        def get(url):
            raise urllib.error.HTTPError(url, code, 'no', {}, None)
        return get

    def test_a_season_not_published_yet_leaves_an_empty_file_and_is_asked_for_again(self):
        ready, text = self.season(self.answer(404))
        self.assertEqual((ready, text.strip()), (False, self.COLUMNS))
        ready, text = self.season(self.answer(404), before=self.COLUMNS + '\n')         # still not there on the second day
        self.assertEqual((ready, text.strip()), (False, self.COLUMNS))
        self.assertFalse(self.season(lambda url: (self.COLUMNS + '\n').encode())[0])    # there, but with no match in it yet

    def test_the_new_season_is_used_as_soon_as_it_has_matches(self):
        rows = self.COLUMNS + '\natp;ATP;2027-01-04;9;A;B;1;2;1;T;4;dur;6-4 6-4;1.5;2.5\n'
        ready, text = self.season(lambda url: rows.encode(), before=self.COLUMNS + '\n')
        self.assertEqual((ready, text), (True, rows))

    def test_a_season_that_had_matches_never_falls_back_to_empty(self):
        rows = self.COLUMNS + '\natp;ATP;2027-01-04;9;A;B;1;2;1;T;4;dur;6-4 6-4;1.5;2.5\n'
        with self.assertRaises(urllib.error.HTTPError): self.season(self.answer(404), before=rows)
        with self.assertRaises(ValueError): self.season(lambda url: (self.COLUMNS + '\n').encode(), before=rows)

    def test_other_errors_and_web_pages_still_stop_the_job(self):
        with self.assertRaises(urllib.error.HTTPError): self.season(self.answer(503))
        with self.assertRaises(ValueError): self.season(lambda url: b'<html>Unavailable</html>')

    def test_retention_keeps_candidate_previous_and_live(self):
        versions = [f'202609{day:02d}-aaaaaaaaaaaa' for day in range(13, 20)]
        obsolete = refresh.obsolete_versions(versions, versions[-1], versions[-2], versions[0])
        self.assertEqual(obsolete, versions[1:-2])
        self.assertNotIn('other-folder', refresh.obsolete_versions(['other-folder'], *versions[:3]))


class DescriptionGateTests(unittest.TestCase):
    def setUp(self):
        self.old = {'matches': [['vbt-1005169', 'Almaty Open - Almaty', '6-7 6-1 6-3']]}

    def test_observed_added_tiebreak_points_are_audited(self):
        new = deepcopy(self.old)
        new['matches'][0][2] = '6-7(6) 6-1 6-3'
        self.assertEqual(refresh.validate_descriptions(self.old, new), [
            {'matchId': 'vbt-1005169', 'previousScore': '6-7 6-1 6-3',
             'score': '6-7(6) 6-1 6-3'}])

    def test_description_only_enrichment_is_not_lost_as_unchanged(self):
        self.assertTrue(refresh.score_detail_enrichment('7-6 7-6', '7-6(4) 7-6(5)'))
        self.assertTrue(refresh.score_detail_enrichment('7-6(4) 7-6', '7-6(4) 7-6(5)'))

    def test_unchanged_and_new_rows_do_not_edit_history(self):
        new = deepcopy(self.old)
        new['matches'].append(['new', 'Other event', '6-1 6-2'])
        self.assertEqual(refresh.validate_descriptions(self.old, new), [])

    def test_set_score_retirement_and_invalid_annotation_changes_block(self):
        for score in ['7-6 6-1 6-3', '6-7 6-2 6-3', '6-7 6-1',
                      '6-7 6-1 6-3 RET', '6-7(6) 6-1(2) 6-3', '6-7(foo) 6-1 6-3']:
            with self.subTest(score=score):
                new = deepcopy(self.old)
                new['matches'][0][2] = score
                with self.assertRaisesRegex(ValueError, 'vbt-1005169'):
                    refresh.validate_descriptions(self.old, new)

    def test_known_tiebreak_points_cannot_change_or_disappear(self):
        for new in ['6-7(5) 6-1 6-3', '6-7 6-1 6-3']:
            self.assertFalse(refresh.score_detail_enrichment('6-7(6) 6-1 6-3', new))

    def test_event_edits_and_missing_history_block_with_match_id(self):
        for operation in ['event', 'missing']:
            new = deepcopy(self.old)
            if operation == 'event': new['matches'][0][1] = 'Another event'
            else: new['matches'] = []
            with self.assertRaisesRegex(ValueError, 'vbt-1005169'):
                refresh.validate_descriptions(self.old, new)

    def test_duplicate_or_malformed_descriptions_block(self):
        for rows in [self.old['matches'] * 2, [['vbt-1005169', 'event']]]:
            with self.assertRaises(ValueError):
                refresh.validate_descriptions(self.old, {'matches': rows})


class PublicPropagationTests(unittest.TestCase):
    expected = {'return-atlas': '20261025-0f30bd9964e7',
                'tennis-matchup': '20261026-eb98a6b72549'}

    def test_current_versions_pass_without_sleep(self):
        sleep = Mock()
        result = refresh.wait_for_live_versions(self.expected,
                    read_version=self.expected.__getitem__, sleep=sleep)
        self.assertEqual(result['attempts'], 1)
        self.assertEqual(result['observed'], self.expected)
        sleep.assert_not_called()

    def test_stale_page_is_retried_and_both_routes_are_checked_again(self):
        reader = Mock(side_effect=['older-atlas', self.expected['tennis-matchup'],
                                  *self.expected.values()])
        sleep = Mock()
        result = refresh.wait_for_live_versions(self.expected, read_version=reader, sleep=sleep)
        self.assertEqual(result['attempts'], 2)
        self.assertEqual([c.args[0] for c in reader.call_args_list], list(self.expected) * 2)
        sleep.assert_called_once_with(10)

    def test_routes_must_match_on_the_same_attempt(self):
        reader = Mock(side_effect=[self.expected['return-atlas'], 'old-matchup',
                                  'old-atlas', self.expected['tennis-matchup']])
        with self.assertRaisesRegex(RuntimeError, 'after 2 attempts'):
            refresh.wait_for_live_versions(self.expected, attempts=2,
                                          read_version=reader, sleep=Mock())

    def test_transient_timeout_recovers(self):
        reader = Mock(side_effect=[TimeoutError('private URL'), self.expected['tennis-matchup'],
                                  *self.expected.values()])
        result = refresh.wait_for_live_versions(self.expected, read_version=reader, sleep=Mock())
        self.assertEqual(result['attempts'], 2)

    def test_permanent_mismatch_still_fails_with_bounded_retries(self):
        reader, sleep = Mock(return_value='old'), Mock()
        with self.assertRaisesRegex(RuntimeError, 'expected.*observed'):
            refresh.wait_for_live_versions(self.expected, attempts=3,
                                          read_version=reader, sleep=sleep)
        self.assertEqual(reader.call_count, 6)
        self.assertEqual(sleep.call_count, 2)

    def test_missing_page_versions_do_not_become_success(self):
        reader = Mock(side_effect=RuntimeError('private URL'))
        with self.assertRaises(RuntimeError) as error:
            refresh.wait_for_live_versions(self.expected, attempts=1,
                                          read_version=reader, sleep=Mock())
        self.assertNotIn('private URL', str(error.exception))
        self.assertIn('unavailable:RuntimeError', str(error.exception))

    def test_default_probe_timeout_is_bounded(self):
        with patch.object(refresh, 'live_version', side_effect=self.expected.values()) as reader:
            refresh.wait_for_live_versions(self.expected, sleep=Mock())
        self.assertTrue(all(c.kwargs == {'timeout': 10} for c in reader.call_args_list))


if __name__ == '__main__': unittest.main()

