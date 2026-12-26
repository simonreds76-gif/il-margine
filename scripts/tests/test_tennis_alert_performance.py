import csv
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import tennis_alert_performance as module


class AlertPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'data/backtest').mkdir(parents=True)
        self.now = datetime(2026, 10, 1, 10, tzinfo=UTC)

    def csv(self, name, rows):
        with (self.root / 'data/backtest' / name).open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def report(self, **overrides):
        return dict(generated_utc='2026-10-01T09:00:00Z', scope='all_time', eval_period='clean', league_scope='combined', policy_mode='base', bet_type='ml', roi_pct='-5', pnl_units='-1', staked_units='20', settled='20', wins='8', losses='12', unsettled='2', as_of_date='2026-09-30', **overrides)

    def signal(self):
        return SimpleNamespace(section='PROVISIONAL HARD ML', labels=['HARD FLIP'],
            key=('2026-10-02', 'one', 'two', 'two', 'ml'), selection='Two ML @ 2.5 | 0.5u',
            performance_source={'anomaly_id': 'id1', 'selected_odds': '2.5', 'selected_side': 'P2', 'player1_id': '1', 'player2_id': '2', 'captured_at': '2026-10-01T09:00:00Z'})

    def settled(self, **overrides):
        return {**dict(anomaly_id='id1', selected_side='P2', player1_id='1', player2_id='2', bet_type='match', settlement_status='settled', bet_outcome='WIN', winner_id='2', loser_id='1', match_date='2026-10-02', selected_odds='9.9'), **overrides}

    def test_ml_never_borrows_positive_overall_or_handicap_roi(self):
        ml = self.report()
        self.csv('strict-policy-performance-weekly.csv', [ml, {**ml, 'bet_type': '', 'roi_pct': '25', 'pnl_units': '5'}, {**ml, 'bet_type': 'handicap', 'roi_pct': '30', 'pnl_units': '6'}])
        text = module.saved_report(self.root, 'STRICT', 'ml', self.now)
        self.assertIn('ROI -5.00%', text)
        self.assertIn('20 settled (8W/12L)', text)
        self.assertIn('Report cutoff 2026-09-30', text)

    def test_missing_exact_market_or_stale_report_is_unavailable(self):
        row = self.report()
        self.csv('strict-policy-performance-weekly.csv', [{**row, 'bet_type': ''}])
        self.assertIn('unavailable', module.saved_report(self.root, 'STRICT', 'ml', self.now))
        self.csv('strict-policy-performance-weekly.csv', [{**row, 'generated_utc': '2026-09-20T09:00:00Z'}])
        self.assertIn('needs refresh', module.saved_report(self.root, 'STRICT', 'ml', self.now))

    def test_inconsistent_return_totals_are_not_printed(self):
        self.csv('strict-policy-performance-weekly.csv', [{**self.report(), 'roi_pct': '99'}])
        self.assertIn('need review', module.saved_report(self.root, 'STRICT', 'ml', self.now))

    def test_no_historical_receipts_means_unavailable_not_zero_roi(self):
        text = module.provisional_text(self.root, 'provisional_hard', self.now)
        self.assertIn('no verified settled selections yet', text)
        self.assertNotIn('ROI +0', text)

    def test_frozen_price_deduplicates_repeated_alerts_and_ignores_other_side(self):
        signal = self.signal()
        first = module.retain_dispatch([signal], self.root, ['message'], now=self.now)
        signal.performance_source['selected_odds'] = '3.5'
        module.retain_dispatch([signal], self.root, ['repeat'], now=self.now.replace(hour=11))
        self.csv('tennis-model-market-gap-archive.csv', [self.settled(), self.settled(selected_side='P1', bet_outcome='LOSS')])
        result = module.provisional_record(self.root, 'provisional_hard', self.now.replace(day=3))
        self.assertEqual(result['registered'], 1)
        self.assertEqual(result['wins'], 1)
        self.assertEqual(result['stake'], .5)
        self.assertEqual(result['pnl'], .75)
        self.assertIn('delivery_unverified', json.loads(first.read_text())['relay_status'])

    def test_conflicting_dates_and_unverified_timing_do_not_enter_roi(self):
        module.retain_dispatch([self.signal()], self.root, ['message'], now=self.now)
        self.csv('tennis-model-market-gap-archive.csv', [self.settled(match_date='2026-10-03')])
        result = module.provisional_record(self.root, 'provisional_hard', self.now.replace(day=4))
        self.assertEqual(result['review'], 1)
        self.assertEqual(result['stake'], 0)
        other = self.signal()
        other.key = ('2026-10-01', 'one', 'two', 'two', 'ml')
        module.retain_dispatch([other], self.root, ['same day unknown start'], now=self.now)
        result = module.provisional_record(self.root, 'provisional_hard', self.now.replace(day=4))
        self.assertEqual(result['review'], 2)

    def test_unknown_prop_does_not_borrow_ml_evidence(self):
        signal = self.signal()
        signal.section = 'BET365 PROPS WATCHLIST'
        signal.labels = ['ACES/DF WATCH']
        module.attach_performance([signal], self.root, now=self.now)
        self.assertIn('No matching model selection record', signal.performance_text)

    def test_inconsistent_winner_is_quarantined(self):
        module.retain_dispatch([self.signal()], self.root, ['message'], now=self.now)
        self.csv('tennis-model-market-gap-archive.csv', [self.settled(winner_id='1', loser_id='2')])
        result = module.provisional_record(self.root, 'provisional_hard', self.now.replace(day=3))
        self.assertEqual(result['review'], 1)
        self.assertEqual(result['stake'], 0)

    def test_render_keeps_model_record_with_bet_and_within_telegram_limit(self):
        spec = importlib.util.spec_from_file_location('digest_performance_test', SCRIPTS / 'tennis-daily-signal-digest.py')
        digest = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = digest
        spec.loader.exec_module(digest)
        signals = [digest.Signal('CORE', 0, ['STRICT'], f'Fixture {i}', 'Player ML @2.5', 10, key=('2026-10-02','one','two','one','ml'), performance_text='Strict ML record: ROI -5.00% | 20 settled (8W/12L)') for i in range(45)]
        messages = digest.render_messages('2026-10-01', signals, [])
        self.assertTrue(all(len(text) <= digest.TELEGRAM_LIMIT for text in messages))
        self.assertEqual(sum(text.count('Strict ML record:') for text in messages), 45)


if __name__ == '__main__':
    unittest.main()
