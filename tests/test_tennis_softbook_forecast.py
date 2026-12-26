import csv, gzip, hashlib, io, json, os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_softbook_forecast as fc

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 22, 45, tzinfo=UTC)
PLAYERS = {1: 'Ada One', 2: 'Ben Two', 3: 'Cal Three', 4: 'Dan Four', 5: 'Ada One/Ben Two', 3700: 'Unknown Player'}
TOURS = {100: {'name': 'Test Challenger', 'rank': 1, 'court_id': 1}, 200: {'name': 'M15 Test', 'rank': 0, 'court_id': 2},
         300: {'name': 'Test Open - Melbourne', 'rank': 4, 'court_id': 1}, 400: {'name': 'Davis Cup tie', 'rank': 5, 'court_id': 3}}


def today(*rows):
    return [dict(tour_id=t, player1_id=a, player2_id=b, round_id=r, result=res) for t, a, b, r, res in rows]


class Clock(unittest.TestCase):
    def test_before_0800_utc_yesterdays_results_are_not_known(self):
        day, through = fc.clock(datetime(2026, 12, 16, 7, 59, 59, tzinfo=UTC))
        self.assertEqual(day.isoformat(), '2026-12-15')
        self.assertEqual(through, datetime(2026, 12, 15, 7, 59, 59, tzinfo=UTC))

    def test_from_0800_utc_the_ratings_day_is_today(self):
        day, through = fc.clock(datetime(2026, 12, 16, 8, 0, tzinfo=UTC))
        self.assertEqual(day.isoformat(), '2026-12-16')
        self.assertEqual(through, datetime(2026, 12, 16, 7, 59, 59, tzinfo=UTC))

    def test_train_through_is_always_before_the_run(self):
        for hour in range(24):
            now = datetime(2027, 1, 1, hour, 30, tzinfo=UTC)
            self.assertLess(fc.clock(now)[1], now)

    def test_local_time_is_read_as_utc(self):
        london_summer = datetime(2027, 7, 1, 8, 30, tzinfo=timezone(timedelta(hours=1)))   # 07:30 UTC
        self.assertEqual(fc.clock(london_summer)[0].isoformat(), '2027-06-30')


class Keys(unittest.TestCase):
    def keys(self, rows, **kw):
        return fc.build_keys(rows, TOURS, PLAYERS, **kw)

    def test_every_pair_in_a_draw_once_lower_id_first(self):
        keys = self.keys(today((100, 3, 1, 4, ''), (100, 4, 2, 4, '')))
        pairs = sorted((k['p1_id'], k['p2_id']) for k in keys)
        self.assertEqual(pairs, [(1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)])
        self.assertTrue(all(k['tour_id'] == 100 and k['best_of'] == 3 for k in keys))

    def test_listed_only_for_open_fixtures_with_their_round(self):
        keys = {(k['p1_id'], k['p2_id']): k for k in self.keys(today((100, 3, 1, 9, ''), (100, 4, 2, 4, '6-3 6-4')))}
        self.assertEqual((keys[(1, 3)]['listed'], keys[(1, 3)]['listed_round']), (1, 9))
        self.assertEqual((keys[(2, 4)]['listed'], keys[(2, 4)]['listed_round']), (0, ''))
        self.assertEqual(keys[(1, 2)]['listed'], 0)

    def test_only_atp_and_challenger_levels(self):
        keys = self.keys(today((200, 1, 2, 4, ''), (400, 1, 2, 4, ''), (100, 1, 2, 4, '')))
        self.assertEqual({k['tour_id'] for k in keys}, {100})

    def test_doubles_unknown_and_missing_players_are_left_out_never_guessed(self):
        keys = self.keys(today((100, 5, 1, 4, ''), (100, 3700, 2, 4, 'bye'), (100, 999, 3, 4, ''), (100, '', 4, 4, ''), (100, 1, 2, 4, '')))
        self.assertEqual(sorted({k['p1_id'] for k in keys} | {k['p2_id'] for k in keys}), [1, 2, 3, 4])

    def test_grand_slam_pairs_get_both_formats(self):
        keys = self.keys(today((300, 1, 2, 4, '')))
        self.assertEqual(sorted(k['best_of'] for k in keys), [3, 5])
        self.assertEqual({k['listed'] for k in keys if k['best_of'] == 5}, {1})    # listed main-draw round: best of five
        self.assertEqual({k['listed'] for k in keys if k['best_of'] == 3}, {0})

    def test_a_draw_too_large_stops_the_run_instead_of_cutting_it(self):
        with self.assertRaises(ValueError):
            self.keys(today((100, 1, 2, 4, ''), (100, 3, 4, 4, '')), max_players=3)

    def test_team_events_and_short_set_finals_are_skipped(self):
        # United Cup and Laver Cup are team events; Laver Cup and Next Gen Finals use other formats. All are ranked like tour events.
        tours = {**TOURS, 600: {'name': 'United Cup - Australia', 'rank': 2, 'court_id': 1},
                 601: {'name': 'Laver Cup - London', 'rank': 2, 'court_id': 3}, 602: {'name': 'Next Gen ATP Finals - Jeddah', 'rank': 2, 'court_id': 3}}
        keys = fc.build_keys(today((600, 1, 2, 4, ''), (601, 3, 4, 4, ''), (602, 1, 3, 4, ''), (100, 1, 2, 4, '')), tours, PLAYERS)
        self.assertEqual({k['tour_id'] for k in keys}, {100})

    def test_unknown_tournament_is_skipped(self):
        self.assertEqual(self.keys(today((555, 1, 2, 4, ''))), [])


