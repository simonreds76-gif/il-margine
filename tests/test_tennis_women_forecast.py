import csv, gzip, hashlib, json, os, sys, tempfile, textwrap, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_women_forecast as wf

UTC = timezone.utc
NOW = datetime(2027, 1, 2, 10, 20, tzinfo=UTC)
PLAYERS = {1: 'Ada One', 2: 'Bea Two', 3: 'Cia Three', 4: 'Dee Four', 5: 'Eve Five', 6: 'Fay Six', 7: 'Ada One/Bea Two', 8: 'Gia Eight', 9: 'Hui Nine'}
TOURS = {100: ('Test Open - Brisbane', 2), 150: ('Test 125 - Canberra', 1), 160: ('W35 Nonthaburi', 1), 200: ('United Cup - Australia', 2),
         300: ('Billie Jean King Cup, Qualifiers', 5), 400: ('W15 Monastir', 0)}
HEAD = 'tour_id,date,player1_id,player2_id,round_id,draw,result,complete,live,time\n'
WOMEN = ('today_wta.csv', 'players_wta.csv', 'tours_wta.csv', 'games_wta.csv', 'stat_wta.csv')

# A stand-in for the private runner: same command line, same files out, made-up chances.
FAKE_RUNNER = textwrap.dedent('''
    import argparse, csv, json, os
    ap = argparse.ArgumentParser()
    for name in ('root', 'work', 'keys', 'ratings-day', 'rows', 'state'):
        ap.add_argument('--' + name)
    a = ap.parse_args()
    mode = os.environ.get('FAKE_MODE', 'ok')
    if mode == 'crash':
        raise SystemExit('boom')
    rows = []
    for key in csv.DictReader(open(a.keys)):
        assert key['match_day'] == a.ratings_day and int(key['p1_id']) < int(key['p2_id'])
        total = [0] * 39; total[8] = 400000; total[9] = 600000
        margin = [0] * 25; margin[10] = 250000; margin[14] = 750000
        rows.append({'key': key['key'], 'p1_w1': 0.30 + 0.05 * int(key['p1_id']), 'cal_slope': 1.0, 'fit_year': 2027, 'serve_level': 0.55,
                     't1_mean_total': 20.6, 't1_mean_margin_p1': 1.0, 't1_ess': 900.0,
                     't1_total_pmf': ' '.join(map(str, total)), 't1_margin_pmf': ' '.join(map(str, margin))})
    if mode == 'bad_chance':
        rows[0]['p1_w1'] = 1.0
    if mode == 'bad_pmf':
        rows[0]['t1_total_pmf'] = rows[0]['t1_total_pmf'].replace('600000', '500000')
    if mode == 'short_pmf':
        rows[0]['t1_margin_pmf'] = '1000000'
    if mode == 'missing_pair':
        rows.pop()
    if mode == 'twice':
        rows.append(dict(rows[0]))
    if mode == 'result_column':
        rows[0]['result'] = '6-3 6-4'
    with open(a.rows, 'w', newline='') as h:
        w = csv.DictWriter(h, fieldnames=sorted({c for r in rows for c in r})); w.writeheader(); w.writerows(rows)
    json.dump({'fit_year': 2027, 'w1_fit_sha256': 'f' * 64, 't1_ref_sha256': 'r' * 64, 'last_result_used': '2027-01-01',
               'total_pmf_range': [12, 50], 'margin_pmf_range': [-12, 12], 'pmf_scale': 1000000, 'peak_mb': 800, 'seconds': 15.0},
              open(a.rows[:-4] + '.meta.json', 'w'))
''')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    #        main tour: listed 3 v 1, played 4 v 2 | WTA 125: listed 8 v 9 | ITF, United Cup, BJK Cup, W15: never priced | doubles pair 7
    today = HEAD + ('100,,3,1,4,1,,,,\n100,,4,2,4,2,6-3 6-4,,,\n100,,7,5,4,3,,,,\n150,,8,9,1,1,,,,\n160,,5,6,4,1,,,,\n'
                    '200,,5,6,4,1,,,,\n300,,5,6,13,1,,,,\n400,,5,6,4,1,,,,\n')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); base = Path(self.tmp.name)
        self.root, self.out, self.code = base / 'repo', base / 'out', base / 'code'
        self.oc = self.root / 'data/oncourt'; self.oc.mkdir(parents=True); (self.code / 'yearly').mkdir(parents=True)
        (self.oc / 'players_wta.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i},{n},1999-01-01,ITA\n' for i, n in PLAYERS.items()), encoding='utf-8')
        (self.oc / 'tours_wta.csv').write_text('id,name,court_id,date,rank,country\n' + ''.join(f'{i},"{n}",1,2027-01-02,{r},AUS\n' for i, (n, r) in TOURS.items()), encoding='utf-8')
        (self.oc / 'today_wta.csv').write_text(self.today, encoding='utf-8')
        (self.oc / 'games_wta.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n', encoding='utf-8')
        (self.oc / 'stat_wta.csv').write_text('winner_id,loser_id,tour_id,round_id\n', encoding='utf-8')
        self.write_status()
        (self.code / wf.RUNNER).write_text(FAKE_RUNNER, encoding='utf-8')
        (self.code / 'yearly' / 'w1-fit-2027.json').write_text('{}', encoding='utf-8')
        self.pins = {wf.RUNNER: sha(self.code / wf.RUNNER), 'yearly/w1-fit-2027.json': sha(self.code / 'yearly' / 'w1-fit-2027.json')}
        os.environ.pop('FAKE_MODE', None)

    def tearDown(self):
        os.environ.pop('FAKE_MODE', None); self.tmp.cleanup()

    def write_status(self, state='VERIFIED', done=NOW - timedelta(minutes=12), drop=None, wrong=None):
        exports = {name: {'sha256': sha(self.oc / name)} for name in WOMEN if name != drop}
        if wrong:
            exports[wrong]['sha256'] = '0' * 64
        (self.oc / 'extraction-status.json').write_text(json.dumps({'state': state, 'completed_at': done.isoformat(), 'exports': exports}), encoding='utf-8')

    def run_job(self, now=NOW, mode=None):
        if mode:
            os.environ['FAKE_MODE'] = mode
        return wf.run(self.root, self.out, self.code, now, pins=self.pins)

    def rows(self, status):
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8', newline='') as handle:
            return list(csv.DictReader(handle))


