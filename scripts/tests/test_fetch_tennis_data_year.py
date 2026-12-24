"""The weekly Tennis-Data fetch follows the calendar: no fixed year, and January copes with a new file that is not out yet."""
import importlib.util
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from openpyxl import Workbook, load_workbook

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('fetch_tennis_data_atp', SCRIPTS / 'fetch-tennis-data-atp.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
sys.path.insert(0, str(SCRIPTS))
import tennis_input_freshness as freshness  # noqa: E402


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


class PayloadTest(unittest.TestCase):
    """A site can answer a missing season with an ordinary web page instead of an error."""

    def fetch(self, body):
        class Answer:
            ok, status_code, content, url = True, 200, body, 'https://example.invalid/2027/2027.xlsx'
        with mock.patch.object(m, 'find_candidate_urls', return_value=[Answer.url]), mock.patch.object(m.requests, 'get', return_value=Answer()):
            return m.download_season_file(2027)

    def test_a_web_page_under_the_workbook_address_is_not_a_season_file(self):
        with self.assertRaisesRegex(RuntimeError, 'not an Excel workbook'):
            self.fetch(b'<!DOCTYPE html><html>Page not found</html>')

    def test_a_real_workbook_is_accepted(self):
        self.assertEqual(self.fetch(b'PK\x03\x04rest')[1], '.xlsx')


class NewSeasonFileTest(unittest.TestCase):
    """The source stopped Pinnacle prices on 13 Jan 2026, so a later season's file has none."""

    def workbook(self, folder, header, rows):
        book = Workbook()
        sheet = book.active
        sheet.append(header)
        for row in rows:
            sheet.append(row)
        path = Path(folder) / 'atp-2027.xlsx'
        book.save(path)
        return path

    def test_a_file_without_pinnacle_columns_is_still_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.workbook(folder, ['Date', 'Comment', 'B365W', 'B365L'],
                                 [[datetime(2027, 1, 4), 'Completed', 1.5, 2.6], [datetime(2027, 1, 5), 'Retired', 1.2, 4.5]])
            stats = m.inspect_xlsx(path)
        self.assertEqual((stats['total_rows'], stats['completed_rows'], stats['completed_with_pinnacle_rows']), (2, 1, 0))
        self.assertEqual((stats['all_dates_max'], stats['ps_dates_max']), ('2027-01-05', None))

    def test_the_workbook_is_closed_so_windows_can_delete_a_dry_run_copy(self):
        for header, refused in ((['Date', 'Comment'], False), (['Comment'], True)):
            with tempfile.TemporaryDirectory() as folder:
                path = self.workbook(folder, header, [])
                opened = []
                def load(*args, **kwargs):
                    book = load_workbook(*args, **kwargs)
                    opened.append(mock.patch.object(book, 'close', wraps=book.close).start())
                    return book
                with mock.patch.object(m, 'load_workbook', side_effect=load):
                    if refused:
                        self.assertRaises(RuntimeError, m.inspect_xlsx, path)
                    else:
                        m.inspect_xlsx(path)
                self.assertEqual([close.call_count for close in opened], [1])

    def test_a_file_without_a_date_column_is_still_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.workbook(folder, ['Comment', 'PSW', 'PSL'], [['Completed', 1.5, 2.6]])
            with self.assertRaisesRegex(RuntimeError, 'Date'):
                m.inspect_xlsx(path)


class FreshnessRowTest(unittest.TestCase):
    def state(self, results, closes):
        item = next(i for i in freshness.INPUTS if i.id == 'tennis_data_closes')
        with tempfile.TemporaryDirectory() as root:
            report = Path(root) / item.path
            report.parent.mkdir(parents=True)
            report.write_text(f'All-date range: 2026-12-29 -> {results}\nPSW/PSL date range: {closes}\n', encoding='utf-8')
            return freshness.check_input(Path(root), item, datetime.now(timezone.utc))

    def test_a_new_season_with_no_pinnacle_prices_is_not_a_gap(self):
        row = self.state('2027-01-10', 'None -> None')
        self.assertEqual(row['state'], freshness.GOOD)
        self.assertIn('stopped at source', row['detail'])

    def test_missing_pinnacle_prices_before_the_stop_is_still_a_gap(self):
        self.assertEqual(self.state('2025-06-01', 'None -> None')['state'], 'GAP')

    def test_this_season_reads_as_before(self):
        row = self.state('2026-11-20', '2025-12-29 -> 2026-01-13')
        self.assertEqual(row['state'], freshness.GOOD)
        self.assertIn('stopped at source', row['detail'])


class WeeklyJobTest(unittest.TestCase):
    def test_the_weekly_job_does_not_fix_the_year(self):
        text = (SCRIPTS / 'oncourt-weekly.ps1').read_text(encoding='utf-8-sig')
        line = next(l for l in text.splitlines() if 'fetch-tennis-data-atp.py' in l)
        self.assertNotIn('--year', line)
        self.assertNotRegex(line, r'20\d\d')


if __name__ == '__main__':
    unittest.main()