class Frozen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name)
        self.files = {'engine.py': b'print(1)\n', 'model.py': b'print(2)\n'}
        for n, b in self.files.items():
            (self.dir / n).write_bytes(b)
        self.hashes = {n: hashlib.sha256(b).hexdigest() for n, b in self.files.items()}

    def tearDown(self):
        self.tmp.cleanup()

    def test_matching_files_pass(self):
        self.assertEqual(fc.verify_frozen(self.dir, self.hashes), fc.digest(self.hashes))

    def test_one_changed_byte_stops_the_run_and_names_the_file(self):
        (self.dir / 'model.py').write_bytes(b'print(3)\n')
        with self.assertRaises(fc.FrozenCodeError) as err:
            fc.verify_frozen(self.dir, self.hashes)
        self.assertIn('model.py', str(err.exception))

    def test_missing_file_stops_the_run(self):
        (self.dir / 'engine.py').unlink()
        with self.assertRaises(fc.FrozenCodeError):
            fc.verify_frozen(self.dir, self.hashes)

    def test_the_registered_f1_hashes_are_the_ones_checked(self):
        self.assertEqual(fc.FROZEN['engine.py'], 'b1ca4b0ddef7683fc9d679b2f974e87368aff248e8a78a840a64e7b4421006ec')
        self.assertEqual(fc.FROZEN['model.py'], '6a235c3e5a277372a1f3fd7ae52482c89bd79b81b9566f710b2887ac38d02402')
        self.assertEqual(set(fc.FROZEN), {'lib_data.py', 'build_spine.py', 'engine.py', 'engine_lean.py', 'tennis_math.py', 'model.py'})

    def test_features_come_from_one_lean_engine_pass(self):
        # engine_lean.py gives engine.py's table to the last digit with about half the memory (checked 16 Dec 2026).
        calls = []
        def fake(code, name, work, data, args=(), env=None):
            calls.append((name, dict(env or {})))
            if name.startswith('engine'):
                raise RuntimeError('stop after the engine call')
        keys = fc.build_keys(today((100, 1, 2, 4, '')), TOURS, PLAYERS)
        with tempfile.TemporaryDirectory() as tmp, patch.object(fc, '_frozen_script', fake):
            root = Path(tmp) / 'repo'; (root / 'data/oncourt').mkdir(parents=True)
            (root / 'data/oncourt/tours_atp.csv').write_text('id,date,rank\n100,2027-01-01,1\n300,2026-01-12,4\n', encoding='utf-8')
            with self.assertRaises(RuntimeError):
                fc.run_f1(keys, root=root, code=Path(tmp), out=Path(tmp) / 'out', ratings_day=datetime(2027, 1, 4).date())
        self.assertEqual([c[0] for c in calls], ['build_spine.py', 'engine_lean.py'])
        env = calls[1][1]
        self.assertEqual((env['OUT'], env['OUT_F1_KEYS']), ('-', 'feat_keys.pkl'))
        self.assertEqual(env['OUT_F1'], 'feat.pkl')           # no frozen training rows yet: the full table is written once
        self.assertIn('engine.py', fc.FROZEN)                  # still pinned: the registered file is unchanged


