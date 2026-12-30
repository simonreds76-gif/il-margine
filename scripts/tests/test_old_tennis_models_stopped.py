"""Simone stopped the older tennis models on 30 Dec 2026, after Fable's review of every tennis model.

They register nothing new and send nothing. The strict lane still records, silently, as the baseline for the January
review. Saved records stay, and open bets still settle. The locked study files are not edited."""
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
STOPPED_PROFILES = ('volume_200', 'volume_275', 'spread_v1_shadow', 'spread_v1_clay_fav', 'challenger_ml_shadow', 'grass_bo3', 'clay_bo3', 'cpi_speed_shadow')


def text(name):
    return (SCRIPTS / name).read_text(encoding='utf-8-sig')


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Runners(unittest.TestCase):
    def test_no_job_registers_an_old_lane(self):
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1'):
            source = text(name)
            for profile in STOPPED_PROFILES:
                self.assertNotIn(profile, source, name)
            self.assertNotIn('volumeCfg', source, name)
            self.assertNotIn('tennis_ace_compass', source, name)

    def test_the_strict_lane_still_runs_and_the_old_slam_lane_does_not(self):
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1'):
            source = text(name)
            self.assertRegex(source, r'strict-policy-report\.py.{0,12}--append.{0,8}--compare-overlay')
            self.assertNotIn('bo5', source.lower(), name)

    def test_the_manual_odds_run_registers_strict_only(self):
        source = text('run-daily-odds.py')
        self.assertIn('--compare-overlay', source)
        for part in ('spread_v1', 'bo5', 'cpi_speed'):
            self.assertNotIn(part, source.lower())

    def test_open_bets_of_the_stopped_lanes_still_settle(self):
        nightly = text('oncourt-settle-nightly.ps1')
        for part in ('strict-signals-archive.csv', 'spreadv1-archive.csv', 'challenger-ml-v2-archive.csv', 'clay_bo3-archive.csv', 'grass_bo3-archive.csv',
                     'tennis-model-market-gap-archive.csv', 'slam-bo5-archive.csv', '"volume_200"'):
            self.assertIn(part, nightly)

    def test_no_new_provisional_picks(self):
        self.assertNotIn('market-gap-audit', text('run-daily-odds.py'))

    def test_the_props_run_keeps_prices_and_running_studies_only(self):
        """The new double-fault model needs the Bet365 prices, not the old models."""
        source = text('run-tennis-props-daily.py')
        for part in ('tennis_ace_compass', 'tennis_most_df', 'tennis_sisal_5050', 'v4', 'most-aces-forecast', 'most-aces-shadow', 'most_aces_current', 'most-aces-direct',
                     'v3-live', 'venue-ace', 'venue_ace', 'rate-trend', 'df_surface', 'service_break', 'shadow-tracker'):
            self.assertNotIn(part, source)
        for part in ('tennis-props-scrape-bet365.py', 'tennis-props-build-price-history.py', 'tennis-props-settle-shadow.py'):
            self.assertIn(part, source)

    def test_an_on_demand_refresh_adds_nothing_to_the_old_paper_ledger(self):
        props = load('props_old_models', 'run-tennis-props-daily.py')
        for selections_only, expected in ((True, []), (False, ['tennis-props-settle-shadow.py', 'tennis-props-model-report.py'])):
            calls = []
            with self.subTest(selections_only=selections_only), patch.object(props, 'mark_pipeline_blocked'), patch.object(props, 'ensure_props_board'), \
                    patch.object(props, 'verified_empty', return_value=False), patch.object(props, 'select_market_file', return_value=Path('lines.csv')), \
                    patch.object(props, 'run_comparison', return_value=True), patch.object(props, 'write_pipeline_health', return_value=0) as health, \
                    patch.object(props, 'run', side_effect=lambda cmd, *a, **k: calls.append(Path(cmd[1]).name) or 0):
                self.assertEqual(props.run_monitor_only('2027-01-05', selections_only=selections_only), 0)
            self.assertEqual(calls, expected)
            health.assert_called_once()

    def test_the_price_capture_keeps_its_columns_and_feeds_no_surface_record(self):
        source = text('tennis-props-scrape-bet365.py')
        self.assertNotIn('df-surface-forward', source)
        self.assertNotIn('import observe', source)
        self.assertIn('OUTPUT_FIELDS + ["df_pair_evidence"]', source)      # the saved price file keeps its shape for the 2027 model
        self.assertIn('tennis_breakpoint_forward', source)

    def test_astra_volume_captures_nothing(self):
        """The locked pricing script calls it, so it is switched off at its own door."""
        import tennis_context_forward as volume
        with tempfile.TemporaryDirectory() as tmp:
            answer = volume.capture_current(Path(tmp), [{'tour_id': 1}])
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertIn('RETIRED on 30 Dec 2026', answer)
        self.assertIn('from tennis_context_forward import capture_current', text('oncourt-compute-fair-odds.py'))

    def test_challenger_qualifying_is_not_compared_or_priced(self):
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1', 'pinnacle-close-capture.ps1', 'run-fair-odds-refresh.py'):
            self.assertNotIn('challenger_qualifying', text(name), name)
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1'):
            self.assertIn('tennis_elo_native_source.py', text(name), name)     # the player-coverage check still reads it

    def test_the_closing_price_job_only_reads_pinnacle(self):
        source = text('pinnacle-close-capture.ps1')
        self.assertIn('pinnacle-capture-history.py', source)
        for part in ('bet365', 'shadow-tracker', 'movement'):
            self.assertNotIn(part, source.lower())

    def test_the_price_capture_hands_nothing_to_sisal(self):
        self.assertNotIn('sisal_capture_handoff', text('tennis-props-scrape-bet365.py'))

    def test_opponent_return_and_the_scout_take_no_new_matches(self):
        source = text('pinnacle-capture-history.py')
        self.assertNotIn('tennis_opponent_return_forward', source)
        self.assertNotIn('tennis_hardcourt_scout', source)
        self.assertIn('tennis_masters_handicap_paper', source)
        import tennis_masters_handicap_paper as masters           # imports from the two locked scripts, which stay in place
        self.assertTrue(callable(masters.solve))

    def test_match_shape_is_not_captured_synced_or_refreshed(self):
        for name in ('tennis-props-scrape-bet365.py', 'oncourt-settle-nightly.ps1', 'tennis-evidence-snapshot.py'):
            self.assertIsNone(re.search(r'match[-_]shape', text(name), re.I), name)
        sync = text('sync-tennis-props-hosted-captures.py')
        self.assertEqual(len(re.findall(r'sync_match_shape_quotes\(', sync)), 1)      # the definition only: the hosted check still tests it

    def test_the_hard_masters_study_still_settles(self):
        nightly = text('oncourt-settle-nightly.ps1')
        self.assertIn('--refresh-report handicap-studies', nightly)
        snapshot = load('snapshot_old_models', 'tennis-evidence-snapshot.py')
        import tennis_masters_handicap_paper as masters
        with patch.object(masters, 'automatic') as a:
            snapshot.refresh_saved_report('handicap-studies')
        a.assert_called_once_with(snapshot.ROOT, capture_prices=False)
        self.assertNotIn('opponent_return_settlement', text('tennis-evidence-snapshot.py') + text('tennis-settle-model-evidence.py'))
        self.assertIn('masters_paper(Path(__file__).resolve().parents[1], capture_prices=True)', text('pinnacle-capture-history.py'))

    def test_an_old_failure_of_a_stopped_step_does_not_stay_on_the_list(self):
        import tennis_step_scope as scope
        for step in (('strict-policy-report.py', 'grass_bo3 append'), ('strict-policy-report.py', 'clay_bo3 append'),
                     ('tennis_ace_compass.py', 'Ace Compass native-fixture paper capture'), ('tennis_most_df.py', 'Capture and settle Most DF paper observations (no alerts)'),
                     ('tennis-model-market-gap-audit.py', '4b/6 Extreme model/market gap audit (research only)'), ('tennis-daily-signal-digest.py', 'v4 daily evidence summary'),
                     ('tennis-daily-signal-digest.py', 'v4 fresh paper selections'), ('tennis-daily-signal-digest.py', 'nightly v4 paper selection alerts'),
                     ('tennis-props-v3-live.py', 'tennis-props-v3-live.py'), ('tennis_sisal_5050.py', 'Capture and settle Sisal 50/50 paper evidence (no alerts)'),
                     ('tennis-props-aces-over-v4.py', 'Register and score ATP ace-over v4 challenger'), ('tennis_most_aces_current.py', 'Refresh current Most Aces comparison'),
                     ('tennis-props-rate-trend-prospective.py', 'Freeze and settle paired rate-trend prospective research'), ('tennis-props-shadow-tracker.py', 'Append service-break paper signals'),
                     ('tennis-props-shadow-tracker.py', 'shadow_registration'), ('challenger_qualifying_source.py', 'Challenger qualifying source comparison'),
                     ('challenger_qualifying_source.py', 'Challenger qualifying paired prices')):
            self.assertEqual(scope.RETIRED_STEPS.get(step), '2026-12-30', step)


