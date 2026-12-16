"""Regression tests for closing indexing and source freshness."""
import copy
from pathlib import Path
import sys
import types
import unittest
import tempfile
from datetime import datetime, timezone
from unittest.mock import patch
SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
def load(name, filename):
    path = SCRIPTS / filename
    module = types.ModuleType(name)
    module.__file__ = str(path)
    sys.modules[name] = module
    exec(compile(path.read_text(encoding='utf-8-sig'), str(path), 'exec'), module.__dict__)
    return module
new = load('v4_indexed_test', 'tennis-props-aces-over-v4.py')
health = load('source_health_test', 'tennis-props-pipeline-health.py')
class ClosingTests(unittest.TestCase):
    def test_registration_rejects_stale_future_and_started_captures(self):
        now = datetime(2026, 9, 29, 17, tzinfo=timezone.utc)
        row, _ = self.fixture()
        for capture, expected in [('2026-09-29T10:00:00Z', 'CAPTURE_STALE'),
                                  ('2026-09-29T17:01:00Z', 'CAPTURE_IN_FUTURE'),
                                  ('2026-09-29T12:00:00Z', None)]:
            self.assertEqual(new.registration_problem(dict(row=row, capture=capture), now), expected)
        row['match_start_utc'] = now.isoformat()
        self.assertEqual(new.registration_problem(dict(row=row, capture='2026-09-29T12:00:00Z'), now), 'MATCH_STARTED')

    def fixture(self):
        row = dict(event_id='123', bookmaker='Bet365', player='Player One', market='aces',
                   line='4.5', capture_ts='2026-09-29T10:00:00Z',
                   match_start_utc='2026-09-29T18:00:00Z', selected_odds='1.5',
                   p_over_market='.5', alpha_ladder='.35')
        prices = [(2.5, 1.10), (4.5, 1.36), (9.5, 3.4), (14.5, 11), (19.5, 26)]
        history = [dict(row, line=str(line), over_odds=str(odds), capture_ts=stamp)
                   for stamp in ['2026-09-29T09:00:00Z', '2026-09-29T12:00:00Z',
                                 '2026-09-29T17:00:00Z', '2026-09-29T19:00:00Z']
                   for line, odds in prices]
        return row, history

    def test_old_and_indexed_closing_agree_and_ignore_post_start(self):
        row, history = self.fixture()
        before, after = copy.deepcopy(row), copy.deepcopy(row)
        self.assertTrue(new.update_closing(after, new.ClosingHistory(history)))
        self.assertEqual(after['closing_odds'], '1.360')
        self.assertEqual(after['closing_snapshot_count'], '2')
        self.assertEqual(after['closing_ts_utc'], '2026-09-29T17:00:00+00:00')

    def test_bookmaker_isolation_and_fit_reuse(self):
        row, history = self.fixture()
        expected = dict(row)
        new.update_closing(expected, new.ClosingHistory(history))
        foreign = [dict(item, bookmaker='OtherBook', over_odds='1.01') for item in history]
        index = new.ClosingHistory(history + foreign)
        with patch.object(new, 'fit_market_ladder', wraps=new.fit_market_ladder) as fit:
            actual = dict(row)
            new.update_closing(actual, index)
            new.update_closing(actual, index)
            self.assertEqual(fit.call_count, 2)
        self.assertEqual(expected, actual)

    def test_other_player_event_market_and_invalid_time_cannot_supply_close(self):
        row, history = self.fixture()
        foreign = []
        for override in [dict(player='Other Player'), dict(event_id='456'),
                         dict(market='double_faults'), dict(capture_ts='invalid')]:
            foreign.extend(dict(item, **override) for item in history)
        actual = dict(row)
        self.assertFalse(new.update_closing(actual, new.ClosingHistory(foreign)))
        self.assertEqual(actual, row)

class SourceHealthTests(unittest.TestCase):
    def test_missing_sources_and_recently_written_stale_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(health.baseline_source_health(root, '2026-09-30')['sources'][0]['state'], 'MISSING')
            for prefix in ['atp_matches', 'wta_matches', 'atp_matches_qual_chall']:
                (root/f'{prefix}_2026.csv').write_text('tourney_date\n20260525\ninvalid\n20261001\n')
            result = health.baseline_source_health(root, '2026-09-30')
            self.assertEqual(result['state'], 'BASELINE_SOURCE_NEEDS_REFRESH')
            self.assertEqual(result['sources'][0]['latest_tournament_date'], '2026-05-25')
            for path in root.glob('*.csv'):
                path.write_text('tourney_date\n20260928\n')
            self.assertEqual(health.baseline_source_health(root, '2026-09-30')['state'], 'CURRENT')


if __name__ == '__main__':
    unittest.main()
