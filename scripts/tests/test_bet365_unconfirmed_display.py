"""Unconfirmed Bet365 keeper prices reach the GK Fable alert; MoviOdds failures reach the ops alert."""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FABLE = load('gk-saves-fable-shadow')
OPS = load('ops-alert-check')


def signal(**extra):
    return {'kickoff_utc': '2026-12-13T14:00:00Z', 'match': 'Arsenal v Bournemouth', 'selection': 'Djordje Petrovic over 3.5',
            'book_odds': '1.80', 'bookmaker': 'Grosvenor', 'model_mean': '4.4', 'model_fair_odds': '1.55', 'edge': '0.16',
            'event_id': 'E1', 'goalkeeper': 'Djordje Petrovic', 'line': '3.5', **extra}


class FableAlert(unittest.TestCase):
    now = datetime(2026, 12, 13, 12, 30, tzinfo=timezone.utc)

    def held(self, **extra):
        return {'event_id': 'E1', 'player': 'Djordje Petrović', 'line': '3.5', 'side': 'over', 'odds_decimal': '1.7273',
                'captured_at': '2026-12-13T12:20:00Z', 'kickoff_at': '2026-12-13T14:00:00Z', **extra}

    def test_matching_fresh_unconfirmed_price_is_attached_and_shown(self):
        rows = FABLE.with_unconfirmed_bet365([signal()], [self.held()], self.now)
        self.assertEqual(rows[0]['bet365_unconfirmed_odds'], 1.7273)
        text = FABLE.signal_text(rows[0], 'GK Saves Fable 5.2')
        self.assertIn('Bet365 1.73 (read 12:20 UK) on the MoviOdds feed, not confirmed: check bet365.com before betting', text)

    def test_other_line_keeper_match_or_old_price_is_not_attached(self):
        for change in ({'line': '4.5'}, {'player': 'David Raya'}, {'event_id': 'E2'}, {'captured_at': '2026-12-12T23:30:00Z'}):
            rows = FABLE.with_unconfirmed_bet365([signal()], [self.held(**change)], self.now)
            self.assertNotIn('bet365_unconfirmed_odds', rows[0])
            self.assertNotIn('MoviOdds', FABLE.signal_text(rows[0], 'GK Saves Fable 5.2'))

    def test_latest_of_several_reads_wins(self):
        rows = FABLE.with_unconfirmed_bet365([signal()], [self.held(), self.held(odds_decimal='1.8', captured_at='2026-12-13T12:25:00Z')], self.now)
        self.assertEqual(rows[0]['bet365_unconfirmed_odds'], 1.8)


class OpsAlert(unittest.TestCase):
    now = datetime(2026, 12, 12, 10, 15, tzinfo=timezone.utc)

    def alerts(self, source, generated=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'status.json'
            path.write_text(json.dumps({'generated_at': (generated or self.now-timedelta(minutes=30)).isoformat(),
                                        'moviodds_source': source}))
            return OPS.load_moviodds_source_alerts(path, now=self.now)

    def failing(self, since):
        return {'status': 'SOURCE_FAILED', 'errors': ['MOVIODDS_KEY_REJECTED'], 'failing_since': since.isoformat()}

    def test_new_failure_is_reported_once_then_daily(self):
        first = self.alerts(self.failing(self.now-timedelta(minutes=40)))
        self.assertEqual(len(first), 1)
        self.assertIn('MoviOdds Bet365 feed failing since 12 Dec 09:35 UK', first[0])
        self.assertIn('MOVIODDS_KEY_REJECTED', first[0])
        self.assertEqual(self.alerts(self.failing(self.now-timedelta(hours=5))), [])
        self.assertEqual(len(self.alerts(self.failing(self.now-timedelta(hours=24, minutes=20)))), 1)

    def test_working_or_old_status_is_quiet(self):
        self.assertEqual(self.alerts({'status': 'OK', 'route': 'per_match'}), [])
        self.assertEqual(self.alerts(self.failing(self.now-timedelta(minutes=10)), generated=self.now-timedelta(hours=8)), [])

    def test_missing_file_is_quiet(self):
        self.assertEqual(OPS.load_moviodds_source_alerts(Path('/nonexistent.json'), now=self.now), [])


class FailingSince(unittest.TestCase):
    def test_failure_start_is_kept_until_the_feed_recovers(self):
        capture = load('goalkeeper-saves-capture')
        t0 = '2026-12-12T08:00:00Z'
        self.assertEqual(capture.failing_since({'status': 'SOURCE_FAILED'}, {}, t0), t0)
        self.assertEqual(capture.failing_since({'status': 'SOURCE_FAILED'},
                                               {'moviodds_source': {'status': 'SOURCE_FAILED', 'failing_since': '2026-12-11T20:00:00Z'}},
                                               t0), '2026-12-11T20:00:00Z')
        self.assertIsNone(capture.failing_since({'status': 'OK'}, {'moviodds_source': {'failing_since': t0}}, t0))


if __name__ == '__main__':
    unittest.main()


class SettlementReview(unittest.TestCase):
    def alerts(self, payload, now):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'settle.json'
            path.write_text(json.dumps(payload))
            return OPS.load_settlement_review_alerts(path, now=now)

    def test_stuck_tickets_are_reported_once_a_day_at_nine(self):
        payload = {'generated_at': '2026-12-11T08:20:00+00:00', 'needs_review': 5,
                   'reason_counts': {'exact fixture or revised kickoff needs verification': 5}}
        morning = self.alerts(payload, datetime(2026, 12, 11, 9, 15, tzinfo=timezone.utc))
        self.assertEqual(len(morning), 1)
        self.assertIn('GK saves v1: 5 ticket(s) waiting for settlement', morning[0])
        self.assertIn('exact fixture or revised kickoff needs verification (5)', morning[0])
        self.assertEqual(self.alerts(payload, datetime(2026, 12, 11, 10, 15, tzinfo=timezone.utc)), [])

    def test_nothing_waiting_or_old_status_is_quiet(self):
        nine = datetime(2026, 12, 11, 9, 15, tzinfo=timezone.utc)
        self.assertEqual(self.alerts({'generated_at': '2026-12-11T08:20:00+00:00', 'needs_review': 0}, nine), [])
        self.assertEqual(self.alerts({'generated_at': '2026-12-09T08:20:00+00:00', 'needs_review': 3}, nine), [])