class Telegram(unittest.TestCase):
    def test_the_digest_sends_nothing(self):
        """Every tennis pick it used to send came from a stopped model. The sender stays for a later model."""
        digest = load('digest_old_models', 'tennis-daily-signal-digest.py')
        day = datetime.now(timezone.utc).date().isoformat()
        soon = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'shadow').mkdir()
            (folder / f'comparison-{day}.csv').write_text(
                'date,player,opponent,market,line,over_odds,capture_ts,match_start_utc,recommended_side,bettable\n'
                f'{day},Jan Novak,Pedro Dias,aces,4.5,2.1,{datetime.now(timezone.utc).isoformat()},{soon},OVER,true\n', encoding='utf-8')
            with patch.object(digest, 'PROPS', folder, create=True), patch.object(digest, 'dispatch') as sent:
                with patch.object(sys, 'argv', ['digest', '--date', day, '--new-only', '--state', str(folder / 'state.json'), '--report', str(folder / 'report.txt'),
                                                '--receipt', str(folder / 'receipt.json')]):
                    self.assertEqual(digest.main(), 0)
            sent.assert_not_called()
            self.assertEqual(json.loads((folder / 'receipt.json').read_text())['status'], 'checked_no_new')   # the refresh button still gets its answer

    def test_no_stopped_model_is_left_in_the_sender(self):
        source = text('tennis-daily-signal-digest.py')
        for part in ('strict-signals', 'PROVISIONAL', 'most_df', 'most_aces', 'v4', 'ACES/DF'):
            self.assertNotIn(part, source)
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1'):
            self.assertNotIn('paper-signals', text(name), name)

    def test_a_quiet_sender_is_not_a_stale_input(self):
        """It runs only when there is a message, so silence must not raise a freshness alert."""
        import tennis_input_freshness as f
        self.assertNotIn('signal_digest', [h.id for h in f.HOSTED])


