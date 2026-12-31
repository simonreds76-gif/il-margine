import json, os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_input_freshness as f

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def write(root, rel, value):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')
    return path


f.EXTERNAL_PATHS['sb1_forecasts'] = 'research/sb1-status.json'
f.EXTERNAL_PATHS['paper_prices'] = 'research/paper-prices-status.json'
f.EXTERNAL_PATHS['women_forecasts'] = 'research/women-status.json'
f.EXTERNAL_PATHS['df_forecasts'] = 'research/df-status.json'


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def healthy(root):
    """A PC folder where every writer ran on time."""
    write(root, 'research/sb1-status.json', {'state': 'CURRENT', 'checked_at': iso(3)})
    write(root, 'research/paper-prices-status.json', {'state': 'CURRENT', 'checked_at': iso(3), 'rows': 0})
    write(root, 'research/women-status.json', {'state': 'CURRENT', 'checked_at': iso(3), 'rows': 0})
    write(root, 'research/df-status.json', {'state': 'CURRENT', 'checked_at': iso(3), 'rows': 0})
    write(root, 'data/oncourt/extraction-status.json', {'state': 'VERIFIED', 'completed_at': iso(2)})
    write(root, 'data/tennis-input-health/forecast-freshness.json', {'state': 'VERIFIED', 'imported_at': iso(2)})
    write(root, 'data/tennis-input-health/refresh-freshness.json', {'player_profiles': {'state': 'VERIFIED', 'verified_at': iso(2)}})
    write(root, 'data/tennis-context-live/status.json', {'status': 'READY', 'generated_at': iso(2)})
    write(root, 'data/oncourt/recent-activity-status.json', {'generated_at': iso(2)})
    write(root, 'data/tennis-input-health/player-stats-source.json', {'state': 'ok', 'checked_on': '2026-12-14'})
    write(root, 'data/tennis-input-health/status.json', {'checked_at': iso(2), 'elo_newest_row_timestamp': '2026-02-27T21:08:25+00:00'})
    write(root, 'data/sackmann/atp_matches_2026.csv', 'tourney_id,tourney_date,winner_id\n1,20261207,5\n2,20261130,6\n')
    write(root, 'data/backtest/tennisabstract-atp-surface-speed.csv', 'x\n1\n')
    write(root, 'data/backtest/tennis-data-atp-refresh.txt',
          'All-date range: 2026-01-04 -> 2026-12-07\nPSW/PSL date range: 2026-01-04 -> 2026-12-07\n')
    write(root, 'data/pinnacle-close-capture-heartbeat.json', {'state': 'ok', 'utc_time': iso(0.5)})
    write(root, 'data/pinnacle-odds-2026-12-15.csv', 'a\n')
    write(root, 'data/injured-players-tennisexplorer.csv', 'a\n')
    write(root, 'data/tennis-props/player-history-status.json', {'state': 'CURRENT', 'generated_at': iso(5)})
    write(root, 'data/tennis-props/pipeline-health.json', {'state': 'HEALTHY', 'generated_at': iso(5)})
    write(root, 'data/tennis-ml-research/match-shape-v1/capture-status.json', {'state': 'CAPTURED', 'checked_at': iso(5)})
    write(root, 'data/tennis-elo-rebuild/health.json', {'status': 'ok', 'checked_at': iso(5)})
    write(root, 'data/tennis-elo-fresh/status.json', {'state': 'CURRENT', 'checked_at': iso(5), 'live_writes': False})
    for rel in ('data/backtest/tennisabstract-atp-surface-speed.csv', 'data/backtest/tennis-data-atp-refresh.txt',
                'data/pinnacle-odds-2026-12-15.csv', 'data/injured-players-tennisexplorer.csv'):
        stamp = (NOW - timedelta(hours=3)).timestamp()
        os.utime(root / rel, (stamp, stamp))


def rows(report):
    return {r['id']: r for r in report['inputs']}


