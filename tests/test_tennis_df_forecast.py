import csv, gzip, hashlib, json, os, sys, tempfile, textwrap, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_df_forecast as df

UTC = timezone.utc
NOW = datetime(2027, 1, 4, 10, 20, tzinfo=UTC)
PLAYERS = {1: 'Ada One', 2: 'Ben Two', 3: 'Cal Three', 4: 'Dan Four', 5: 'Eve Five', 6: 'Fay Six', 7: 'Gus Seven', 8: 'Hal Eight', 9: 'Ada One/Ben Two'}
TOURS = {100: ('Test International - Brisbane', 2), 200: ('United Cup - Australia', 2), 300: ('Test Challenger', 1), 400: ('Test Open - Melbourne', 4),
         500: ('Next Gen ATP Finals - Test', 2), 600: ('Davis Cup, World Group', 5)}
HEAD = 'tour_id,date,player1_id,player2_id,round_id,draw,result,complete,live,time\n'

# A stand-in for the private runner: same command line, same files out, made-up numbers.
FAKE_RUNNER = textwrap.dedent('''
    import argparse, csv, json, os
    ap = argparse.ArgumentParser()
    for name in ('root', 'work', 'keys', 'ratings-day', 'rows', 'state'):
        ap.add_argument('--' + name)
    a = ap.parse_args()
    mode = os.environ.get('FAKE_MODE', 'ok')
    keys = list(csv.DictReader(open(a.keys)))
    rows = []
    for key in keys:
        m1 = 2.0 + 0.1 * int(key['p1_id']); m2 = 2.0 + 0.1 * int(key['p2_id']); long = 1.5 if key['best_of'] == '5' else 1.0
        rows.append({'key': key['key'], 'p1_df_mean': m1 * long, 'p1_df_alpha': 0.14, 'p2_df_mean': m2 * long, 'p2_df_alpha': 0.14,
                     'match_df_mean': (m1 + m2) * long, 'match_df_alpha': 0.10, 'p1_serve_points': 80 * long, 'p2_serve_points': 78 * long, 'fit_year': 2027})
    if mode == 'no_row': rows.pop()
    if mode == 'twice': rows.append(dict(rows[0]))
    if mode == 'bad_mean': rows[0]['p1_df_mean'] = -1
    if mode == 'bad_alpha': rows[0]['p2_df_alpha'] = 'nan'
    if mode == 'bad_total': rows[0]['match_df_mean'] = 99
    if mode == 'result_column': rows[0]['result'] = '6-3 6-4'
    if mode == 'line_column': rows[0]['line'] = 2.5
    if mode == 'crash': raise SystemExit('boom')
    names = list(rows[0]) + [c for c in ('result', 'line') if any(c in r for r in rows)]
    with open(a.rows, 'w', newline='') as h:
        w = csv.DictWriter(h, fieldnames=list(dict.fromkeys(names))); w.writeheader(); w.writerows(rows)
    json.dump({'fit_file': 'ad1-atp-df-fit-2027.json', 'fit_year': 2027, 'model': 'AD1', 'rows': len(rows), 'peak_mb': 410, 'seconds': 21,
               'ratings_day_seen': a.ratings_day}, open(a.rows[:-4] + '.meta.json', 'w'))
''')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    today = (HEAD + '100,,3,1,4,1,,,,\n100,,4,2,4,2,6-3 6-4,,,\n100,,9,5,4,3,,,,\n200,,5,6,4,1,,,,\n300,,7,8,4,1,,,,\n'
             '400,,5,6,4,1,,,,\n500,,7,8,4,1,,,,\n600,,1,2,4,1,,,,\n')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); base = Path(self.tmp.name)
        self.root, self.out, self.code = base / 'repo', base / 'out', base / 'code'
        self.oc = self.root / 'data/oncourt'; self.oc.mkdir(parents=True); self.code.mkdir()
        (self.oc / 'players_atp.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i},{n},1999-01-01,ITA\n' for i, n in PLAYERS.items()), encoding='utf-8')
        (self.oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank,country\n' + ''.join(f'{i},"{n}",1,2027-01-04,{r},AUS\n' for i, (n, r) in TOURS.items()), encoding='utf-8')
        (self.oc / 'today_atp.csv').write_text(self.today, encoding='utf-8')
        (self.oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n', encoding='utf-8')
        (self.oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id\n', encoding='utf-8')
        self.export(NOW - timedelta(minutes=12))
        (self.code / df.RUNNER).write_text(FAKE_RUNNER, encoding='utf-8')
        self.pins = {df.RUNNER: sha(self.code / df.RUNNER)}

    def tearDown(self):
        self.tmp.cleanup(); os.environ.pop('FAKE_MODE', None)

    def export(self, done, state='VERIFIED'):
        files = {name: {'sha256': sha(self.oc / name)} for name in df.MEN_EXPORTS}
        (self.oc / 'extraction-status.json').write_text(json.dumps({'state': state, 'completed_at': done.isoformat(), 'exports': files}), encoding='utf-8')

    def run_job(self, now=NOW, mode='ok'):
        os.environ['FAKE_MODE'] = mode
        return df.run(self.root, self.out, self.code, now, pins=self.pins)

    def rows(self, status):
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8') as h:
            return list(csv.DictReader(h))

    def saved(self):
        return json.loads((self.out / 'status.json').read_text(encoding='utf-8'))


class Output(Base):
    def test_every_main_tour_pair_gets_one_row_and_nothing_else_is_forecast(self):
        status = self.run_job(); rows = self.rows(status)
        got = sorted((int(r['tour_id']), int(r['p1_id']), int(r['p2_id']), int(r['best_of'])) for r in rows)
        brisbane = [(100, a, b, 3) for a, b in ((1, 2), (1, 3), (1, 4), (1, 5), (2, 3), (2, 4), (2, 5), (3, 4), (3, 5), (4, 5))]
        self.assertEqual(got, sorted(brisbane + [(400, 5, 6, 3), (400, 5, 6, 5)]))        # a Grand Slam pair is saved in both formats
        self.assertEqual({r['tour_id'] for r in rows}, {'100', '400'})                    # no United Cup, Challenger, Next Gen or Davis Cup
        self.assertEqual((status['rows'], status['pairs'], status['tournaments'], status['listed_matches']), (12, 12, 2, 2))
        self.assertEqual(status['skipped_tournaments'], ['Next Gen ATP Finals - Test', 'United Cup - Australia'])

    def test_listed_means_on_todays_list_with_no_result(self):
        rows = self.rows(self.run_job())
        listed = {(r['tour_id'], r['p1_id'], r['p2_id'], r['best_of']) for r in rows if r['listed'] == '1'}
        self.assertEqual(listed, {('100', '1', '3', '3'), ('400', '5', '6', '5')})        # 2 v 4 has a result; the doubles pair is not a player

    def test_numbers_are_saved_as_given_and_the_match_is_the_two_players_added(self):
        for r in self.rows(self.run_job()):
            self.assertAlmostEqual(float(r['p1_df_mean']) + float(r['p2_df_mean']), float(r['match_df_mean']), places=5)
            self.assertEqual((r['p1_df_alpha'], r['match_df_alpha'], r['model'], r['fit_year']), ('0.140000', '0.100000', 'AD1', '2027'))
        first = next(r for r in self.rows(self.run_job(NOW + timedelta(hours=12))) if (r['p1_id'], r['p2_id']) == ('1', '3'))
        self.assertEqual((first['p1_df_mean'], first['p2_df_mean'], first['p1_serve_points']), ('2.100000', '2.300000', '80.00'))

    def test_clock_and_stamps_are_on_every_row(self):
        status = self.run_job()
        for r in self.rows(status):
            self.assertEqual((r['ratings_day'], r['train_through'], r['generated_at']), ('2027-01-04', '2027-01-04T07:59:59+00:00', '2027-01-04T10:20:00+00:00'))
            self.assertEqual((r['code_sha256'], r['state_sha256']), (status['code_sha256'], status['state_sha256']))
            self.assertLess(r['train_through'], r['generated_at'])

    def test_before_0800_utc_the_ratings_day_is_the_day_before(self):
        self.export(datetime(2027, 1, 5, 6, 50, tzinfo=UTC))
        status = df.run(self.root, self.out, self.code, datetime(2027, 1, 5, 7, 0, tzinfo=UTC), pins=self.pins)
        self.assertEqual(status['ratings_day'], '2027-01-04')

    def test_no_result_price_or_line_column(self):
        self.assertFalse({'result', 'score', 'winner', 'price', 'odds', 'stake', 'bookmaker', 'line'} & set(df.FIELDS))

    def test_status_carries_the_runners_cost(self):
        status = self.run_job()
        self.assertEqual((status['peak_mb'], status['seconds'], status['state']), (410, 21, 'CURRENT'))

    def test_work_files_are_removed(self):
        self.run_job()
        self.assertFalse(list(self.out.glob('work-*')))


class Manifest(Base):
    def test_two_runs_chain_and_verify(self):
        a = self.run_job(); b = self.run_job(NOW + timedelta(hours=12, minutes=25))
        self.assertNotEqual(a['file'], b['file'])
        self.assertEqual(df.verify_manifest(self.out), 2)
        self.assertTrue(a['file'].endswith('2027/01/04/1020-forecasts.csv.gz'))

    def test_a_changed_file_fails_verification(self):
        a = self.run_job()
        (self.out / a['file']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            df.verify_manifest(self.out)

    def test_a_file_is_never_replaced(self):
        a = self.run_job(); before = (self.out / a['file']).read_bytes()
        self.run_job()
        self.assertEqual((self.out / a['file']).read_bytes(), before)
        self.assertEqual(df.verify_manifest(self.out), 1)

    def test_same_input_gives_the_same_bytes(self):
        a = self.run_job(); first = (self.out / a['file']).read_bytes()
        self.out = Path(self.tmp.name) / 'out2'
        b = self.run_job()
        self.assertEqual((self.out / b['file']).read_bytes(), first)


class Refusals(Base):
    def fails(self, error, mode='ok', now=NOW):
        with self.assertRaises(error):
            self.run_job(now, mode)
        self.assertEqual(self.saved()['state'], 'FAILED')
        self.assertFalse(list(self.out.glob('20*/**/*.csv.gz')))
        self.assertFalse(list(self.out.glob('work-*')))
        return self.saved()

    def test_stale_or_unverified_export(self):
        self.export(NOW - timedelta(hours=37)); self.fails(df.StaleExportError)
        self.export(NOW - timedelta(minutes=5), 'RUNNING'); self.fails(df.StaleExportError)

    def test_a_file_changed_after_the_export_verified_it(self):
        (self.oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n1,2,100,4,6-0 6-0,2027-01-03\n', encoding='utf-8')
        with patch.object(df, 'run_models') as models:
            self.fails(df.StaleExportError)
        models.assert_not_called()

    def test_a_missing_export_file(self):
        (self.oc / 'stat_atp.csv').unlink()
        self.fails(df.StaleExportError)

    def test_a_changed_or_missing_private_file_stops_the_run_before_any_model_code(self):
        (self.code / df.RUNNER).write_text(FAKE_RUNNER + '\n# edited\n', encoding='utf-8')
        with patch.object(df, 'run_models') as models:
            self.assertEqual(self.fails(df.FrozenCodeError)['error_type'], 'FrozenCodeError')
        models.assert_not_called()

    def test_bad_runner_rows(self):
        for mode in ('no_row', 'twice', 'bad_mean', 'bad_alpha', 'bad_total', 'result_column', 'line_column'):
            self.assertEqual(self.fails(df.RowError, mode)['error_type'], 'RowError', mode)

    def test_a_runner_crash_is_recorded_and_raised(self):
        self.assertEqual(self.fails(RuntimeError, 'crash')['error_type'], 'RuntimeError')

    def test_no_main_tour_draw_is_a_clean_empty_run(self):
        (self.oc / 'today_atp.csv').write_text(HEAD + '200,,5,6,4,1,,,,\n300,,7,8,4,1,,,,\n', encoding='utf-8'); self.export(NOW - timedelta(minutes=12))
        with patch.object(df, 'run_models') as models:
            status = self.run_job()
        models.assert_not_called()
        self.assertEqual((status['state'], status['rows'], status['file']), ('CURRENT', 0, ''))


class Safety(unittest.TestCase):
    def test_reads_no_credentials_calls_no_network_sends_no_alert(self):
        source = (S / 'tennis_df_forecast.py').read_text(encoding='utf-8').lower()
        for word in ('api_key', 'token', 'secret', 'requests', 'urllib', 'http', 'supabase', 'telegram', 'socket', 'bet365'):
            self.assertNotIn(word, source, word)

    def test_every_private_file_is_pinned_by_a_full_sha256(self):
        self.assertIn(df.RUNNER, df.PINS)
        self.assertTrue(any(name.startswith('yearly/') for name in df.PINS))
        self.assertTrue(all(len(v) == 64 and set(v) <= set('0123456789abcdef') for v in df.PINS.values()))

    def test_status_says_nothing_live_reads_it(self):
        self.assertIs(df.STATUS_BASE['live_writes'], False)
        self.assertIs(df.STATUS_BASE['alerts'], False)


@unittest.skipUnless(os.environ.get('TENNIS_DF_CODE'), 'set TENNIS_DF_CODE to the private frozen code folder to run the full pipeline')
class FullPipeline(unittest.TestCase):
    """End to end on a small made-up OnCourt history, through the real private files and the pinned 2027 yearly file."""

    @classmethod
    def setUpClass(cls):
        import numpy as np
        cls.tmp = tempfile.TemporaryDirectory(); root = Path(cls.tmp.name) / 'repo'; cls.root = root; cls.out = Path(cls.tmp.name) / 'out'
        oc = root / 'data/oncourt'; oc.mkdir(parents=True)
        rng = np.random.default_rng(11); n = 48; skill = rng.normal(0, 1, n); wild = np.exp(rng.normal(0, 0.5, n))       # wild = double-fault habit
        cls.wild = wild
        (oc / 'players_atp.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i+1},Player {i+1},{1992+i%10}-03-0{1+i%9},ITA\n' for i in range(n)), encoding='utf-8')
        tours, games, stats, tid = [], [], [], 1
        scores = {'6-3 6-4': 19, '7-6(4) 6-2': 21, '4-6 6-3 6-2': 27, '6-4 3-6 7-5': 31}
        for year in range(2019, 2027):
            for week in range(20):
                start = datetime(year, 1, 5) + timedelta(days=14 * week)
                tours.append(f'{tid},"Open {week} - Town{week % 7}",{1 + (week % 3)},{start:%Y-%m-%d},2,ITA')
                field = rng.permutation(n)[:16] + 1
                for rnd, day in ((4, 0), (5, 1), (9, 2), (12, 3)):
                    nxt = []
                    for a, b in zip(field[::2], field[1::2]):
                        w, l = (a, b) if rng.random() < 1 / (1 + np.exp(skill[b - 1] - skill[a - 1])) else (b, a)
                        score = rng.choice(list(scores)); pts = scores[score] * 3
                        games.append(f'{w},{l},{tid},{rnd},{score},{start + timedelta(days=day):%Y-%m-%d}')
                        stats.append(f'{w},{l},{tid},{rnd},{int(pts*.48)},{int(pts*.20)},{int(pts*.42)},{int(pts*.19)},{pts},{pts},{rng.poisson(5)},{rng.poisson(4)},'
                                     f'{rng.poisson(pts * .035 * wild[w - 1])},{rng.poisson(pts * .035 * wild[l - 1])}')
                        nxt.append(w)
                    field = np.array(nxt)
                tid += 1
        tours.append(f'{tid},"Brand New Open - Newtown",1,2027-01-04,2,ITA'); cls.tid = tid                   # no match played there yet
        (oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank,country\n' + '\n'.join(tours) + '\n', encoding='utf-8')
        (oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n' + '\n'.join(games) + '\n', encoding='utf-8')
        (oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,w_w1s,w_w2s,l_w1s,l_w2s,w_svpt,l_svpt,w_ace,l_ace,w_df,l_df\n' + '\n'.join(stats) + '\n', encoding='utf-8')
        (oc / 'today_atp.csv').write_text(HEAD + f'{tid},,1,2,4,1,,,,\n{tid},,3,4,4,2,,,,\n{tid},,5,99,4,3,,,,\n', encoding='utf-8')     # 99 is not in the players file
        files = {name: {'sha256': sha(oc / name)} for name in df.MEN_EXPORTS}
        (oc / 'extraction-status.json').write_text(json.dumps({'state': 'VERIFIED', 'completed_at': (NOW - timedelta(minutes=13)).isoformat(), 'exports': files}), encoding='utf-8')
        cls.code = Path(os.environ['TENNIS_DF_CODE'])
        cls.status = df.run(root, cls.out, cls.code, NOW)             # the first run of a new year, at a tournament with no result yet

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows(self, status):
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8') as h:
            return list(csv.DictReader(h))

    def test_first_run_of_a_new_year_at_a_new_tournament_forecasts_every_pair(self):
        rows = self.rows(self.status)
        self.assertEqual(sorted((int(r['p1_id']), int(r['p2_id'])) for r in rows), [(1, 2), (1, 3), (1, 4), (1, 5), (2, 3), (2, 4), (2, 5), (3, 4), (3, 5), (4, 5)])
        self.assertTrue(all(0.2 < float(r['p1_df_mean']) < 15 and 0 < float(r['p1_df_alpha']) < 2 and 30 < float(r['p1_serve_points']) < 200 for r in rows))
        self.assertEqual({r['fit_year'] for r in rows}, {'2027'})
        self.assertLess(self.status['peak_mb'], 1024)

    def test_players_with_a_double_fault_habit_get_the_higher_forecast(self):
        for r in self.rows(self.status):
            a, b = self.wild[int(r['p1_id']) - 1], self.wild[int(r['p2_id']) - 1]
            if max(a, b) / min(a, b) > 1.8:
                self.assertEqual(float(r['p1_df_mean']) > float(r['p2_df_mean']), a > b, r)

    def test_a_later_run_gives_the_same_numbers(self):
        again = df.run(self.root, self.out, self.code, NOW + timedelta(minutes=30))
        pick = lambda s: [tuple(r[c] for c in ('p1_id', 'p2_id') + df.NUMBERS) for r in self.rows(s)]
        self.assertEqual(pick(again), pick(self.status))
        self.assertEqual((again['state_sha256'], df.verify_manifest(self.out)), (self.status['state_sha256'], 2))


if __name__ == '__main__':
    unittest.main()