class TrainingRows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name)
        self.feat = pd.DataFrame({'date': pd.to_datetime(['2016-05-01', '2017-05-01', '2025-05-01', '2026-05-01', '2026-12-16']),
                                  'trank': [1, 1, 2, 1, 1], 'status': ['ok', 'ok', 'ok', 'ok', 'key'], 'w_elo': [1.0, 2.0, 3.0, 4.0, 5.0]})

    def tearDown(self):
        self.tmp.cleanup()

    def test_frozen_once_with_the_nine_years_before_and_no_key_rows(self):
        rows, sha = fc.training_rows(self.feat, 2026, self.dir)
        self.assertEqual(sorted(rows.date.dt.year), [2017, 2025])
        self.assertEqual(sha, hashlib.sha256((self.dir / 'f1-train-2026.pkl').read_bytes()).hexdigest())

    def test_later_runs_reuse_the_same_rows_even_if_history_changed(self):
        _, sha = fc.training_rows(self.feat, 2026, self.dir)
        changed = self.feat.assign(w_elo=self.feat.w_elo + 100)
        rows, sha2 = fc.training_rows(changed, 2026, self.dir)
        self.assertEqual(sha, sha2)
        self.assertEqual(sorted(rows.w_elo), [2.0, 3.0])

    def test_a_changed_frozen_file_stops_the_run(self):
        fc.training_rows(self.feat, 2026, self.dir)
        with (self.dir / 'f1-train-2026.pkl').open('ab') as h:
            h.write(b'x')
        with self.assertRaises(fc.FrozenCodeError):
            fc.training_rows(self.feat, 2026, self.dir)


def forecast_rows():
    return [{'tour_id': 100, 'tournament': 'Test Challenger', 'level': 'Challenger', 'court_id': 1, 'best_of': 3, 'p1_id': 1, 'p2_id': 2,
             'listed': 1, 'listed_round': 4, 'p_f1': 0.612345, 'cal_slope': 0.9, 'fit_year': 2026}]