class LocalFreshness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        healthy(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_input_names_tools_source_and_writer(self):
        for item in f.INPUTS:
            self.assertTrue(item.tools and item.source and item.cadence, item.id)
            self.assertTrue(item.max_age_hours > 0, item.id)

    def test_healthy_folder_only_flags_inputs_without_a_writer(self):
        report = f.evaluate_local(self.root, NOW)
        bad = {r['id'] for r in report['inputs'] if r['state'] != 'CURRENT'}
        # Inputs with no scheduled writer can never be current; live Elo is one of them, frozen on purpose.
        self.assertEqual(bad, {'live_elo'} | {i.id for i in f.INPUTS if i.writer is None})
        self.assertNotIn('live_elo', report['stale'])

    def test_live_elo_is_frozen_with_its_date(self):
        r = rows(f.evaluate_local(self.root, NOW))['live_elo']
        self.assertEqual(r['state'], 'FROZEN')
        self.assertTrue(r['last_update'].startswith('2026-02-27'))
        self.assertIn('2027 model', r['detail'])

    def test_old_export_goes_stale(self):
        write(self.root, 'data/oncourt/extraction-status.json', {'state': 'VERIFIED', 'completed_at': iso(40)})
        r = rows(f.evaluate_local(self.root, NOW))['oncourt_exports']
        self.assertEqual(r['state'], 'STALE')

    def test_writer_reporting_failure_is_failed_even_when_recent(self):
        write(self.root, 'data/tennis-props/pipeline-health.json', {'state': 'CORE_RUN_FAILED', 'generated_at': iso(1)})
        r = rows(f.evaluate_local(self.root, NOW))['props_pipeline']
        self.assertEqual(r['state'], 'FAILED')
        self.assertIn('CORE_RUN_FAILED', r['detail'])

    def test_close_capture_skipped_for_lock_is_not_a_failure(self):
        # The 22:30 and 10:05 runs hold the tennis lock, so one close capture skips each time.
        write(self.root, 'data/pinnacle-close-capture-heartbeat.json', {'state': 'skipped_locked', 'utc_time': iso(0.3)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['pinnacle_close']['state'], 'CURRENT')

    def test_close_capture_skipping_for_hours_is_flagged(self):
        write(self.root, 'data/pinnacle-close-capture-heartbeat.json', {'state': 'skipped_locked', 'utc_time': iso(3)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['pinnacle_close']['state'], 'STALE')

    def test_recent_failed_close_heartbeat_is_not_current(self):
        write(self.root, 'data/pinnacle-close-capture-heartbeat.json',
              {'state': 'failed', 'exit_code': 1, 'utc_time': iso(0.01)})
        report = f.evaluate_local(self.root, NOW)
        self.assertEqual(rows(report)['pinnacle_close']['state'], 'FAILED')
        self.assertIn('pinnacle_close', report['stale'])

    def test_close_capture_error_is_still_failed(self):
        write(self.root, 'data/pinnacle-close-capture-heartbeat.json', {'state': 'error', 'utc_time': iso(0.3)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['pinnacle_close']['state'], 'FAILED')

    def test_sb1_forecasts_current_late_and_failed(self):
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['sb1_forecasts']['state'], 'CURRENT')
        write(self.root, 'research/sb1-status.json', {'state': 'CURRENT', 'checked_at': iso(31)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['sb1_forecasts']['state'], 'STALE')
        write(self.root, 'research/sb1-status.json', {'state': 'FAILED', 'checked_at': iso(1)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['sb1_forecasts']['state'], 'FAILED')

    def test_paper_prices_current_late_failed_and_missing(self):
        r = rows(f.evaluate_local(self.root, NOW))['paper_prices']
        self.assertEqual(r['state'], 'CURRENT')
        self.assertIn('Paper records F1 and H2', r['label'])
        write(self.root, 'research/paper-prices-status.json', {'state': 'CURRENT', 'checked_at': iso(31)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['paper_prices']['state'], 'STALE')
        write(self.root, 'research/paper-prices-status.json', {'state': 'FAILED', 'checked_at': iso(1), 'error_type': 'FrozenCodeError'})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['paper_prices']['state'], 'FAILED')
        (self.root / 'research/paper-prices-status.json').unlink()
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['paper_prices']['state'], 'MISSING')
        self.assertEqual(f.resolve_path(Path('/repo'), 'external:paper_prices').name, 'paper-prices-status.json')

    def test_women_forecasts_current_late_failed_and_missing(self):
        status = 'research/women-status.json'
        state = lambda: rows(f.evaluate_local(self.root, NOW))['women_forecasts']['state']
        self.assertEqual(state(), 'CURRENT')          # a day with no women's draw is still a good run
        write(self.root, status, {'state': 'CURRENT', 'checked_at': iso(31)})
        self.assertEqual(state(), 'STALE')
        write(self.root, status, {'state': 'FAILED', 'checked_at': iso(1), 'error_type': 'StaleExportError'})
        self.assertEqual(state(), 'FAILED')
        (self.root / status).unlink()
        self.assertEqual(state(), 'MISSING')

    def test_double_fault_forecasts_current_late_failed_and_missing(self):
        status = 'research/df-status.json'
        row = lambda: rows(f.evaluate_local(self.root, NOW))['df_forecasts']
        self.assertEqual(row()['state'], 'CURRENT')          # a day with no main tour draw is still a good run
        self.assertIn('double-fault', row()['label'])
        write(self.root, status, {'state': 'CURRENT', 'checked_at': iso(31)})
        self.assertEqual(row()['state'], 'STALE')
        write(self.root, status, {'state': 'FAILED', 'checked_at': iso(1), 'error_type': 'FrozenCodeError'})
        self.assertEqual(row()['state'], 'FAILED')
        (self.root / status).unlink()
        self.assertEqual(row()['state'], 'MISSING')

    def test_external_path_is_absolute_on_the_pc(self):
        self.assertTrue(f.resolve_path(Path('/repo'), 'external:sb1_forecasts').name == 'sb1-status.json')
        self.assertEqual(f.resolve_path(Path('/repo'), 'data/x.json'), Path('/repo/data/x.json'))

    def test_old_failure_is_reported_as_failure_not_just_late(self):
        write(self.root, 'data/tennis-props/pipeline-health.json', {'state': 'CORE_RUN_FAILED', 'generated_at': iso(200)})
        r = rows(f.evaluate_local(self.root, NOW))['props_pipeline']
        self.assertEqual(r['state'], 'FAILED')
        self.assertIn('late', r['detail'])

    def test_fresh_elo_failure_is_loud(self):
        write(self.root, 'data/tennis-elo-fresh/status.json', {'state': 'FAILED', 'checked_at': iso(1)})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['fresh_elo']['state'], 'FAILED')

    def test_off_season_pauses_main_tour_only_inputs(self):
        write(self.root, 'data/tennis-props/pipeline-health.json', {'state': 'CORE_RUN_FAILED', 'generated_at': iso(200)})
        with patch.object(f, 'season_state', return_value='OFF_SEASON'):
            report = f.evaluate_local(self.root, NOW)
        r = rows(report)['props_pipeline']
        self.assertEqual(r['state'], 'PAUSED')
        self.assertIn('Off-season', r['detail'])
        self.assertNotIn('props_pipeline', report['stale'])

    def test_in_season_failure_stays_loud(self):
        write(self.root, 'data/tennis-props/pipeline-health.json', {'state': 'CORE_RUN_FAILED', 'generated_at': iso(200)})
        with patch.object(f, 'season_state', return_value='IN_SEASON'):
            self.assertEqual(rows(f.evaluate_local(self.root, NOW))['props_pipeline']['state'], 'FAILED')

    def test_off_season_never_pauses_all_year_inputs(self):
        write(self.root, 'data/oncourt/extraction-status.json', {'state': 'VERIFIED', 'completed_at': iso(40)})
        with patch.object(f, 'season_state', return_value='OFF_SEASON'):
            self.assertEqual(rows(f.evaluate_local(self.root, NOW))['oncourt_exports']['state'], 'STALE')

    def no_singles(self, **change):
        write(self.root, 'data/tennis-props/pipeline-health.json', {'state': 'CORE_RUN_FAILED', 'generated_at': iso(200)})
        write(self.root, 'data/tennis-props/season-status.json', {'state': 'NO_FIXTURES', 'as_of': NOW.date().isoformat(), 'generated_at': iso(1), **change})
        with patch('tennis_props_calendar.props_season', return_value={'state': 'IN_SEASON'}):
            return f.evaluate_local(self.root, NOW)

    def test_the_pc_report_carries_the_recent_atp_result_days(self):
        with patch('tennis_props_calendar.result_days', return_value=['2026-11-22']):
            self.assertEqual(f.evaluate_local(self.root, NOW)['atp_result_days'], ['2026-11-22'])
        self.assertIsNone(f.evaluate_local(self.root, NOW)['atp_result_days'])          # no export here: unknown, not empty

    def test_a_verified_day_with_no_singles_pauses_the_props_rows(self):
        report = self.no_singles()                          # 30 Dec 2026: the calendar says season, but no match is on sale yet
        r = rows(report)['props_pipeline']
        self.assertEqual((r['state'], report['props_season']), ('PAUSED', 'NO_FIXTURES'))
        self.assertIn('No singles to price', r['detail'])
        self.assertNotIn('props_pipeline', report['stale'])

    def test_an_old_or_unreadable_answer_does_not_pause(self):
        for change in ({'generated_at': iso(40)}, {'generated_at': 'x'}, {'state': 'IN_SEASON'}, {'generated_at': iso(201)}):
            self.assertEqual(rows(self.no_singles(**change))['props_pipeline']['state'], 'FAILED', change)

    def test_unknown_season_does_not_pause(self):
        write(self.root, 'data/tennis-props/pipeline-health.json', {'state': 'CORE_RUN_FAILED', 'generated_at': iso(1)})
        with patch.object(f, 'season_state', return_value=None):
            self.assertEqual(rows(f.evaluate_local(self.root, NOW))['props_pipeline']['state'], 'FAILED')

    def test_missing_file_is_missing_not_current(self):
        (self.root / 'data/oncourt/recent-activity-status.json').unlink()
        r = rows(f.evaluate_local(self.root, NOW))['recent_activity']
        self.assertEqual(r['state'], 'MISSING')

    def test_unreadable_json_is_missing(self):
        write(self.root, 'data/tennis-context-live/status.json', '{not json')
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['pricing_context']['state'], 'MISSING')

    def test_future_timestamp_is_not_trusted(self):
        write(self.root, 'data/oncourt/recent-activity-status.json', {'generated_at': (NOW + timedelta(hours=3)).isoformat()})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['recent_activity']['state'], 'INVALID')

    def test_sackmann_uses_newest_tournament_date_not_file_time(self):
        write(self.root, 'data/sackmann/atp_matches_2026.csv', 'tourney_id,tourney_date\n1,20260525\n')
        write(self.root, 'data/sackmann/atp_matches_qual_chall_2026.csv', 'tourney_id,tourney_date\n1,20260601\n')
        r = rows(f.evaluate_local(self.root, NOW))['sackmann_matches']
        self.assertEqual(r['state'], 'FROZEN')  # upstream stopped 1 Jun 2026: frozen on purpose since 16 Dec
        self.assertTrue(r['last_update'].startswith('2026-06-01'))

    def test_sackmann_still_stale_if_our_copy_falls_behind_a_live_upstream(self):
        with patch.object(f, 'INPUTS', tuple(i if i.id != 'sackmann_matches' else
                                             __import__('dataclasses').replace(i, frozen_since='') for i in f.INPUTS)):
            write(self.root, 'data/sackmann/atp_matches_2026.csv', 'tourney_id,tourney_date\n1,20260525\n')
            write(self.root, 'data/sackmann/atp_matches_qual_chall_2026.csv', 'tourney_id,tourney_date\n1,20260601\n')
            self.assertEqual(rows(f.evaluate_local(self.root, NOW))['sackmann_matches']['state'], 'STALE')

    def test_date_only_field_counts_as_that_day(self):
        write(self.root, 'data/tennis-input-health/player-stats-source.json', {'state': 'ok', 'checked_on': '2026-12-01'})
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['advanced_h2h']['state'], 'STALE')

    def test_report_never_contains_secrets_or_absolute_paths(self):
        text = json.dumps(f.evaluate_local(self.root, NOW))
        self.assertNotIn(str(self.root), text)
        self.assertNotIn('SUPABASE', text)

    def test_write_local_is_atomic_json(self):
        out = f.write_local(self.root, NOW)
        saved = json.loads((self.root / f.LOCAL_STATUS).read_text(encoding='utf-8'))
        self.assertEqual(saved, out)
        self.assertEqual(saved['version'], f.VERSION)


