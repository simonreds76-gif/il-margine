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

    def test_the_strict_lane_and_the_slam_record_still_run(self):
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1'):
            source = text(name)
            self.assertRegex(source, r'strict-policy-report\.py.{0,12}--append.{0,8}--compare-overlay')
            self.assertIn('--signal-profile slam_bo5', source)

    def test_open_bets_of_the_stopped_lanes_still_settle(self):
        nightly = text('oncourt-settle-nightly.ps1')
        for part in ('strict-signals-archive.csv', 'spreadv1-archive.csv', 'challenger-ml-v2-archive.csv', 'clay_bo3-archive.csv', 'grass_bo3-archive.csv',
                     'tennis-model-market-gap-archive.csv', '"volume_200"'):
            self.assertIn(part, nightly)

    def test_no_new_provisional_picks(self):
        self.assertNotIn('market-gap-audit', text('run-daily-odds.py'))

    def test_the_props_run_leaves_out_ace_compass_and_most_double_faults(self):
        source = text('run-tennis-props-daily.py')
        for part in ('tennis_ace_compass', 'tennis_most_df'):
            self.assertNotIn(part, source)
        for part in ('tennis_sisal_5050.py', 'tennis_v4_current_capture.py', 'run_most_aces_shadow', 'tennis-props-rate-trend-prospective.py'):
            self.assertIn(part, source)

    def test_match_shape_is_not_captured_synced_or_refreshed(self):
        for name in ('tennis-props-scrape-bet365.py', 'oncourt-settle-nightly.ps1', 'tennis-evidence-snapshot.py'):
            self.assertIsNone(re.search(r'match[-_]shape', text(name), re.I), name)
        sync = text('sync-tennis-props-hosted-captures.py')
        self.assertEqual(len(re.findall(r'sync_match_shape_quotes\(', sync)), 1)      # the definition only: the hosted check still tests it

    def test_the_hard_masters_and_opponent_return_studies_still_settle(self):
        nightly = text('oncourt-settle-nightly.ps1')
        self.assertIn('--refresh-report handicap-studies', nightly)
        snapshot = load('snapshot_old_models', 'tennis-evidence-snapshot.py')
        import tennis_masters_handicap_paper as masters
        import tennis_opponent_return_settlement_review as opponent
        with patch.object(masters, 'automatic') as a, patch.object(opponent, 'settle_and_review') as b:
            snapshot.refresh_saved_report('handicap-studies')
        a.assert_called_once_with(snapshot.ROOT, capture_prices=False)
        b.assert_called_once_with(snapshot.ROOT)
        self.assertIn('masters_paper(Path(__file__).resolve().parents[1], capture_prices=True)', text('pinnacle-capture-history.py'))

    def test_an_old_failure_of_a_stopped_step_does_not_stay_on_the_list(self):
        import tennis_step_scope as scope
        for step in (('strict-policy-report.py', 'grass_bo3 append'), ('strict-policy-report.py', 'clay_bo3 append'),
                     ('tennis_ace_compass.py', 'Ace Compass native-fixture paper capture'), ('tennis_most_df.py', 'Capture and settle Most DF paper observations (no alerts)'),
                     ('tennis-model-market-gap-audit.py', '4b/6 Extreme model/market gap audit (research only)'), ('tennis-daily-signal-digest.py', 'v4 daily evidence summary')):
            self.assertEqual(scope.RETIRED_STEPS.get(step), '2026-12-30', step)


class Telegram(unittest.TestCase):
    def test_no_old_lane_reaches_the_digest(self):
        digest = load('digest_old_models', 'tennis-daily-signal-digest.py')
        day = datetime.now(timezone.utc).date().isoformat()
        head = 'date,time_utc,match_date,player1,player2,surface,series,confidence,side,value_pct,our_odds1,our_odds2,pin_odds1,pin_odds2,settlement_status,bet_type,stake_units\n'
        row = f'{day},08:00:00,{day},Jan Novak,Pedro Dias,Hard,Masters 1000,high,P1,18,1.7,2.4,2.1,1.8,,match,1\n'
        gap = ('date,match_date,player1,player2,selected_player,selected_side,selected_odds,replacement_cohorts,replacement_forward_eligible,value_pct,settlement_status\n'
               f'{day},{day},Jan Novak,Pedro Dias,Jan Novak,P1,2.1,strict_gap_10_20_same_side,1,12,\n')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for tag in ('', '-volume200', '-spreadv1', '-grass_bo3', '-clay_bo3', '-cpi_speed', '-challenger-ml-v2'):
                (folder / f'strict-signals{tag}-live.csv').write_text(head + row, encoding='utf-8')
            (folder / 'tennis-model-market-gap-live.csv').write_text(gap, encoding='utf-8')
            marker = digest.Signal(section='ACES', priority=45, labels=['ACES/DF TOTALS PAPER'], match='a vs b', selection='x', edge_pct=5.0, key=(day, 'a', 'b', 'x'))
            swaps = {'BACKTEST': folder, 'DEFAULT_GAP_LIVE': folder / 'tennis-model-market-gap-live.csv'}
            swaps['LANES'] = tuple(digest.Lane(l.label, folder / l.path.name, l.section, l.priority) for l in getattr(digest, 'LANES', ()))
            with patch.multiple(digest, **{k: v for k, v in swaps.items() if hasattr(digest, k)}), patch.object(digest, 'props_signals', return_value=[marker]), \
                 patch.object(digest, 'most_aces_signals', return_value=[]):
                signals, _ = digest.collect_signals(day)
        self.assertEqual([s.match for s in signals], ['a vs b'])       # the aces and double faults paper rows still go out

    def test_the_digest_no_longer_calls_them_bets(self):
        source = text('tennis-daily-signal-digest.py')
        for part in ('strict-signals', 'PROVISIONAL', 'APPROVED MASTERS FLIP', 'most_df', 'MOST DF', 'betting lanes'):
            self.assertNotIn(part, source)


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
        for key in ('tennis_gaps', 'ace_compass', 'match_shape', 'tennis_indoor_paper', 'tennis_indoor_expansion', 'hardcourt_scout', 'match_shape_j1_exploratory_v1'):
            self.assertEqual((rows[key].get('status'), rows[key].get('retired_on')), ('RETIRED', '2026-12-30'), key)
        self.assertNotIn('status', rows['tennis_ml'])       # the strict baseline stays under review

    def test_the_weekly_report_leaves_them_out(self):
        source = text('weekly-research-report.py')
        for part in ('ace_compass_text', 'indoor_text', 'expansion_text', 'match_shape_text', 'most_df_text', 'hardcourt_scout_text', 'Provisional Hard', 'Challenger ML'):
            self.assertNotIn(part, source)


if __name__ == '__main__':
    unittest.main()
