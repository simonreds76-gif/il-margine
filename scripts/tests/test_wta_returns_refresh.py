"""Daily women's refresh as the PC publisher runs it: inside a real git release folder, on small files."""
import csv
import gzip
import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('wta_refresh', SCRIPTS / 'wta_returns_refresh.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

PLAYERS = [{'id': '10', 'name': 'Aryna Sabalenka', 'country': 'BLR'}, {'id': '11', 'name': 'Iga Swiatek', 'country': 'POL'},
           {'id': '12', 'name': 'Karolina Pliskova', 'country': 'CZE'}, {'id': '14', 'name': 'Coco Gauff', 'country': 'USA'}]
TOURS = [{'id': '1', 'name': 'Miami Open - Miami', 'court_id': '1', 'date': '2026-03-17', 'rank': '3', 'country': 'USA'}]
NOW = datetime(2026, 3, 25, 10, 30, tzinfo=timezone.utc)


def game(winner, loser, day, round_id='5'):
    return {'winner_id': winner, 'loser_id': loser, 'tour_id': '1', 'round_id': round_id, 'result': '6-4 6-4', 'date': day}


def price(mid, first, second, winner, day, close=('1.50', '2.70')):
    ids = {'Aryna Sabalenka': '900', 'Iga Swiatek': '901', 'Karolina Pliskova': '902', 'Coco Gauff': '904'}
    return {'match_id': mid, 'date': day + ' 18:00:00', 'tournoi': 'Miami Open - Miami', 'categorie': 'Masters', 'genre': 'wta', 'surface': 'dur',
            'tour': '5', 'joueur1': first, 'joueur1_id': ids[first], 'joueur2': second, 'joueur2_id': ids[second],
            'cote1_ouverture': '1.60', 'cote2_ouverture': '2.45', 'cote1_cloture': close[0], 'cote2_cloture': close[1],
            'vainqueur_id': ids[winner], 'score': '6-4 6-4'}


def workbook(rows):
    import openpyxl
    book = openpyxl.Workbook()
    sheet = book.active
    head = ['Date', 'Winner', 'Loser', 'Comment', 'W1', 'L1', 'W2', 'L2', 'W3', 'L3', 'B365W', 'B365L', 'PSW', 'PSL']
    sheet.append(head)
    for row in rows:
        sheet.append([row.get(key) for key in head])
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


SHEET_ROW = {'Date': '2026-03-22', 'Winner': 'Swiatek I.', 'Loser': 'Sabalenka A.', 'Comment': 'Completed', 'W1': 6, 'L1': 4, 'W2': 6, 'L2': 4,
             'B365W': 1.5, 'B365L': 2.6, 'PSW': 1.52, 'PSL': 2.7}


def run(args, cwd=None, env=None, timeout=600):
    result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f'{args[0]} failed: {result.stderr[-400:]}')
    return result.stdout


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.release, self.state = self.root / 'release', self.root / 'state'
        self.oncourt = self.root / 'data' / 'oncourt'
        for folder in (self.release / 'scripts', self.release / 'config', self.state / 'source-cache', self.oncourt, self.root / 'data' / 'backtest'):
            folder.mkdir(parents=True)
        for name in ('build_wta_returns.py', 'wta_returns_refresh.py'):
            shutil.copy2(SCRIPTS / name, self.release / 'scripts' / name)
        (self.release / 'config/wta-tournament-families.json').write_text('{"groups": []}', encoding='utf-8')
        self.games = [game('11', '10', '2026-03-22')]
        self.prices = [price('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek', '2026-03-22')]
        self.write()
        for year in (2022, 2023, 2024, 2025):
            self.table(self.state / 'source-cache' / f'valuebetennis-{year}.csv', [price('x', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek', f'{year}-03-22') | {'genre': 'atp'}], ';')
        run(['git', 'init', '-q'], self.release)
        run(['git', 'config', 'user.email', 'test@example.invalid'], self.release)
        run(['git', 'config', 'user.name', 'Test'], self.release)
        self.commit('start')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def table(self, path, rows, delimiter=','):
        with path.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]), delimiter=delimiter)
            writer.writeheader()
            writer.writerows(rows)

    def write(self, completed='2026-03-25T10:07:00+00:00'):
        self.table(self.oncourt / 'games_wta.csv', self.games)
        self.table(self.oncourt / 'tours_wta.csv', TOURS)
        self.table(self.oncourt / 'players_wta.csv', PLAYERS)
        self.table(self.state / 'source-cache' / 'valuebetennis-2026.csv', self.prices, ';')
        receipt = {'state': 'VERIFIED', 'completed_at': completed, 'exports': {
            name: {'sha256': hashlib.sha256((self.oncourt / name).read_bytes()).hexdigest()} for name in ('games_wta.csv', 'tours_wta.csv', 'players_wta.csv')}}
        (self.oncourt / 'extraction-status.json').write_text(json.dumps(receipt), encoding='utf-8')

    def commit(self, message):
        run(['git', 'add', '-A'], self.release)
        run(['git', 'commit', '-q', '--allow-empty', '-m', message], self.release)
        return run(['git', 'rev-parse', 'HEAD'], self.release).strip()

    def refresh(self, today='2026-03-25', sync=None, live_sha=None, clock=NOW):
        def no_network(folder):
            raise OSError('offline in tests')
        return m.refresh(run=run, release=self.release, state=self.state, oncourt=self.oncourt, live_sha=live_sha, today=today,
                         sync=sync or no_network, clock=clock)

    def recorded(self, *names, prices=(1.44, 2.75)):
        """Stands in for our private store: writes women's recording files where the job keeps its copy."""
        def sync(folder):
            for name in names or ('2026/03/22/0815',):
                path = Path(folder) / m.RECORDINGS / (name + '-women.csv.gz')
                path.parent.mkdir(parents=True, exist_ok=True)
                day, clock = name[:10].replace('/', '-'), name[11:13] + ':' + name[13:]
                with gzip.open(path, 'wt', encoding='utf-8', newline='') as handle:
                    writer = csv.DictWriter(handle, fieldnames=['captured_at', 'bookmaker', 'event_id', 'league', 'kickoff_utc', 'home', 'away', 'market', 'side', 'price', 'suspended'])
                    writer.writeheader()
                    for side, price in zip(('Iga Swiatek', 'Aryna Sabalenka'), prices):
                        writer.writerow({'captured_at': f'{day}T{clock}:00+00:00', 'bookmaker': 'Bet365', 'event_id': 'e1', 'league': 'WTA Miami',
                                         'kickoff_utc': '2026-03-22T18:00:00Z', 'home': 'Iga Swiatek', 'away': 'Aryna Sabalenka', 'market': 'ML', 'side': side, 'price': price})
        return sync

    def pointer(self):
        return json.loads((self.release / 'src/data/wta-atlas-release.json').read_text(encoding='utf-8'))

    def versions(self):
        folder = self.release / 'public/return-atlas/wta/data'
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def clean(self):
        return run(['git', 'status', '--porcelain'], self.release).strip() == ''

    def test_first_run_returns_the_pointer_and_the_version_folder_to_publish(self):
        paths, removed, report = self.refresh()
        self.assertEqual(report['status'], 'built')
        self.assertEqual([p.as_posix() for p in paths], ['src/data/wta-atlas-release.json', 'public/return-atlas/wta/data/' + report['version']])
        self.assertEqual(removed, [])
        self.assertEqual(report['tours']['main']['matches'], 1)

    def test_nothing_new_still_moves_the_check_day(self):
        self.refresh()
        self.commit('day one')
        paths, removed, report = self.refresh(today='2026-03-26', clock=datetime(2026, 3, 26, 10, 30, tzinfo=timezone.utc))
        self.assertEqual((report['status'], report['changed']), ('built', False))
        pointer = json.loads((self.release / 'src/data/wta-atlas-release.json').read_text(encoding='utf-8'))
        self.assertEqual(pointer['checkedAt'], '2026-03-26')
        self.assertEqual(len(self.versions()), 1)

    def test_old_version_folders_go_but_the_live_one_and_the_last_one_stay(self):
        _, _, one = self.refresh()
        live = self.commit('day one, now live')
        self.games.append(game('14', '12', '2026-03-23'))
        self.prices.append(price('a2', 'Coco Gauff', 'Karolina Pliskova', 'Coco Gauff', '2026-03-23'))
        self.write()
        _, _, two = self.refresh(live_sha=live)
        self.commit('day two')
        self.games.append(game('11', '14', '2026-03-24', round_id='6'))
        self.prices.append(price('a3', 'Iga Swiatek', 'Coco Gauff', 'Iga Swiatek', '2026-03-24') | {'tour': '6'})
        self.write()
        paths, removed, three = self.refresh(live_sha=live)
        self.assertEqual(len({one['version'], two['version'], three['version']}), 3)
        self.assertEqual(self.versions(), sorted([one['version'], two['version'], three['version']]))
        self.commit('day three')
        self.games.append(game('10', '12', '2026-03-24', round_id='6'))
        self.prices.append(price('a4', 'Aryna Sabalenka', 'Karolina Pliskova', 'Aryna Sabalenka', '2026-03-24') | {'tour': '6'})
        self.write()
        paths, removed, four = self.refresh(live_sha=live)
        self.assertEqual(self.versions(), sorted([one['version'], three['version'], four['version']]))
        self.assertEqual([p.as_posix() for p in removed], ['public/return-atlas/wta/data/' + two['version']])

    def test_results_older_than_thirty_hours_change_nothing(self):
        self.write(completed='2026-03-23T10:07:00+00:00')
        paths, removed, report = self.refresh()
        self.assertEqual((paths, removed, report['status']), ([], [], 'failed'))
        self.assertIn('older than', report['error'])
        self.assertTrue(self.clean())

    def test_a_failed_build_puts_the_release_back_as_it_was(self):
        self.refresh()
        self.commit('day one')
        self.games[0] = game('10', '11', '2026-03-22')  # the published winner flips at the source
        self.write()
        paths, removed, report = self.refresh(today='2026-03-26', clock=NOW)
        self.assertEqual((paths, report['status']), ([], 'failed'))
        self.assertIn('winner', report['error'])
        self.assertTrue(self.clean())
        pointer = json.loads((self.release / 'src/data/wta-atlas-release.json').read_text(encoding='utf-8'))
        self.assertEqual(pointer['checkedAt'], '2026-03-25')

    def test_saved_season_workbooks_are_copied_once_and_nothing_is_downloaded(self):
        (self.root / 'data/backtest/wta-2026.xlsx').write_bytes(workbook([SHEET_ROW]))
        _, _, report = self.refresh()
        self.assertEqual(report['status'], 'built')
        self.assertTrue((self.state / 'wta-workbooks/wta-2026.xlsx').is_file())
        self.assertEqual(report['tours']['main']['coverage']['2026']['bet365'], 1)
        text = (SCRIPTS / 'wta_returns_refresh.py').read_text(encoding='utf-8')
        self.assertNotIn('tennis-data.co.uk', text)
        self.assertNotIn('urllib', text)

    def test_our_own_recording_adds_the_bet365_price(self):
        _, _, report = self.refresh(sync=self.recorded())
        self.assertEqual(report['tours']['main']['coverage']['2026']['bet365'], 1)
        self.assertEqual(report['recordings'], 'read to 2026-03-22T08:15:00+00:00')
        self.assertEqual(self.pointer()['bet365RecordedTo'], '2026-03-22T08:15:00+00:00')
        self.assertIn('our own recordings', self.pointer()['tours']['main']['books']['bet365']['source'])

    def test_recordings_that_cannot_be_reached_never_stop_the_run_and_never_look_fresh(self):
        _, _, report = self.refresh()
        self.assertEqual(report['status'], 'built')
        self.assertIn('offline', report['recordings'])
        self.assertIsNone(self.pointer()['bet365RecordedTo'])

    def test_a_later_failure_keeps_the_published_price_and_the_old_time(self):
        _, _, first = self.refresh(sync=self.recorded())
        self.commit('published')
        shutil.rmtree(self.state / 'wta-recordings')
        _, _, report = self.refresh(today='2026-03-26', clock=datetime(2026, 3, 26, 10, 30, tzinfo=timezone.utc))
        self.assertEqual(report['version'], first['version'])
        self.assertEqual(self.pointer()['bet365RecordedTo'], '2026-03-22T08:15:00+00:00')

    def test_a_run_with_no_new_recordings_does_not_change_the_public_files(self):
        _, _, first = self.refresh()
        self.commit('published')
        _, _, report = self.refresh(today='2026-03-26', clock=datetime(2026, 3, 26, 10, 30, tzinfo=timezone.utc))
        self.assertEqual((report['changed'], report['version']), (False, first['version']))

    def test_the_private_copy_holds_womens_files_only_and_follows_the_store(self):
        store = self.root / 'store'
        day = store / m.RECORDINGS / '2027/01/04'
        day.mkdir(parents=True)
        (store / 'other.txt').write_text('x')
        for name in ('0815-women.csv.gz', '0815-prices.csv.gz', '0815-raw.json.gz'):
            (day / name).write_bytes(b'1')
        def save(message):
            run(['git', 'add', '-A'], store)
            run(['git', '-c', 'user.email=t@example.invalid', '-c', 'user.name=T', 'commit', '-q', '-m', message], store)
        run(['git', 'init', '-q', '-b', 'main'], store)
        save('one')
        copy = self.root / 'copy'
        names = lambda: sorted(p.relative_to(copy).as_posix() for p in copy.rglob('*') if p.is_file() and '.git/' not in p.as_posix())
        m.sync_recordings(copy, url=store.as_uri())
        self.assertEqual(names(), [m.RECORDINGS + '/2027/01/04/0815-women.csv.gz'])
        (day / '1415-women.csv.gz').write_bytes(b'2')
        save('two')
        m.sync_recordings(copy, url=store.as_uri())
        self.assertEqual(len(names()), 2)
        self.assertEqual(m.recorded_to(m.recording_files(copy)), '2027-01-04T14:15:00+00:00')
        men = self.root / 'men'
        m.sync_recordings(men, url=store.as_uri(), files='*-prices.csv.gz')              # another copy can hold the men's files, and only those
        self.assertEqual(sorted(p.name for p in men.rglob('*.gz')), ['0815-prices.csv.gz'])
        self.assertEqual(len(names()), 2)

    def test_missing_past_season_price_file_stops_the_run(self):
        (self.state / 'source-cache/valuebetennis-2024.csv').unlink()
        _, _, report = self.refresh()
        self.assertEqual(report['status'], 'failed')
        self.assertIn('2024', report['error'])

    def command(self, *extra):
        import sys
        done = subprocess.run([sys.executable, str(self.release / 'scripts/wta_returns_refresh.py'), '--release', str(self.release),
                               '--state', str(self.state), '--oncourt', str(self.oncourt), '--recordings-url', (self.root / 'no-store').as_uri(), *extra], capture_output=True, text=True, timeout=120)
        lines = [line for line in done.stdout.splitlines() if line.startswith(m.RESULT_MARKER)]
        return done.returncode, json.loads(lines[-1][len(m.RESULT_MARKER):]) if lines else None

    def test_the_publisher_can_run_it_as_a_command_and_read_one_result_line(self):
        today = datetime.now(timezone.utc).date().isoformat()
        self.write(completed=datetime.now(timezone.utc).isoformat())
        code, result = self.command('--refresh', '--today', today)
        self.assertEqual(code, 0)
        self.assertEqual(result['report']['status'], 'built')
        self.assertEqual(result['paths'], ['src/data/wta-atlas-release.json', 'public/return-atlas/wta/data/' + result['report']['version']])
        self.assertEqual(result['removed'], [])

    def test_a_failed_command_still_answers_and_leaves_the_release_clean(self):
        self.write(completed='2020-01-01T10:00:00+00:00')
        code, result = self.command('--refresh')
        self.assertEqual((code, result['paths'], result['report']['status']), (0, [], 'failed'))
        self.assertTrue(self.clean())

    def test_the_command_needs_one_mode(self):
        code, result = self.command()
        self.assertNotEqual(code, 0)
        self.assertIsNone(result)

    def test_check_mode_writes_nothing_into_the_release_or_the_state(self):
        before = sorted(p.as_posix() for p in self.state.rglob('*'))
        report = m.check(release=self.release, state=self.state, oncourt=self.oncourt, today='2026-03-25', clock=NOW,
                         sync=self.recorded())
        self.assertEqual(report['status'], 'built')
        self.assertIn('read to', report['recordings'])
        self.assertTrue(self.clean())
        self.assertEqual(self.versions(), [])
        self.assertEqual(sorted(p.as_posix() for p in self.state.rglob('*')), before)


if __name__ == '__main__':
    unittest.main()