class HostedFreshness(unittest.TestCase):
    def local_section(self, checked_hours=3, state='CURRENT'):
        return {'version': f.VERSION, 'checked_at': iso(checked_hours),
                'inputs': [{'id': 'oncourt_exports', 'label': 'OnCourt exports', 'tools': ['all'], 'state': state,
                            'last_update': iso(4), 'age_hours': 4, 'max_age_hours': 30, 'detail': ''}],
                'stale': [] if state == 'CURRENT' else ['oncourt_exports']}

    def runs(self, hours):
        return {w: iso(h) for w, h in hours.items()}

    def test_old_pc_section_makes_pc_pipeline_stale(self):
        report = f.evaluate_hosted(self.local_section(checked_hours=50), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW)
        r = rows(report)['pc_pipeline']
        self.assertEqual(r['state'], 'STALE')
        self.assertIn('pc_pipeline', report['stale'])

    def test_missing_pc_section_is_missing(self):
        report = f.evaluate_hosted(None, self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW)
        self.assertEqual(rows(report)['pc_pipeline']['state'], 'MISSING')

    def test_hosted_workflow_without_recent_success_is_stale(self):
        hours = {w.workflow: 0.2 for w in f.HOSTED}
        hours['tennis-sharp-feed.yml'] = 5
        report = f.evaluate_hosted(self.local_section(), self.runs(hours), {}, NOW)
        self.assertEqual(rows(report)['sharp_feed']['state'], 'STALE')

    def test_local_rows_are_carried_and_stale_merged(self):
        report = f.evaluate_hosted(self.local_section(state='STALE'), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW)
        self.assertEqual(rows(report)['oncourt_exports']['state'], 'STALE')
        self.assertIn('oncourt_exports', report['stale'])

    def test_db_timestamps_are_information_not_freshness(self):
        report = f.evaluate_hosted(self.local_section(), self.runs({w.workflow: 0.2 for w in f.HOSTED}),
                                   {'player_elo': '2026-02-27T21:08:25+00:00', 'player_venue_stats': None}, NOW)
        self.assertEqual(report['db_newest_rows']['player_elo'], '2026-02-27T21:08:25+00:00')
        self.assertIsNone(report['db_newest_rows']['player_venue_stats'])

    def test_alert_text_lists_each_problem_once_in_plain_words(self):
        report = f.evaluate_hosted(self.local_section(state='STALE'), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW)
        text = f.alert_text(report)
        self.assertIn('Tennis input freshness', text)
        self.assertEqual(text.count('OnCourt exports'), 1)
        self.assertNotIn('—', text)

    def test_alert_times_are_uk_time_not_utc(self):
        report = {'inputs': [{'id': 'a', 'label': 'Winter input', 'state': 'STALE', 'writer': 'x.py',
                              'last_update': '2026-12-15T10:07:35+00:00'},
                             {'id': 'b', 'label': 'Summer input', 'state': 'STALE', 'writer': 'y.py',
                              'last_update': '2026-07-01T09:00:00+00:00'}]}
        text = f.alert_text(report)
        self.assertIn('15 Dec 10:07 UK', text)
        self.assertIn('1 Jul 10:00 UK', text)  # BST is UTC+1
        self.assertNotIn('UTC', text)

    def test_missing_pc_report_says_not_uploaded_yet(self):
        report = f.evaluate_hosted(None, self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW)
        text = f.alert_text(report)
        self.assertIn('PC tennis pipeline report: MISSING (not uploaded yet', text)
        self.assertNotIn('never', text)

    def test_db_probe_falls_back_through_date_columns_and_never_guesses(self):
        class Resp:
            def __init__(self, code, data=None): self.status_code, self._data = code, data
            def json(self): return self._data
        calls = []

        def get(table, params):
            calls.append((table, params['select']))
            if table == 'player_elo':
                return Resp(200, [{'updated_at': '2026-02-27T21:08:25+00:00'}])
            if table == 'daily_fair_odds' and params['select'] == 'computed_at':
                return Resp(200, [{'computed_at': '2026-12-15T10:24:00+00:00'}])
            return Resp(400)
        newest = f.db_newest_rows(get)
        self.assertEqual(newest['player_elo'], '2026-02-27T21:08:25+00:00')
        self.assertEqual(newest['daily_fair_odds'], '2026-12-15T10:24:00+00:00')
        self.assertIsNone(newest['player_venue_stats'])
        self.assertIn(('player_venue_stats', 'created_at'), calls)

    def test_softbook_capture_is_watched(self):
        self.assertIn('tennis-softbook-capture.yml', {w.workflow for w in f.HOSTED})

    def test_delivered_alert_finishes_green(self):
        # Known stale inputs are reported by Telegram and the Monitor; waking the triage every day adds nothing.
        self.assertEqual(f.exit_code(problems=True, monitor_saved=True, telegram_sent=True), 0)

    def test_undelivered_alert_fails_the_job(self):
        self.assertEqual(f.exit_code(problems=True, monitor_saved=True, telegram_sent=False), 1)
        self.assertEqual(f.exit_code(problems=True, monitor_saved=False, telegram_sent=True), 1)

    def test_broken_monitor_save_fails_even_when_all_current(self):
        self.assertEqual(f.exit_code(problems=False, monitor_saved=False, telegram_sent=False), 1)
        self.assertEqual(f.exit_code(problems=False, monitor_saved=True, telegram_sent=False), 0)

    def releases(self, day='2026-12-15', atp_through='2026-11-22'):
        return {'src/data/return-atlas-release.json': {'checkedAt': '2026-11-23', 'through': atp_through},
                'src/data/challenger-atlas-release.json': {'checkedAt': day, 'through': day},
                'src/data/wta-atlas-release.json': {'checkedAt': day, 'through': day, 'bet365RecordedTo': day},
                'src/data/tennis-matchup-release.json': {'checkedAt': day, 'through': atp_through},
                'public/tennis-matchday/context.json': {'asOf': day, 'sourceUpdatedAt': f'{day}T10:07:35+00:00'}}

    def test_public_tools_current_when_published_today(self):
        report = f.evaluate_hosted(self.local_section(), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW,
                                   releases=self.releases())
        r = rows(report)
        for key in ('challenger_atlas', 'matchup_lab', 'tennis_matchday'):
            self.assertEqual(r[key]['state'], 'CURRENT', key)

    def test_return_atlas_paused_off_season_and_late_in_season(self):
        local = {**self.local_section(), 'props_season': 'OFF_SEASON'}
        r = rows(f.evaluate_hosted(local, self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW, releases=self.releases()))
        self.assertEqual(r['return_atlas']['state'], 'PAUSED')
        local['props_season'] = 'IN_SEASON'
        r = rows(f.evaluate_hosted(local, self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW, releases=self.releases()))
        self.assertEqual(r['return_atlas']['state'], 'STALE')

    def atp_row(self, season, days=None, through='2026-11-22'):
        local = {**self.local_section(), 'props_season': season}
        if days is not None:
            local['atp_result_days'] = days
        return rows(f.evaluate_hosted(local, self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW,
                                      releases=self.releases(atp_through=through)))['return_atlas']

    def test_return_atlas_paused_while_no_singles_are_on_sale(self):
        self.assertEqual(self.atp_row('NO_FIXTURES')['state'], 'PAUSED')      # 31 Dec 2026: the United Cup had opened the season

    def test_return_atlas_is_late_only_when_a_result_has_waited_a_week(self):
        row = self.atp_row('IN_SEASON', ['2026-11-21', '2026-11-22'])         # first January days: nothing new was played
        self.assertEqual(row['state'], 'PAUSED')
        self.assertIn('2026-11-22', row['detail'])
        row = self.atp_row('IN_SEASON', ['2026-11-22', '2026-12-10', '2026-12-14'])
        self.assertEqual(row['state'], 'CURRENT')
        self.assertIn('2026-12-10', row['detail'])
        self.assertEqual(self.atp_row('IN_SEASON', ['2026-11-22', '2026-12-01', '2026-12-14'])['state'], 'STALE')
        self.assertEqual(self.atp_row('OFF_SEASON', ['2026-12-01'])['state'], 'STALE')  # real results beat the calendar

    def test_an_empty_or_broken_result_list_proves_nothing(self):
        for days in ([], 'x', [None], ['soon']):
            self.assertEqual(self.atp_row('IN_SEASON', days)['state'], 'STALE', days)

    def challenger_row(self, checked, results, matchup, now=NOW):
        rel = self.releases()
        rel['src/data/challenger-atlas-release.json'] = {'checkedAt': checked, 'through': results, 'resultsThrough': results}
        rel['src/data/tennis-matchup-release.json']['checkedAt'] = matchup
        return rows(f.evaluate_hosted(self.local_section(), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, now,
                                      releases=rel))['challenger_atlas']

    def test_challenger_without_new_matches_is_current_when_the_morning_run_published(self):
        # 28 Dec: no Challenger match since the 20th, so the file kept its old date and was called late every day.
        row = self.challenger_row('2026-12-08', '2026-12-07', '2026-12-15')
        self.assertEqual(row['state'], 'CURRENT')
        self.assertIn('2026-12-07', row['detail'])

    def test_challenger_is_late_when_the_morning_run_did_not_publish(self):
        self.assertEqual(self.challenger_row('2026-12-08', '2026-12-07', '2026-12-13')['state'], 'STALE')

    def test_challenger_without_results_for_three_weeks_is_late(self):
        # The longest normal gap is about two weeks at Christmas; beyond that something is stuck.
        self.assertEqual(self.challenger_row('2026-11-21', '2026-11-20', '2026-12-15')['state'], 'STALE')

    def test_challenger_with_no_result_date_stays_late(self):
        self.assertEqual(self.challenger_row('2026-12-08', None, '2026-12-15')['state'], 'STALE')

    def test_old_or_missing_public_release_is_flagged(self):
        rel = self.releases(day='2026-12-12')
        del rel['public/tennis-matchday/context.json']
        r = rows(f.evaluate_hosted(self.local_section(), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW, releases=rel))
        self.assertEqual(r['matchup_lab']['state'], 'STALE')
        self.assertEqual(r['tennis_matchday']['state'], 'MISSING')

    def test_all_clear_has_no_alert(self):
        report = f.evaluate_hosted(self.local_section(), self.runs({w.workflow: 0.2 for w in f.HOSTED}), {}, NOW, releases=self.releases(atp_through='2026-12-14'))
        self.assertEqual(report['stale'], [])
        self.assertIsNone(f.alert_text(report))


