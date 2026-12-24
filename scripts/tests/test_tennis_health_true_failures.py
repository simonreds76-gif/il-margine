"""23 Dec: the PC alert listed 11 failures, 10 of them retired, off season or already done by a later run.
A real failure must stand out; nothing real may be hidden."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import tennis_props_calendar as calendar
import tennis_runtime_health as runtime
import tennis_step_scope as scope

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
FAILED_AT = datetime(2026, 12, 8, 10, 21, tzinfo=timezone.utc)
BOARD = ('tennis props projection board', 'tennis_props_empty_scope.py')
SETTLE = ('saved model evidence settlement', 'tennis-settle-model-evidence.py')
FALLBACK = ('tennis evidence snapshot after failure', 'tennis-evidence-snapshot.py')
REGULAR = ('tennis evidence snapshot', 'tennis-evidence-snapshot.py')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def step(self, step, at, code=1):
        token = runtime.begin(self.root, *step, 600, now=at, owner_pid=0)
        runtime.finish(self.root, token, code, now=at)

    def season(self, state, at=NOW - timedelta(hours=1), as_of=None):
        runtime.atomic(self.root / scope.SEASON_STATUS, {'state': state, 'generated_at': at.isoformat(),
                                                         'as_of': as_of or at.date().isoformat()})

    def issues(self, now=NOW, **kw):
        return [i['label'] for i in runtime.summary(self.root, now=now, **kw)['issues']]


class OffSeason(Base):
    def test_old_props_failure_is_paused_and_kept_on_file(self):
        self.step(BOARD, FAILED_AT)
        self.season('OFF_SEASON')
        result = runtime.summary(self.root, now=NOW)
        self.assertEqual(result['issues'], [])
        self.assertEqual([(a['label'], a['lifecycle']) for a in result['archived_steps']], [(BOARD[0], 'PAUSED_OFF_SEASON')])

    def test_day_with_no_fixtures_also_pauses(self):
        self.step(BOARD, FAILED_AT)
        self.season('NO_FIXTURES')
        self.assertEqual(self.issues(), [])

    def test_failure_returns_when_the_season_starts_until_the_step_works(self):
        self.step(BOARD, FAILED_AT)
        self.season('IN_SEASON')
        self.assertEqual(self.issues(), [BOARD[0]])
        self.step(BOARD, NOW - timedelta(minutes=5), 0)
        self.assertEqual(self.issues(), [])

    def test_failure_after_the_season_check_is_never_paused(self):
        self.season('OFF_SEASON', NOW - timedelta(hours=2))
        self.step(BOARD, NOW - timedelta(hours=1))
        self.assertEqual(self.issues(), [BOARD[0]])

    def test_missing_old_wrong_day_or_broken_check_does_not_pause(self):
        self.step(BOARD, FAILED_AT)
        self.assertEqual(self.issues(), [BOARD[0]])
        self.season('OFF_SEASON', NOW - timedelta(hours=37))
        self.assertEqual(self.issues(), [BOARD[0]])
        self.season('OFF_SEASON', as_of='2026-12-08')
        self.assertEqual(self.issues(), [BOARD[0]])
        self.season('OFF_SEASON', NOW + timedelta(hours=1))
        self.assertEqual(self.issues(), [BOARD[0]])
        (self.root / scope.SEASON_STATUS).write_text('{broken')
        self.assertEqual(self.issues(), [BOARD[0]])

    def test_prices_atlas_and_settlement_are_never_paused(self):
        self.season('OFF_SEASON')
        for step in (('Pinnacle/fair-odds', 'run-daily-odds.py'), ('Return Atlas automatic publication', 'refresh-return-atlas.py'),
                     SETTLE, ('daily tennis Telegram digest', 'tennis-daily-signal-digest.py')):
            self.step(step, FAILED_AT)
        self.assertEqual(len(self.issues()), 4)


class SameJobDoneLater(Base):
    def test_nightly_settlement_clears_a_morning_timeout(self):
        self.step(SETTLE, NOW - timedelta(days=3), 124)
        self.assertEqual(self.issues(), [SETTLE[0]])
        report = self.root / scope.SETTLEMENT_STATUS
        runtime.atomic(report, {'generated_at': (NOW - timedelta(days=4)).isoformat()})
        self.assertEqual(self.issues(), [SETTLE[0]])                     # before the failure: no proof
        runtime.atomic(report, {'generated_at': (NOW - timedelta(hours=11)).isoformat()})
        self.assertEqual(self.issues(), [])

    def test_regular_snapshot_clears_the_fallback_snapshot(self):
        self.step(FALLBACK, NOW - timedelta(days=1), 124)
        self.step(REGULAR, NOW - timedelta(days=2), 0)
        self.assertEqual(self.issues(), [FALLBACK[0]])
        self.step(REGULAR, NOW - timedelta(hours=11), 1)
        self.assertEqual(len(self.issues()), 2)
        self.step(REGULAR, NOW - timedelta(hours=10), 0)
        self.assertEqual(self.issues(), [])


class Retired(Base):
    def test_published_elo_is_archived_with_its_own_date(self):
        self.step(('Published Elo research inputs', 'tennis_elo_source.py'), NOW)
        result = runtime.summary(self.root, now=NOW)
        self.assertEqual(result['issues'], [])
        self.assertEqual(result['archived_steps'][0]['retired_on'], '2026-12-23')
        self.assertFalse(scope.retired_research({'script': 'tennis_elo_native_source.py', 'label': 'Adult-history Elo research source'}))

    def test_no_scheduled_job_fetches_the_page_any_more(self):
        for name in ('oncourt-daily.ps1', 'oncourt-am-refresh.ps1'):
            text = (SCRIPTS / name).read_text(encoding='utf-8-sig')
            self.assertNotIn('tennis_elo_source.py', text)
            self.assertIn('tennis_elo_native_source.py', text)


class Message(Base):
    def test_the_alert_says_when_there_are_more_than_eight(self):
        rows = [{'label': f'step {i}', 'issue': 'FAILED', 'script': 'x.py'} for i in range(11)]
        text = runtime.failure_message(rows)
        self.assertIn('and 3 more: step 8, step 9, step 10', text)
        self.assertNotIn('more:', runtime.failure_message(rows[:8]))


class SeasonReceipt(Base):
    def test_gate_saves_its_answer(self):
        with patch.object(calendar, 'props_season', return_value={'state': 'OFF_SEASON', 'as_of': '2026-12-23', 'message': 'm'}), patch('builtins.print'):
            calendar.main(['--root', str(self.root), '--as-of', '2026-12-23'])
        saved = json.loads((self.root / scope.SEASON_STATUS).read_text())
        self.assertEqual((saved['state'], saved['as_of']), ('OFF_SEASON', '2026-12-23'))
        self.assertIsNotNone(datetime.fromisoformat(saved['generated_at']).tzinfo)

    def test_no_fixtures_answer_needs_no_export(self):
        with patch('builtins.print') as out:
            calendar.main(['--root', str(self.root), '--as-of', '2026-12-23', '--no-fixtures'])
        self.assertEqual(json.loads(out.call_args[0][0])['state'], 'NO_FIXTURES')
        self.assertEqual(json.loads((self.root / scope.SEASON_STATUS).read_text())['state'], 'NO_FIXTURES')

    def test_an_unwritable_folder_does_not_change_the_gate(self):
        (self.root / 'data').write_text('a file, not a folder')
        with patch.object(calendar, 'props_season', return_value={'state': 'IN_SEASON', 'as_of': '2026-12-23'}), patch('builtins.print') as out:
            self.assertEqual(calendar.main(['--root', str(self.root), '--as-of', '2026-12-23']), 0)
        self.assertEqual(json.loads(out.call_args_list[-1][0][0])['state'], 'IN_SEASON')

    def test_both_scripts_record_an_empty_day(self):
        for name in ('oncourt-daily.ps1', 'oncourt-am-refresh.ps1'):
            text = (SCRIPTS / name).read_text(encoding='utf-8-sig')
            empty = text[text.index('Verified no fixtures. Skipping prices'):][:400]
            self.assertIn('Save-TennisPropsNoFixtures', empty)


class HealthCheckScript(unittest.TestCase):
    TEXT = (SCRIPTS / 'tennis-health-check.ps1').read_text(encoding='utf-8-sig')

    def test_only_the_three_props_files_can_be_paused(self):
        self.assertEqual(self.TEXT.count('Props = $true'), 3)
        self.assertIn('$_.status -notin @("ok", "paused")', self.TEXT)

    def test_same_season_file_and_age_as_the_python_check(self):
        self.assertIn(scope.SEASON_STATUS.as_posix().replace('/', '\\'), self.TEXT)
        self.assertIn(f'$PropsSeasonMaxHours = {scope.SEASON_MAX_HOURS}', self.TEXT)


class Timeouts(unittest.TestCase):
    def test_settlement_and_snapshot_have_room_on_a_busy_pc(self):
        am = (SCRIPTS / 'oncourt-am-refresh.ps1').read_text(encoding='utf-8-sig')
        self.assertIn('-Label "saved model evidence settlement" -TimeoutSeconds 600', am)
        self.assertIn('-Label "tennis evidence snapshot" -TimeoutSeconds 240', am)
        self.assertIn('-Label "tennis evidence snapshot after failure" -TimeoutSeconds 240', am)
        self.assertIn('-Label "tennis evidence snapshot" -TimeoutSeconds 240', (SCRIPTS / 'oncourt-daily.ps1').read_text(encoding='utf-8-sig'))


class PublicationDoneByHand(Base):
    """23 Dec: the 10:05 publication failed, a run by hand published at 16:37, and the 23:15 alert still said FAILED."""
    STEP = ('Return Atlas automatic publication', 'refresh-return-atlas.py')
    FAILED = datetime(2026, 12, 23, 10, 29, tzinfo=timezone.utc)
    CHECK = datetime(2026, 12, 23, 23, 15, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        self.status = self.root / 'publisher.json'
        patcher = patch.object(scope, 'PUBLISHER_STATUS', self.status, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.step(self.STEP, self.FAILED)

    def publisher(self, **changes):
        row = {'status': 'published', 'dryRun': False, 'startedAt': '2026-12-23T15:58:00+00:00',
               'checkedAt': '2026-12-23T16:32:00+00:00', 'publishedAt': '2026-12-23T16:37:00+00:00'}
        runtime.atomic(self.status, {k: v for k, v in {**row, **changes}.items() if v is not None})

    def test_a_later_publication_clears_the_alert_and_is_named(self):
        self.publisher()
        result = runtime.summary(self.root, now=self.CHECK)
        self.assertEqual((result['issues'], result['publication_issues']), ([], []))
        self.assertEqual([(a['label'], a['lifecycle'], a['recovered_at']) for a in result['archived_steps']],
                         [(self.STEP[0], 'DONE_BY_LATER_RUN', '2026-12-23T16:37:00+00:00')])

    def test_a_later_run_that_saved_its_archives_clears_it(self):
        """Since 24 Dec the publisher saves its checked archives and the 21:00 deploy publishes them."""
        self.publisher(status='saved', savedAt='2026-12-23T16:37:00+00:00', publishedAt='2026-12-21T10:40:00+00:00')
        self.assertEqual(self.issues(self.CHECK), [])

    def test_a_saved_run_without_its_time_stays_an_alert(self):
        self.publisher(status='saved')
        self.assertEqual(len(self.issues(self.CHECK)), 1)

    def test_a_later_run_with_nothing_new_also_clears_it(self):
        self.publisher(status='unchanged', publishedAt='2026-12-21T10:40:00+00:00')
        self.assertEqual(self.issues(self.CHECK), [])

    def test_anything_short_of_a_later_success_stays_an_alert(self):
        for changes in ({'status': 'failed'}, {'status': 'building'}, {'status': 'verifying'}, {'status': 'validated-dry-run'}, {'dryRun': True},
                        {'dryRun': None}, {'error': 'boom'}, {'publishedAt': None}, {'startedAt': None}, {'publishedAt': '2026-12-23T16:37:00'},
                        {'startedAt': '2026-12-23T10:05:00+00:00', 'publishedAt': '2026-12-23T10:20:00+00:00'},
                        {'startedAt': '2026-12-23T10:05:00+00:00'}, {'publishedAt': '2026-12-24T09:00:00+00:00'}):
            with self.subTest(changes):
                self.publisher(**changes)
                self.assertEqual(self.issues(self.CHECK), [self.STEP[0]])

    def test_no_file_or_a_broken_file_stays_an_alert(self):
        self.assertEqual(self.issues(self.CHECK), [self.STEP[0]])
        self.status.write_text('{', encoding='utf-8')
        self.assertEqual(self.issues(self.CHECK), [self.STEP[0]])

    def test_a_new_failure_after_that_publication_alerts_again(self):
        self.publisher()
        self.step(self.STEP, datetime(2026, 12, 24, 10, 30, tzinfo=timezone.utc))
        self.assertEqual(self.issues(datetime(2026, 12, 24, 11, 0, tzinfo=timezone.utc)), [self.STEP[0]])


if __name__ == '__main__':
    unittest.main()
