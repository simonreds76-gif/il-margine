import csv, json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_elo_fresh as fresh

NOW = datetime(2026, 12, 15, 10, 30, tzinfo=timezone.utc)
CANDIDATE = {'version': 'elo-rebuild-v1-20261029', 'as_of_exclusive': '2026-12-15', 'latest_available_result': '2026-12-14',
             'history_matches': 1234, 'rating_hash': 'abc', 'build_mode': 'incremental',
             'ratings': [{'player_id': 7, 'surface': 'Overall', 'elo': 1712.25, 'match_count': 40, 'latest_result': '2026-12-14'},
                         {'player_id': 7, 'surface': 'Hard', 'elo': 1690.0, 'match_count': 25, 'latest_result': '2026-12-14'}]}


class FreshElo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_ok(self):
        with patch.object(fresh, 'rebuild', return_value=(CANDIDATE, [])) as call:
            status = fresh.refresh(self.root, NOW)
        return status, call

    def test_writes_ratings_and_status_in_its_own_folder(self):
        status, call = self.run_ok()
        out = self.root / 'data/tennis-elo-fresh'
        self.assertEqual(call.call_args.args[1], out)
        self.assertEqual(call.call_args.args[2], '2026-12-15')
        with (out / 'ratings.csv').open(encoding='utf-8') as h:
            rows = list(csv.DictReader(h))
        self.assertEqual(rows[0]['player_id'], '7')
        self.assertEqual(set(rows[0]), {'player_id', 'surface', 'elo', 'match_count', 'latest_result'})
        saved = json.loads((out / 'status.json').read_text(encoding='utf-8'))
        self.assertEqual(saved, status)
        self.assertEqual(saved['state'], 'CURRENT')
        self.assertIs(saved['live_writes'], False)
        self.assertEqual(saved['latest_available_result'], '2026-12-14')
        self.assertEqual(saved['rating_rows'], 2)

    def test_never_touches_the_frozen_research_lane(self):
        self.run_ok()
        self.assertFalse((self.root / 'data/tennis-elo-rebuild').exists())

    def test_only_results_before_today_enter(self):
        _, call = self.run_ok()
        self.assertEqual(call.call_args.args[2], NOW.date().isoformat())

    def test_failure_is_recorded_and_raised(self):
        with patch.object(fresh, 'rebuild', side_effect=ValueError('Source changed during rebuild')):
            with self.assertRaises(ValueError):
                fresh.refresh(self.root, NOW)
        saved = json.loads((self.root / 'data/tennis-elo-fresh/status.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['state'], 'FAILED')
        self.assertEqual(saved['error_type'], 'ValueError')
        self.assertIs(saved['live_writes'], False)

    def test_failure_keeps_last_good_ratings(self):
        self.run_ok()
        before = (self.root / 'data/tennis-elo-fresh/ratings.csv').read_bytes()
        with patch.object(fresh, 'rebuild', side_effect=ValueError('x')):
            with self.assertRaises(ValueError):
                fresh.refresh(self.root, NOW)
        self.assertEqual((self.root / 'data/tennis-elo-fresh/ratings.csv').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