if __name__ == '__main__':
    unittest.main()


class BackupClockFreshness(unittest.TestCase):
    """Started every 15 minutes by the tennis clock; checks once a day after 10:47 UK."""

    def test_due_after_slot_when_not_saved_today(self):
        now = datetime(2026, 12, 16, 11, 2, tzinfo=timezone.utc)
        self.assertTrue(f.check_due(now, '10:47', '2026-12-15T10:48:00+00:00'))

    def test_not_due_once_saved_after_slot(self):
        now = datetime(2026, 12, 16, 12, 2, tzinfo=timezone.utc)
        self.assertFalse(f.check_due(now, '10:47', '2026-12-16T10:49:00+00:00'))

    def test_not_due_before_slot(self):
        now = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
        self.assertFalse(f.check_due(now, '10:47', None))

    def test_hosted_run_stops_early_when_not_due(self):
        class Resp:
            status_code = 200
            def json(self):
                return [{'updated_at': '2026-12-16T10:49:00+00:00'}]
        env = {'NEXT_PUBLIC_SUPABASE_URL': 'https://x', 'SUPABASE_SERVICE_ROLE_KEY': 'k'}
        with patch.dict(os.environ, env), patch.object(f, '_rest', return_value=lambda table, params: Resp()), \
                patch.object(f, '_utcnow', return_value=datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)), \
                patch.object(f, 'evaluate_hosted', side_effect=AssertionError('must not run')):
            self.assertEqual(f.run_hosted(due_after='10:47'), 0)