class Keys(Base):
    def test_only_main_tour_and_125_singles_are_priced(self):
        status = self.run_job(); rows = self.rows(status)
        self.assertEqual({(r['tour'], r['tour_id']) for r in rows}, {('WTA main tour', '100'), ('WTA 125', '150')})
        self.assertEqual(status['by_tour'], {'WTA 125': 1, 'WTA main tour': 10})          # 5 singles players in the main tour draw: 10 pairs
        self.assertEqual(status['skipped_tournaments'], ['Billie Jean King Cup, Qualifiers', 'United Cup - Australia'])
        self.assertNotIn('7', {r['p1_id'] for r in rows} | {r['p2_id'] for r in rows})    # the doubles pair is never a player
        self.assertTrue(all(int(r['p1_id']) < int(r['p2_id']) for r in rows))

    def test_listed_means_on_the_list_with_no_result_yet(self):
        rows = self.rows(self.run_job()); listed = {(r['p1_id'], r['p2_id']) for r in rows if r['listed'] == '1'}
        self.assertEqual(listed, {('1', '3'), ('8', '9')})
        self.assertEqual(next(r for r in rows if r['p1_id'] == '8')['qualifying'], '1')   # round 1 to 3 is qualifying

    def test_a_draw_that_is_too_large_is_refused_not_cut(self):
        with self.assertRaises(ValueError):
            wf.build_keys([{'tour_id': '100', 'player1_id': str(i), 'player2_id': str(i + 1000), 'round_id': '4', 'result': ''} for i in range(1, 200)],
                          {100: {'name': 'Test Open', 'rank': '2', 'court_id': '1'}}, {i: f'P {i}' for i in range(1, 1300)})


