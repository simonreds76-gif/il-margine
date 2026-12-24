"""The weekly Tennis-Data fetch follows the calendar: no fixed year, and January copes with a new file that is not out yet."""
import importlib.util
import unittest
from datetime import date
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('fetch_tennis_data_atp', SCRIPTS / 'fetch-tennis-data-atp.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class SeasonChoiceTest(unittest.TestCase):
    def test_no_year_asked_means_this_year(self):
        self.assertEqual(m.seasons_to_try(date(2027, 6, 6)), [2027])

    def test_in_january_last_year_is_the_fallback(self):
        self.assertEqual(m.seasons_to_try(date(2027, 1, 3)), [2027, 2026])

    def test_a_year_asked_for_by_hand_is_the_only_one_tried(self):
        self.assertEqual(m.seasons_to_try(date(2027, 1, 3), 2025), [2025])

    def test_january_uses_last_year_when_the_new_file_is_not_out(self):
        def download(year):
            if year == 2027:
                raise RuntimeError('No usable tennis-data season file found.')
            return b'data', '.xlsx', f'source-{year}'
        self.assertEqual(m.first_available([2027, 2026], download), (2026, b'data', '.xlsx', 'source-2026'))

    def test_new_file_wins_as_soon_as_it_is_out(self):
        self.assertEqual(m.first_available([2027, 2026], lambda year: (b'data', '.xlsx', f'source-{year}'))[0], 2027)

    def test_nothing_available_is_an_error_not_a_quiet_pass(self):
        def download(year):
            raise RuntimeError(f'nothing for {year}')
        with self.assertRaisesRegex(RuntimeError, 'nothing for 2027'):
            m.first_available([2027], download)


class WeeklyJobTest(unittest.TestCase):
    def test_the_weekly_job_does_not_fix_the_year(self):
        text = (SCRIPTS / 'oncourt-weekly.ps1').read_text(encoding='utf-8-sig')
        line = next(l for l in text.splitlines() if 'fetch-tennis-data-atp.py' in l)
        self.assertNotIn('--year', line)
        self.assertNotRegex(line, r'20\d\d')


if __name__ == '__main__':
    unittest.main()