class SoftbookLastSave(unittest.TestCase):
    """Gated runs succeed every 15 minutes, so the soft-book row reads the archive's last save."""

    def fake_get(self, url, params=None, timeout=None, headers=None):
        class R:
            status_code = 200
            def __init__(self, data):
                self.data = data
            def json(self):
                return self.data
        if 'il-margine-match-archive/commits' in url:
            self.archive_calls.append((params, headers.get('Authorization', '')))
            return R([{'commit': {'committer': {'date': '2026-12-16T08:16:30Z'}}}])
        return R({'workflow_runs': [{'updated_at': '2026-12-16T11:00:00Z'}]})

    def setUp(self):
        self.archive_calls = []

    def test_softbook_uses_last_archive_save_not_last_run(self):
        import requests
        with patch.object(requests, 'get', side_effect=self.fake_get):
            runs = f.last_successes('o/r', 'gh-token', archive_token='arch-token')
        self.assertEqual(runs['tennis-softbook-capture.yml'], '2026-12-16T08:16:30Z')
        self.assertEqual(runs['tennis-sharp-feed.yml'], '2026-12-16T11:00:00Z')
        self.assertEqual(self.archive_calls[0][0]['path'], 'prices/tennis-softbook')

    def test_without_archive_token_the_save_is_unknown_not_a_gated_run(self):
        import requests
        with patch.object(requests, 'get', side_effect=self.fake_get):
            runs = f.last_successes('o/r', 'gh-token')
        self.assertIsNone(runs['tennis-softbook-capture.yml'])

    def test_softbook_late_after_seven_hours(self):
        item = [h for h in f.HOSTED if h.id == 'softbook_capture'][0]
        self.assertEqual(item.max_age_hours, 7)


