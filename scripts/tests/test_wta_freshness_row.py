"""The admin Monitor's freshness table has a row for the women's Return Atlas."""
import importlib.util
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('tennis_input_freshness', SCRIPTS / 'tennis_input_freshness.py')
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)

POINTER = 'src/data/wta-atlas-release.json'
NOW = datetime(2027, 1, 6, 13, 0, tzinfo=timezone.utc)


def row(releases):
    report = m.evaluate_hosted(None, {}, {}, now=NOW, releases=releases)
    return next(r for r in report['inputs'] if r['id'] == 'wta_atlas')


class WomensFreshnessRowTest(unittest.TestCase):
    def test_checked_today_is_current(self):
        found = row({POINTER: {'checkedAt': '2027-01-06'}})
        self.assertEqual((found['state'], found['label']), ('CURRENT', 'Return Atlas (WTA)'))

    def test_not_checked_for_three_days_is_late(self):
        self.assertEqual(row({POINTER: {'checkedAt': '2027-01-03'}})['state'], 'STALE')

    def test_bet365_recordings_that_stop_arriving_are_late_even_when_the_pages_are_checked(self):
        for last in (None, '2027-01-03T20:15:00+00:00'):
            found = row({POINTER: {'checkedAt': '2027-01-06', 'bet365RecordedTo': last}})
            self.assertEqual(found['state'], 'STALE')
            self.assertIn('Bet365', found['detail'])

    def test_recordings_up_to_last_night_are_fine_and_an_older_pointer_is_not_judged(self):
        self.assertEqual(row({POINTER: {'checkedAt': '2027-01-06', 'bet365RecordedTo': '2027-01-05T20:15:00+00:00'}})['state'], 'CURRENT')
        self.assertEqual(row({POINTER: {'checkedAt': '2027-01-06'}})['state'], 'CURRENT')

    def test_unread_pointer_is_missing_not_assumed_fine(self):
        self.assertEqual(row({})['state'], 'MISSING')

    def test_the_row_waits_for_the_morning_run_like_the_mens(self):
        self.assertIn('wta_atlas', m.MORNING_RUN_ROWS)
        self.assertIn(POINTER, m.PUBLIC_FILES)

    def test_womens_season_does_not_pause_with_the_atp_off_season(self):
        entry = next(item for item in m.PUBLIC if item[0] == 'wta_atlas')
        self.assertFalse(entry[5])


if __name__ == '__main__':
    unittest.main()