class Pages(unittest.TestCase):
    STOPPED = ('volume_200', 'challenger', 'spread_v1', 'provisional_hard', 'provisional_expansion', 'grass_bo3', 'clay_bo3', 'tennis_hardcourt_scout', 'scout-baseline',
               'scout-fable', 'tennis_indoor_paper', 'tennis_indoor_expansion', 'most-df', 'ace-compass-candidate', 'ace-compass-dispersion-all-control', 'first-return')

    def test_freshness_no_longer_asks_for_match_shape(self):
        import tennis_input_freshness as f
        self.assertNotIn('match_shape_capture', [i.id for i in f.INPUTS])
        self.assertFalse(any('Match Shape' in i.tools for i in f.INPUTS))

    def test_the_review_list_says_retired(self):
        watch = json.loads((ROOT / 'config/model-review-watchlist.json').read_text(encoding='utf-8'))
        rows = {r['id']: r for part in ('families', 'candidates') for r in watch[part]}
        for key in ('tennis_gaps', 'ace_compass', 'match_shape', 'tennis_indoor_paper', 'tennis_indoor_expansion', 'hardcourt_scout', 'match_shape_j1_exploratory_v1', 'tennis_aces_df', 'tennis_props', 'sisal_5050',
                    'tennis_breaks', 'astra_aces_df', 'astra_volume_context_v1'):
            self.assertEqual((rows[key].get('status'), rows[key].get('retired_on')), ('RETIRED', '2026-12-30'), key)
        for key in ('tennis_ml', 'tennis_breakpoint_c'):
            self.assertNotIn('status', rows[key], key)       # still running
        self.assertIn('150 bets', rows['tennis_breakpoint_c']['decision'])
        self.assertIn('June 2027', rows['tennis_breakpoint_c']['decision'])

    def test_the_weekly_report_leaves_them_out(self):
        source = text('weekly-research-report.py')
        for part in ('ace_compass_text', 'indoor_text', 'expansion_text', 'match_shape_text', 'most_df_text', 'hardcourt_scout_text', 'Provisional Hard', 'Challenger ML',
                     'sisal_5050_text', 'elo_rebuild_text', 'opponent_return_text', 'most_aces_reference_text', 'most_aces_single_text', 'venue ace', 'Venue ace', 'Aces v4'):
            self.assertNotIn(part, source)
        for line in ('rate_trend_text(payload)', 'context_forward_text(payload)', 'df_surface_weekly', 'lines.append(payload["challenger_qualifying_source_summary"])'):
            self.assertNotIn(line, source)
        for line in ('breakpoint_c_text(', 'masters_text('):
            self.assertIn(line, source)


if __name__ == '__main__':
    unittest.main()