class Output(Base):
    def test_file_columns_and_clock(self):
        status = self.run_job(); rows = self.rows(status); row = next(r for r in rows if r['listed'] == '1')
        self.assertEqual(tuple(row), wf.FIELDS)
        self.assertEqual((row['ratings_day'], row['train_through']), ('2027-01-02', '2027-01-02T07:59:59+00:00'))
        self.assertEqual(row['generated_at'], '2027-01-02T10:20:00+00:00')
        self.assertEqual((row['t1_total_from'], row['t1_margin_from']), ('12', '-12'))
        self.assertEqual(len(row['t1_total_pmf'].split()), 39); self.assertEqual(len(row['t1_margin_pmf'].split()), 25)
        self.assertEqual(status['state'], 'CURRENT'); self.assertFalse(status['live_writes']); self.assertFalse(status['alerts'])
        self.assertEqual((status['peak_mb'], status['listed_matches'], status['tournaments']), (800, 2, 2))

    def test_spreads_are_saved_for_listed_matches_only_unless_asked(self):
        rows = self.rows(self.run_job()); other = [r for r in rows if r['listed'] == '0']
        self.assertTrue(other and all(r['t1_total_pmf'] == '' and r['t1_margin_pmf'] == '' and float(r['t1_mean_total']) > 0 and float(r['serve_level']) > 0 for r in other))
        later = NOW + timedelta(minutes=5); self.write_status(done=later - timedelta(minutes=3))
        full = self.rows(wf.run(self.root, self.out, self.code, later, pins=self.pins, all_spreads=True))
        self.assertTrue(all(len(r['t1_total_pmf'].split()) == 39 for r in full))

    def test_before_eight_utc_the_ratings_day_is_yesterday(self):
        now = datetime(2027, 1, 3, 7, 30, tzinfo=UTC); self.write_status(done=now - timedelta(minutes=5))
        self.assertEqual(self.run_job(now)['ratings_day'], '2027-01-02')

    def test_a_file_is_never_replaced_and_the_chain_verifies(self):
        first = self.run_job(); before = (self.out / first['file']).read_bytes()
        os.environ['FAKE_MODE'] = 'ok'; self.run_job()                                     # same minute again
        self.assertEqual((self.out / first['file']).read_bytes(), before)
        later = NOW + timedelta(hours=12); self.write_status(done=later - timedelta(minutes=10)); self.run_job(later)
        self.assertEqual(wf.verify_manifest(self.out), 2)
        (self.out / first['file']).write_bytes(before + b'x')
        with self.assertRaises(ValueError):
            wf.verify_manifest(self.out)

    def test_no_draw_is_a_good_run_with_no_file(self):
        (self.oc / 'today_wta.csv').write_text(HEAD + '400,,5,6,4,1,,,,\n', encoding='utf-8'); self.write_status()
        status = self.run_job()
        self.assertEqual((status['state'], status['rows'], status['file']), ('CURRENT', 0, ''))
        self.assertFalse((self.out / 'manifest.jsonl').exists())

    def test_work_folder_is_removed_and_stale_ones_cleared(self):
        old = self.out / 'work-old'; old.mkdir(parents=True); stamp = (NOW - timedelta(hours=9)).timestamp(); os.utime(old, (stamp, stamp))
        self.run_job()
        self.assertEqual(list(self.out.glob('work-*')), [])


class Refusals(Base):
    def expect_failed(self, error, **kw):
        with self.assertRaises(error):
            self.run_job(**kw)
        status = json.loads((self.out / 'status.json').read_text())
        self.assertEqual(status['state'], 'FAILED'); self.assertFalse(list(self.out.glob('2027/*/*/*.gz')))
        return status

    def test_changed_private_file_stops_before_the_runner(self):
        (self.code / wf.RUNNER).write_text(FAKE_RUNNER + '\n# edited', encoding='utf-8')
        self.assertEqual(self.expect_failed(wf.FrozenCodeError)['error_type'], 'FrozenCodeError')

    def test_missing_yearly_file_stops_the_run(self):
        (self.code / 'yearly' / 'w1-fit-2027.json').unlink(); self.expect_failed(wf.FrozenCodeError)

    def test_export_not_verified_or_old(self):
        self.write_status(state='RUNNING'); self.expect_failed(wf.StaleExportError)
        self.write_status(done=NOW - timedelta(hours=40)); self.expect_failed(wf.StaleExportError)

    def test_export_without_a_womens_file_or_with_another_file_on_disk(self):
        self.write_status(drop='stat_wta.csv'); self.expect_failed(wf.StaleExportError)
        self.write_status(wrong='games_wta.csv'); self.expect_failed(wf.StaleExportError)

    def test_bad_rows_from_the_runner_are_refused(self):
        for mode in ('bad_chance', 'bad_pmf', 'short_pmf', 'missing_pair', 'twice', 'result_column'):
            with self.subTest(mode=mode):
                self.expect_failed(wf.RowError, mode=mode)

    def test_runner_crash_is_a_failed_run(self):
        self.expect_failed(RuntimeError, mode='crash')


class Hygiene(unittest.TestCase):
    def test_no_network_database_or_channel_code(self):
        text = (S / 'tennis_women_forecast.py').read_text(encoding='utf-8').lower()
        for word in ('requests', 'urllib', 'http', 'supabase', 'telegram', 'socket', 'smtplib'):
            self.assertNotIn(word, text)

    def test_every_pin_is_a_sha256(self):
        self.assertTrue(all(len(v) == 64 and set(v) <= set('0123456789abcdef') for v in wf.PINS.values()))
        self.assertIn(wf.RUNNER, wf.PINS)


if __name__ == '__main__':
    unittest.main()