class Writing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.out = Path(self.tmp.name)
        self.meta = {'ratings_day': '2026-12-16', 'train_through': '2026-12-16T07:59:59+00:00', 'export_completed_at': '2026-12-16T22:32:00+00:00',
                     'code_sha256': 'c' * 64, 'train_rows_sha256': 't' * 64}

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, path):
        with gzip.open(path, 'rt', encoding='utf-8') as h:
            return list(csv.DictReader(h))

    def test_file_path_columns_and_no_outcome_inside(self):
        path, wrote = fc.write_forecasts(self.out, NOW, forecast_rows(), self.meta)
        self.assertTrue(wrote)
        self.assertEqual(path.relative_to(self.out).as_posix(), '2026/12/16/2245-forecasts.csv.gz')
        rows = self.read(path)
        self.assertEqual(tuple(rows[0]), fc.FIELDS)
        self.assertEqual(rows[0]['p_f1'], '0.612345')
        self.assertEqual(rows[0]['generated_at'], '2026-12-16T22:45:00+00:00')
        self.assertFalse({'result', 'winner_id', 'won', 'score', 'price', 'odds'} & set(fc.FIELDS))

    def test_manifest_records_the_hash_and_chains_to_the_line_before(self):
        p1, _ = fc.write_forecasts(self.out, NOW, forecast_rows(), self.meta)
        p2, _ = fc.write_forecasts(self.out, NOW + timedelta(hours=12), forecast_rows(), self.meta)
        lines = [json.loads(x) for x in (self.out / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]['sha256'], hashlib.sha256(p1.read_bytes()).hexdigest())
        self.assertEqual(lines[0]['prev'], '')
        self.assertEqual(lines[1]['prev'], hashlib.sha256(json.dumps(lines[0], sort_keys=True, separators=(',', ':')).encode()).hexdigest())
        self.assertEqual(fc.verify_manifest(self.out), 2)

    def test_same_minute_never_overwrites(self):
        p1, _ = fc.write_forecasts(self.out, NOW, forecast_rows(), self.meta)
        before = p1.read_bytes()
        other = forecast_rows(); other[0]['p_f1'] = 0.1
        p2, wrote = fc.write_forecasts(self.out, NOW, other, self.meta)
        self.assertFalse(wrote)
        self.assertEqual(p2.read_bytes(), before)
        self.assertEqual(len((self.out / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()), 1)

    def test_a_changed_forecast_file_is_caught(self):
        p1, _ = fc.write_forecasts(self.out, NOW, forecast_rows(), self.meta)
        p1.write_bytes(p1.read_bytes() + b'x')
        with self.assertRaises(ValueError):
            fc.verify_manifest(self.out)

    def test_a_removed_manifest_line_is_caught(self):
        fc.write_forecasts(self.out, NOW, forecast_rows(), self.meta)
        fc.write_forecasts(self.out, NOW + timedelta(hours=12), forecast_rows(), self.meta)
        lines = (self.out / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()
        (self.out / 'manifest.jsonl').write_text(lines[1] + '\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            fc.verify_manifest(self.out)

    def test_same_content_gives_the_same_bytes(self):
        a, _ = fc.write_forecasts(self.out / 'a', NOW, forecast_rows(), self.meta)
        b, _ = fc.write_forecasts(self.out / 'b', NOW, forecast_rows(), self.meta)
        self.assertEqual(a.read_bytes(), b.read_bytes())


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name) / 'repo'; self.out = Path(self.tmp.name) / 'out'
        oc = self.root / 'data/oncourt'; oc.mkdir(parents=True)
        (oc / 'players_atp.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i},{n},1999-01-01,ITA\n' for i, n in PLAYERS.items()), encoding='utf-8')
        (oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank,country\n' + ''.join(f"{i},{t['name']},{t['court_id']},2026-12-14,{t['rank']},ITA\n" for i, t in TOURS.items()), encoding='utf-8')
        (oc / 'today_atp.csv').write_text('tour_id,date,player1_id,player2_id,round_id,draw,result,complete,live,time\n100,,3,1,4,1,,,,\n100,,4,2,4,2,6-3 6-4,,,\n', encoding='utf-8')
        self.status(NOW - timedelta(minutes=13))
        self.code = Path(self.tmp.name) / 'code'; self.code.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, done, state='VERIFIED'):
        (self.root / 'data/oncourt/extraction-status.json').write_text(json.dumps({'state': state, 'completed_at': done.isoformat(), 'run_id': 'r1'}), encoding='utf-8')

    def fake_f1(self, keys, **kw):
        out = pd.DataFrame(keys)
        out['p_f1'] = 0.25 + 0.05 * out.p1_id
        out['cal_slope'] = 0.9
        out['fit_year'] = 2026
        return out, 't' * 64

    def run_ok(self, now=NOW):
        with patch.object(fc, 'verify_frozen', return_value='c' * 64), patch.object(fc, 'run_f1', side_effect=self.fake_f1) as f1:
            return fc.run(self.root, self.out, self.code, now), f1

    def test_writes_one_row_per_pair_and_a_current_status(self):
        status, f1 = self.run_ok()
        self.assertEqual(status['state'], 'CURRENT')
        self.assertEqual(status['rows'], 6)
        self.assertEqual(status['listed_rows'], 1)
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8') as h:
            rows = list(csv.DictReader(h))
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(0 < float(r['p_f1']) < 1 for r in rows))
        self.assertTrue(all(r['train_through'] == '2026-12-16T07:59:59+00:00' and r['ratings_day'] == '2026-12-16' for r in rows))
        self.assertEqual(json.loads((self.out / 'status.json').read_text(encoding='utf-8')), status)
        self.assertIs(status['live_writes'], False)
        self.assertEqual(f1.call_args.kwargs['ratings_day'].isoformat(), '2026-12-16')

    def test_stale_or_unverified_export_fails_and_writes_no_forecast(self):
        for done, state in ((NOW - timedelta(hours=37), 'VERIFIED'), (NOW - timedelta(minutes=5), 'RUNNING')):
            self.status(done, state)
            with patch.object(fc, 'verify_frozen', return_value='c' * 64), patch.object(fc, 'run_f1', side_effect=self.fake_f1):
                with self.assertRaises(fc.StaleExportError):
                    fc.run(self.root, self.out, self.code, NOW)
            self.assertEqual(json.loads((self.out / 'status.json').read_text(encoding='utf-8'))['state'], 'FAILED')
            self.assertFalse(list(self.out.glob('2026/**/*.csv.gz')))

    def test_changed_frozen_code_fails_before_any_forecast(self):
        with patch.object(fc, 'run_f1', side_effect=self.fake_f1) as f1:
            with self.assertRaises(fc.FrozenCodeError):
                fc.run(self.root, self.out, self.code, NOW)        # empty code folder: every frozen file is missing
        f1.assert_not_called()
        self.assertEqual(json.loads((self.out / 'status.json').read_text(encoding='utf-8'))['error_type'], 'FrozenCodeError')

    def test_no_open_draw_is_a_clean_empty_run(self):
        (self.root / 'data/oncourt/today_atp.csv').write_text('tour_id,date,player1_id,player2_id,round_id,draw,result,complete,live,time\n', encoding='utf-8')
        status, f1 = self.run_ok()
        self.assertEqual((status['state'], status['rows']), ('CURRENT', 0))
        f1.assert_not_called()

    def test_a_failed_model_run_is_recorded_and_raised(self):
        with patch.object(fc, 'verify_frozen', return_value='c' * 64), patch.object(fc, 'run_f1', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                fc.run(self.root, self.out, self.code, NOW)
        saved = json.loads((self.out / 'status.json').read_text(encoding='utf-8'))
        self.assertEqual((saved['state'], saved['error_type']), ('FAILED', 'RuntimeError'))

    def test_reads_no_credentials_and_calls_no_network(self):
        source = (S / 'tennis_softbook_forecast.py').read_text(encoding='utf-8')
        for word in ('API_KEY', 'TOKEN', 'SECRET', 'requests', 'urllib', 'supabase', 'telegram'):
            self.assertNotIn(word.lower(), source.lower(), word)


@unittest.skipUnless(os.environ.get('TENNIS_F1_CODE'), 'set TENNIS_F1_CODE to the frozen F1 code folder to run the full pipeline')
class FullPipeline(unittest.TestCase):
    """End to end on a small made-up OnCourt history, through the real frozen F1 files."""

    @classmethod
    def setUpClass(cls):
        import numpy as np
        cls.tmp = tempfile.TemporaryDirectory(); root = Path(cls.tmp.name) / 'repo'; cls.root = root; cls.out = Path(cls.tmp.name) / 'out'
        oc = root / 'data/oncourt'; oc.mkdir(parents=True)
        rng = np.random.default_rng(7); n = 60; skill = rng.normal(0, 1, n)
        (oc / 'players_atp.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i+1},Player {i+1},{1990+i%12}-03-0{1+i%9},ITA\n' for i in range(n)), encoding='utf-8')
        tours, games, tid = [], [], 1
        for year in range(2012, 2027):
            for week in range(26):
                for rank in (1, 2):
                    start = datetime(year, 1, 5) + timedelta(days=14 * week)
                    if start >= datetime(2026, 12, 14):
                        continue
                    tours.append(f"{tid},{'City%d Challenger' % (week % 9) if rank == 1 else 'Open %d - Town%d' % (week, week % 7)},{1 + (week % 3)},{start:%Y-%m-%d},{rank},ITA")
                    field = rng.permutation(n)[:16] + 1
                    for rnd, day in ((4, 0), (5, 1), (9, 2), (12, 3)):
                        nxt = []
                        for a, b in zip(field[::2], field[1::2]):
                            w, l = (a, b) if rng.random() < 1 / (1 + np.exp(skill[b - 1] - skill[a - 1])) else (b, a)
                            games.append(f"{w},{l},{tid},{rnd},{rng.choice(['6-3 6-4', '7-6(4) 6-2', '4-6 6-3 6-2'])},{start + timedelta(days=day):%Y-%m-%d}")
                            nxt.append(w)
                        field = np.array(nxt)
                    tid += 1
        tours.append(f'{tid},City1 Challenger,1,2026-12-14,1,ITA'); cls.tid = tid
        (oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank,country\n' + '\n'.join(tours) + '\n', encoding='utf-8')
        (oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n' + '\n'.join(games) + '\n', encoding='utf-8')
        (oc / 'courts.csv').write_text('id,name\n1,Hard\n2,Clay\n3,I.hard\n', encoding='utf-8')
        (oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,w_w1s,w_w2s,l_w1s,l_w2s,w_svpt,l_svpt,w_ace,l_ace,w_df,l_df\n', encoding='utf-8')
        (oc / 'today_atp.csv').write_text('tour_id,date,player1_id,player2_id,round_id,draw,result,complete,live,time\n' + f'{tid},,1,2,4,1,,,,\n{tid},,3,4,4,2,,,,\n', encoding='utf-8')
        (oc / 'extraction-status.json').write_text(json.dumps({'state': 'VERIFIED', 'completed_at': (NOW - timedelta(minutes=13)).isoformat(), 'run_id': 'r1'}), encoding='utf-8')
        cls.skill = skill
        cls.status = fc.run(root, cls.out, Path(os.environ['TENNIS_F1_CODE']), NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows(self, status):
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8') as h:
            return list(csv.DictReader(h))

    def test_all_pairs_forecast_with_sane_chances_and_no_probe_rows(self):
        rows = self.rows(self.status)
        self.assertEqual(sorted((int(r['p1_id']), int(r['p2_id'])) for r in rows), [(1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)])
        self.assertTrue(all(0.01 < float(r['p_f1']) < 0.99 and int(r['tour_id']) == self.tid and r['level'] == 'Challenger' for r in rows))
        self.assertEqual(sum(int(r['listed']) for r in rows), 2)

    def test_the_stronger_player_is_favoured(self):
        for r in self.rows(self.status):
            a, b = self.skill[int(r['p1_id']) - 1], self.skill[int(r['p2_id']) - 1]
            if abs(a - b) > 1.0:
                self.assertEqual(float(r['p_f1']) > 0.5, a > b, r)

    def test_a_later_run_on_the_same_export_reuses_the_frozen_fit_and_gives_the_same_chances(self):
        again = fc.run(self.root, self.out, Path(os.environ['TENNIS_F1_CODE']), NOW + timedelta(minutes=30))
        self.assertNotEqual(again['file'], self.status['file'])
        self.assertEqual(again['train_rows_sha256'], self.status['train_rows_sha256'])
        self.assertEqual([r['p_f1'] for r in self.rows(again)], [r['p_f1'] for r in self.rows(self.status)])
        self.assertEqual(fc.verify_manifest(self.out), 2)


if __name__ == '__main__':
    unittest.main()