class FrozenOnPurpose(unittest.TestCase):
    """Known, dated, accepted: shown on the Monitor as frozen, not alarmed daily."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        healthy(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reference_tables_are_frozen_with_their_date(self):
        r = rows(f.evaluate_local(self.root, NOW))
        for key, day in (('venue_stats', '2026-02-27'), ('league_averages', '2026-02-27'), ('tournament_pace', '2026-03-29')):
            self.assertEqual(r[key]['state'], 'FROZEN', key)
            self.assertTrue(r[key]['last_update'].startswith(day), key)
            self.assertIn('Frozen on purpose', r[key]['detail'])

    def test_frozen_is_not_a_problem(self):
        self.assertNotIn('FROZEN', f.PROBLEMS)

    def test_live_elo_is_frozen_until_a_2027_model_is_promoted(self):
        self.assertEqual(rows(f.evaluate_local(self.root, NOW))['live_elo']['state'], 'FROZEN')

    def test_sackmann_past_its_upstream_stop_is_frozen(self):
        write(self.root, 'data/sackmann/atp_matches_2026.csv', 'tourney_id,tourney_date,winner_id\n1,20260525,5\n')
        write(self.root, 'data/sackmann/atp_matches_qual_chall_2026.csv', 'tourney_id,tourney_date,winner_id\n1,20260601,5\n')
        r = rows(f.evaluate_local(self.root, NOW))['sackmann_matches']
        self.assertEqual(r['state'], 'FROZEN')
        self.assertIn('OnCourt', r['detail'])

    def test_tennis_data_is_frozen_since_we_stopped_downloading(self):
        r = rows(f.evaluate_local(self.root, NOW))['tennis_data_closes']
        self.assertEqual(r['state'], 'FROZEN')
        self.assertIn('no automated downloads', r['detail'])
        self.assertIn('13 Jan 2026', r['detail'])


class WaitForMorningRun(unittest.TestCase):
    """The 10:47 check can beat a slow PC morning run. Rows that run writes wait, and are
    rechecked every 15 minutes, until 12:30 UK; only then are they called late."""

    def report(self, state='STALE', ids=('challenger_atlas', 'matchup_lab', 'sharp_feed')):
        inputs = [{'id': i, 'label': i, 'state': state, 'detail': 'checkedAt 2026-12-17',
                   'last_update': '2026-12-17T00:00:00+00:00'} for i in ids]
        return {'inputs': inputs, 'stale': [r['id'] for r in inputs]}

    def test_morning_rows_wait_before_the_deadline(self):
        out = f.hold_for_morning_run(self.report(), datetime(2026, 12, 18, 10, 48, tzinfo=timezone.utc))
        r = rows(out)
        self.assertEqual(r['challenger_atlas']['state'], 'WAITING')
        self.assertEqual(r['matchup_lab']['state'], 'WAITING')
        self.assertIn('12:30 UK', r['matchup_lab']['detail'])
        self.assertEqual(sorted(out['waiting']), ['challenger_atlas', 'matchup_lab'])
        self.assertEqual(out['stale'], ['sharp_feed'])  # a hosted job is not the morning run: still loud

    def test_waiting_rows_are_not_in_the_alert(self):
        out = f.hold_for_morning_run(self.report(ids=('challenger_atlas', 'matchup_lab')),
                                     datetime(2026, 12, 18, 10, 48, tzinfo=timezone.utc))
        self.assertIsNone(f.alert_text(out))

    def test_late_after_the_deadline(self):
        out = f.hold_for_morning_run(self.report(), datetime(2026, 12, 18, 12, 31, tzinfo=timezone.utc))
        self.assertEqual(rows(out)['matchup_lab']['state'], 'STALE')
        self.assertEqual(out['waiting'], [])
        self.assertIn('Matchup', f.alert_text({'inputs': [{**rows(out)['matchup_lab'], 'label': 'Matchup Lab'}]}))

    def test_deadline_is_uk_time_in_summer(self):
        # 11:45 UTC is 12:45 BST: past the deadline.
        out = f.hold_for_morning_run(self.report(), datetime(2026, 7, 1, 11, 45, tzinfo=timezone.utc))
        self.assertEqual(rows(out)['matchup_lab']['state'], 'STALE')

    def test_missing_or_failed_release_never_waits(self):
        for state in ('MISSING', 'FAILED', 'INVALID'):
            out = f.hold_for_morning_run(self.report(state=state, ids=('matchup_lab',)),
                                         datetime(2026, 12, 18, 10, 48, tzinfo=timezone.utc))
            self.assertEqual(rows(out)['matchup_lab']['state'], state)

    def test_pc_report_and_every_public_tool_can_wait(self):
        self.assertEqual(set(f.MORNING_RUN_ROWS),
                         {'pc_pipeline', 'return_atlas', 'challenger_atlas', 'wta_atlas', 'matchup_lab', 'tennis_matchday'})

    def test_recheck_due_while_rows_wait_today(self):
        now = datetime(2026, 12, 18, 11, 3, tzinfo=timezone.utc)
        self.assertTrue(f.check_due(now, '10:47', '2026-12-18T10:48:00+00:00', last_waiting=['matchup_lab']))
        self.assertFalse(f.check_due(now, '10:47', '2026-12-18T10:48:00+00:00', last_waiting=[]))

    def test_yesterdays_waiting_does_not_start_an_early_check(self):
        now = datetime(2026, 12, 19, 0, 15, tzinfo=timezone.utc)
        self.assertFalse(f.check_due(now, '10:47', '2026-12-18T12:15:00+00:00', last_waiting=['matchup_lab']))

    def test_hosted_run_rechecks_when_last_save_was_waiting(self):
        class Resp:
            status_code = 200
            def json(self):
                return [{'updated_at': '2026-12-18T10:48:00+00:00', 'waiting': ['matchup_lab']}]
        env = {'NEXT_PUBLIC_SUPABASE_URL': 'https://x', 'SUPABASE_SERVICE_ROLE_KEY': 'k', 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_TOKEN': 't'}
        with patch.dict(os.environ, env), patch.object(f, '_rest', return_value=lambda table, params: Resp()), \
                patch.object(f, '_utcnow', return_value=datetime(2026, 12, 18, 11, 3, tzinfo=timezone.utc)), \
                patch.object(f, 'last_successes', return_value={}), patch.object(f, 'db_newest_rows', return_value={}), \
                patch.object(f, 'evaluate_hosted', side_effect=RuntimeError('ran')):
            with self.assertRaisesRegex(RuntimeError, 'ran'):
                f.run_hosted(due_after='10:47')


class AlertOncePerDay(unittest.TestCase):
    """22 Dec: while rows waited for the morning run the check ran every 15 minutes, and each
    recheck sent the same Telegram alert again. A known problem is sent once per UK day."""
    BAD = {'inputs': [{'id': 'pinnacle_daily', 'label': 'Pinnacle daily odds file', 'state': 'STALE'},
                      {'id': 'matchup_lab', 'label': 'Matchup Lab', 'state': 'WAITING'}]}

    def test_first_alert_of_the_day_is_sent(self):
        self.assertTrue(f.alert_is_new(self.BAD, None, NOW))
        self.assertTrue(f.alert_is_new(self.BAD, {'day': '2026-12-14', 'rows': ['pinnacle_daily:STALE']}, NOW))

    def test_same_problems_later_that_day_are_not_sent_again(self):
        self.assertFalse(f.alert_is_new(self.BAD, {'day': '2026-12-15', 'rows': ['pinnacle_daily:STALE', 'x:STALE']}, NOW))

    def test_new_or_changed_problem_is_sent(self):
        old = {'day': '2026-12-15', 'rows': ['pinnacle_daily:STALE']}
        self.assertTrue(f.alert_is_new({'inputs': [{'id': 'pinnacle_daily', 'state': 'FAILED'}]}, old, NOW))
        self.assertTrue(f.alert_is_new({'inputs': self.BAD['inputs'] + [{'id': 'b', 'state': 'STALE'}]}, old, NOW))

    def test_day_is_the_uk_day(self):
        late = datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)  # 00:30 on 2 July in London
        self.assertEqual(f.alerted_record(self.BAD, None, late), {'day': '2026-07-02', 'rows': ['pinnacle_daily:STALE']})

    def run_hosted(self, sent_ok=True, alerted=None, due_after='10:47'):
        saved, sent = [], []

        class Resp:
            status_code, ok = 200, sent_ok

            def __init__(self, value=None):
                self.value = value

            def json(self):
                return self.value

        def get(table, params):
            if 'waiting' in params['select']:
                return Resp([{'updated_at': '2026-12-15T10:48:00+00:00', 'waiting': ['matchup_lab'], 'alerted': alerted}])
            return Resp([])

        def post(url, **kw):
            if 'telegram' in url:
                sent.append(kw['json']['text'])
                return Resp()
            saved.append(kw['json'][0]['payload'])
            return type('S', (), {'status_code': 201})()

        report = {'checked_at': NOW.isoformat(), 'db_newest_rows': {}, 'waiting': ['matchup_lab'],
                  'inputs': [dict(r) for r in self.BAD['inputs']]}
        env = {'NEXT_PUBLIC_SUPABASE_URL': 'https://x', 'SUPABASE_SERVICE_ROLE_KEY': 'k', 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_TOKEN': 't',
               'OPS_ALERT_TELEGRAM_BOT_TOKEN': 'b', 'OPS_ALERT_TELEGRAM_CHAT_ID': 'c'}
        with patch.dict(os.environ, env), patch.object(f, '_rest', return_value=get), \
                patch.object(f, '_utcnow', return_value=NOW), patch.object(f, 'last_successes', return_value={}), \
                patch.object(f, 'db_newest_rows', return_value={}), patch.object(f, 'evaluate_hosted', return_value=report), \
                patch.object(f, 'hold_for_morning_run', side_effect=lambda r, now: r), patch('requests.post', side_effect=post):
            code = f.run_hosted(due_after=due_after)
        return code, sent, saved

    def test_recheck_saves_the_monitor_but_stays_quiet(self):
        code, sent, saved = self.run_hosted(alerted={'day': '2026-12-15', 'rows': ['pinnacle_daily:STALE']})
        self.assertEqual((code, sent), (0, []))
        self.assertEqual(saved[0]['alerted']['rows'], ['pinnacle_daily:STALE'])

    def test_sent_alert_is_remembered(self):
        code, sent, saved = self.run_hosted()
        self.assertEqual((code, len(sent)), (0, 1))
        self.assertEqual(saved[0]['alerted'], {'day': '2026-12-15', 'rows': ['pinnacle_daily:STALE']})

    def test_failed_send_is_not_remembered_so_the_next_check_tries_again(self):
        code, sent, saved = self.run_hosted(sent_ok=False)
        self.assertEqual(code, 1)
        self.assertEqual(saved[0]['alerted']['rows'], [])

    def test_manual_start_always_sends(self):
        with patch.object(f, 'alert_is_new', return_value=False):
            _, sent, _ = self.run_hosted(due_after=None)
        self.assertEqual(len(sent), 1)


class VerifiedEmptySlate(unittest.TestCase):
    """No ATP or Challenger tennis (Christmas): the run writes no odds file and skips pricing. That is not late."""

    def check(self, coverage, sync):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            healthy(root)
            write(root, 'data/tennis-input-health/forecast-freshness.json', {'state': 'VERIFIED', 'imported_at': iso(48)})
            old = (NOW - timedelta(hours=48)).timestamp()
            os.utime(root / 'data/pinnacle-odds-2026-12-15.csv', (old, old))
            write(root, 'data/backtest/masters-qualifying-coverage.json', coverage)
            write(root, 'data/oncourt/recent-history-sync-status.json', sync)
            found = {i.id: i for i in f.INPUTS}
            return {k: f.check_input(root, found[k], NOW) for k in ('pinnacle_daily', 'oncourt_import')}

    EMPTY = {'status': 'verified_no_fixtures', 'scheduled_singles': 0, 'generated_at': iso(13)}
    SYNC = {'status': 'VERIFIED_ADDITIONS_WITH_COVERAGE_GAPS', 'checked_at': iso(2)}

    def test_both_rows_are_current(self):
        out = self.check(self.EMPTY, self.SYNC)
        self.assertEqual({k: v['state'] for k, v in out.items()}, {'pinnacle_daily': 'CURRENT', 'oncourt_import': 'CURRENT'})
        self.assertIn('No ATP or Challenger singles', out['pinnacle_daily']['detail'])

    def test_missing_prices_for_scheduled_matches_still_alert(self):
        out = self.check({**self.EMPTY, 'status': 'missing_scheduled_prices', 'scheduled_singles': 4}, self.SYNC)
        self.assertEqual([v['state'] for v in out.values()], ['STALE', 'STALE'])

    def test_old_receipt_or_unverified_import_still_alerts(self):
        out = self.check({**self.EMPTY, 'generated_at': iso(40)}, self.SYNC)
        self.assertEqual([v['state'] for v in out.values()], ['STALE', 'STALE'])
        out = self.check(self.EMPTY, {'status': 'EMPTY_EXPORT_FRESHNESS_UNVERIFIED', 'checked_at': iso(2)})
        self.assertEqual(out['oncourt_import']['state'], 'STALE')

    def after_failed_pricing(self, failed_hours=36, slate_hours=1, **sync):
        """25 to 27 Dec 2026: pricing failed one night, then only team events were listed, so pricing never ran
        again to replace its record, while every later run loaded the tables. The row said FAILED for two days."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            healthy(root)
            write(root, 'data/tennis-input-health/forecast-freshness.json',
                  {'state': 'CALCULATION_FAILED', 'exit_code': 1, 'imported_at': iso(failed_hours)})
            write(root, 'data/backtest/masters-qualifying-coverage.json',
                  {'status': 'team_events_only', 'scheduled_singles': 0, 'generated_at': iso(slate_hours)})
            write(root, 'data/oncourt/recent-history-sync-status.json', {**self.SYNC, 'checked_at': iso(1.1), **sync})
            return f.check_input(root, next(i for i in f.INPUTS if i.id == 'oncourt_import'), NOW)

    def test_a_later_empty_run_with_a_verified_import_clears_an_old_pricing_failure(self):
        for hours in (36, 12):      # late or not, the old record says nothing about the import that followed
            out = self.after_failed_pricing(failed_hours=hours)
            self.assertEqual(out['state'], 'CURRENT', out)
            self.assertIn('Only team events', out['detail'])

    def test_a_pricing_failure_after_the_empty_run_still_alerts(self):
        self.assertEqual(self.after_failed_pricing(failed_hours=0.5)['state'], 'FAILED')

    def test_an_import_that_did_not_verify_still_alerts_after_a_pricing_failure(self):
        self.assertEqual(self.after_failed_pricing(status='FAILED')['state'], 'FAILED')
        self.assertEqual(self.after_failed_pricing(checked_at=iso(37))['state'], 'FAILED')
        self.assertEqual(self.after_failed_pricing(failed_hours=12, checked_at=iso(13))['state'], 'FAILED')

    def test_an_old_empty_run_does_not_hide_a_newer_pricing_failure(self):
        self.assertEqual(self.after_failed_pricing(failed_hours=12, slate_hours=13)['state'], 'FAILED')
