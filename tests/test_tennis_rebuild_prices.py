import csv, gzip, hashlib, json, os, sys, tempfile, textwrap, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_rebuild_prices as pp

UTC = timezone.utc
NOW = datetime(2027, 1, 4, 10, 20, tzinfo=UTC)
PLAYERS = {1: 'Ada One', 2: 'Ben Two', 3: 'Cal Three', 4: 'Dan Four', 5: 'Eve Five', 6: 'Fay Six'}
TOURS = {100: ('Test Challenger', 1), 200: ('United Cup - Australia', 2), 300: ('Test International - Brisbane', 2)}
HEAD = 'tour_id,date,player1_id,player2_id,round_id,draw,result,complete,live,time\n'

# A stand-in for the private runner: same command line, same files out, made-up chances.
FAKE_RUNNER = textwrap.dedent('''
    import argparse, csv, json, os
    ap = argparse.ArgumentParser()
    for name in ('root', 'work', 'keys', 'ratings-day', 'rows', 'state', 'f1-state'):
        ap.add_argument('--' + name)
    a = ap.parse_args()
    mode = os.environ.get('FAKE_MODE', 'ok')
    keys = list(csv.DictReader(open(a.keys)))
    rows = []
    for k, key in enumerate(keys):
        p = 0.30 + 0.05 * int(key['winner_id'])
        rows.append({'key': k, 'record': 'F1', 'market': 'match_winner', 'line': '', 'side': 'p1', 'chance': p, 'cal_slope': 0.9})
        if mode == 'no_f1' and k == 0:
            rows.pop()
        for step in ((-1, 0, 1) if key['listed'] == '1' else (0,)):
            rows.append({'key': k, 'record': 'H2', 'market': 'total_games', 'line': 22.5 + step, 'side': 'over', 'chance': 0.50 - 0.10 * step, 'mean_total': 22.4})
            rows.append({'key': k, 'record': 'H2', 'market': 'games_handicap', 'line': -1.5 + step, 'side': 'p1', 'chance': 0.50 + 0.10 * step, 'mean_total': 22.4})
    if mode == 'bad_chance':
        rows[0]['chance'] = 1.2
    if mode == 'whole_line':
        rows[1]['line'] = 22
    if mode == 'unknown_record':
        rows[1]['record'] = 'X9'
    if mode == 'result_column':
        rows[0]['result'] = '6-3 6-4'
    if mode == 'crash':
        raise SystemExit('boom')
    names = sorted({c for r in rows for c in r}, key=lambda c: (c not in ('key', 'record', 'market', 'line', 'side', 'chance'), c))
    with open(a.rows, 'w', newline='') as h:
        w = csv.DictWriter(h, fieldnames=names); w.writeheader(); w.writerows(rows)
    json.dump({'train_rows_sha256': 't' * 64, 'history_sha256': 'h' * 64, 'ratings_day_seen': a.ratings_day},
              open(a.rows[:-4] + '.meta.json', 'w'))
''')


class Base(unittest.TestCase):
    today = HEAD + '100,,3,1,4,1,,,,\n100,,4,2,4,2,6-3 6-4,,,\n200,,5,6,4,1,,,,\n'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); base = Path(self.tmp.name)
        self.root, self.out, self.code = base / 'repo', base / 'out', base / 'code'
        oc = self.root / 'data/oncourt'; oc.mkdir(parents=True); self.code.mkdir()
        (oc / 'players_atp.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i},{n},1999-01-01,ITA\n' for i, n in PLAYERS.items()), encoding='utf-8')
        (oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank,country\n' + ''.join(f'{i},{n},1,2027-01-04,{r},AUS\n' for i, (n, r) in TOURS.items()), encoding='utf-8')
        (oc / 'today_atp.csv').write_text(self.today, encoding='utf-8')
        self.export(NOW - timedelta(minutes=12))
        (self.code / pp.RUNNER).write_text(FAKE_RUNNER, encoding='utf-8')
        self.pins = {pp.RUNNER: hashlib.sha256((self.code / pp.RUNNER).read_bytes()).hexdigest()}

    def tearDown(self):
        self.tmp.cleanup(); os.environ.pop('FAKE_MODE', None)

    def export(self, done, state='VERIFIED'):
        (self.root / 'data/oncourt/extraction-status.json').write_text(json.dumps({'state': state, 'completed_at': done.isoformat()}), encoding='utf-8')

    def run_job(self, now=NOW, mode='ok', **kw):
        os.environ['FAKE_MODE'] = mode
        return pp.run(self.root, self.out, self.code, now, pins=self.pins, **kw)

    def rows(self, status):
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8') as h:
            return list(csv.DictReader(h))

    def saved(self):
        return json.loads((self.out / 'status.json').read_text(encoding='utf-8'))


class Output(Base):
    def test_every_pair_gets_a_match_price_and_listed_matches_get_a_ladder(self):
        status = self.run_job(); rows = self.rows(status)
        f1 = [r for r in rows if r['record'] == 'F1']
        self.assertEqual(sorted((int(r['p1_id']), int(r['p2_id'])) for r in f1), [(1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)])
        self.assertTrue(all(r['market'] == 'match_winner' and r['line'] == '' and r['side'] == 'p1' and r['use'] == 'paper' for r in f1))
        listed = [r for r in rows if r['record'] == 'H2' and (r['p1_id'], r['p2_id']) == ('1', '3')]
        self.assertEqual(sorted(r['line'] for r in listed if r['market'] == 'total_games'), ['21.5', '22.5', '23.5'])
        other = [r for r in rows if r['record'] == 'H2' and (r['p1_id'], r['p2_id']) == ('2', '4') and r['market'] == 'total_games']
        self.assertEqual(len(other), 1)                       # 2 v 4 has a result already: not a listed match
        self.assertEqual(status['rows'], len(rows)); self.assertEqual(status['by_record'], {'F1': 6, 'H2': 16})
        self.assertEqual(status['listed_matches'], 1)

    def test_team_events_and_short_set_finals_are_left_to_the_old_models(self):
        # Laver Cup plays a 10-point match tiebreak for a third set; Next Gen Finals plays short sets.
        tours = {i: {'name': n} for i, n in enumerate(('Laver Cup - London', 'Next Gen ATP Finals - Jeddah', 'United Cup - Australia',
                                                       'Nitto ATP Finals - Turin', 'Brisbane International'))}
        keep, skipped = pp.split_skipped(tours)
        self.assertEqual(sorted(t['name'] for t in keep.values()), ['Brisbane International', 'Nitto ATP Finals - Turin'])
        self.assertEqual(len(skipped), 3)

    def test_united_cup_is_left_to_the_old_models(self):
        status = self.run_job()
        self.assertFalse([r for r in self.rows(status) if r['tour_id'] == '200'])
        self.assertEqual(status['tournaments'], 1)
        self.assertEqual(status['skipped_tournaments'], ['United Cup - Australia'])

    def test_total_chances_above_58_percent_either_side_are_low_trust(self):
        rows = self.rows(self.run_job())
        flag = {r['line']: r['low_trust'] for r in rows if r['market'] == 'total_games' and (r['p1_id'], r['p2_id']) == ('1', '3')}
        self.assertEqual(flag, {'21.5': '1', '22.5': '0', '23.5': '1'})        # over 60%, 50%, 40%
        self.assertTrue(all(r['low_trust'] == '0' for r in rows if r['market'] != 'total_games'))

    def test_the_58_percent_edge_itself_is_not_flagged(self):
        self.assertEqual(pp.low_trust('H2', 'total_games', 0.58), 0)
        self.assertEqual(pp.low_trust('H2', 'total_games', 0.42), 0)
        self.assertEqual(pp.low_trust('H2', 'total_games', 0.5801), 1)
        self.assertEqual(pp.low_trust('H2', 'total_games', 0.4199), 1)
        self.assertEqual(pp.low_trust('F1', 'match_winner', 0.95), 0)

    def test_handicaps_are_paper_rows_like_the_other_markets(self):
        status = self.run_job()
        rows = self.rows(status)
        self.assertTrue(any(r['market'] == 'games_handicap' for r in rows))
        self.assertEqual({r['use'] for r in rows}, {'paper'})
        self.assertEqual(status['record_only_rows'], 0)

    def test_fair_odds_are_one_over_the_chance(self):
        for r in self.rows(self.run_job()):
            self.assertAlmostEqual(float(r['fair_odds']), 1 / float(r['chance']), places=2)

    def test_clock_and_stamps_are_on_every_row(self):
        status = self.run_job()
        for r in self.rows(status):
            self.assertEqual((r['ratings_day'], r['train_through'], r['generated_at']), ('2027-01-04', '2027-01-04T07:59:59+00:00', '2027-01-04T10:20:00+00:00'))
            self.assertEqual((r['code_sha256'], r['state_sha256']), (status['code_sha256'], status['state_sha256']))
            self.assertLess(r['train_through'], r['generated_at'])

    def test_extra_runner_columns_are_kept_as_notes(self):
        rows = self.rows(self.run_job())
        self.assertEqual(json.loads(next(r for r in rows if r['record'] == 'F1')['notes']), {'cal_slope': 0.9})
        self.assertEqual(json.loads(next(r for r in rows if r['record'] == 'H2')['notes']), {'mean_total': 22.4})

    def test_no_result_or_bookmaker_price_column(self):
        self.assertFalse({'result', 'score', 'winner', 'price', 'odds', 'stake', 'bookmaker'} & set(pp.FIELDS))

    def test_the_runner_gets_the_ratings_day_and_the_shared_f1_folder(self):
        shared = Path(self.tmp.name) / 'shared'
        with patch.object(pp, 'run_models', wraps=pp.run_models) as models:
            self.run_job(f1_state=shared)
        self.assertEqual(models.call_args.kwargs['ratings_day'].isoformat(), '2027-01-04')
        self.assertEqual(models.call_args.kwargs['f1_state'], shared)

    def test_old_work_folders_left_by_a_killed_run_are_cleared(self):
        self.out.mkdir(parents=True, exist_ok=True)
        old, recent = self.out / 'work-old', self.out / 'work-recent'
        for d in (old, recent):
            d.mkdir(); (d / 'big.pkl').write_bytes(b'x')
        stamp = (NOW - timedelta(hours=7)).timestamp(); os.utime(old, (stamp, stamp))
        stamp = (NOW - timedelta(hours=1)).timestamp(); os.utime(recent, (stamp, stamp))
        self.run_job()
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())          # could belong to a run still going

    def test_work_files_are_removed(self):
        self.run_job()
        self.assertFalse(list(self.out.glob('work-*')))


class Manifest(Base):
    def test_two_runs_chain_and_verify(self):
        a = self.run_job(); b = self.run_job(NOW + timedelta(hours=12, minutes=25))
        self.assertNotEqual(a['file'], b['file'])
        self.assertGreaterEqual(pp.verify_manifest(self.out), 2)
        self.assertTrue(a['file'].endswith('2027/01/04/1020-prices.csv.gz'))

    def test_a_changed_file_fails_verification(self):
        a = self.run_job()
        (self.out / a['file']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            pp.verify_manifest(self.out)

    def test_a_file_is_never_replaced(self):
        a = self.run_job(); before = (self.out / a['file']).read_bytes()
        self.run_job(mode='ok')
        self.assertEqual((self.out / a['file']).read_bytes(), before)
        self.assertEqual(pp.verify_manifest(self.out), 1)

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
        self.export(NOW - timedelta(hours=37)); self.fails(pp.StaleExportError)
        self.export(NOW - timedelta(minutes=5), 'RUNNING'); self.fails(pp.StaleExportError)

    def test_a_changed_or_missing_private_file_stops_the_run_before_any_model_code(self):
        (self.code / pp.RUNNER).write_text(FAKE_RUNNER + '\n# edited\n', encoding='utf-8')
        with patch.object(pp, 'run_models') as models:
            self.assertEqual(self.fails(pp.FrozenCodeError)['error_type'], 'FrozenCodeError')
        models.assert_not_called()

    def test_bad_runner_rows(self):
        for mode in ('bad_chance', 'whole_line', 'unknown_record', 'result_column', 'no_f1'):
            self.assertEqual(self.fails(pp.RowError, mode)['error_type'], 'RowError', mode)

    def test_a_runner_crash_is_recorded_and_raised(self):
        self.assertEqual(self.fails(RuntimeError, 'crash')['error_type'], 'RuntimeError')

    def test_no_open_draw_is_a_clean_empty_run(self):
        (self.root / 'data/oncourt/today_atp.csv').write_text(HEAD + '200,,5,6,4,1,,,,\n', encoding='utf-8')
        with patch.object(pp, 'run_models') as models:
            status = self.run_job()
        models.assert_not_called()
        self.assertEqual((status['state'], status['rows'], status['file']), ('CURRENT', 0, ''))


class Safety(unittest.TestCase):
    def test_reads_no_credentials_calls_no_network_sends_no_alert(self):
        source = (S / 'tennis_rebuild_prices.py').read_text(encoding='utf-8').lower()
        for word in ('api_key', 'token', 'secret', 'requests', 'urllib', 'http', 'supabase', 'telegram', 'socket'):
            self.assertNotIn(word, source, word)

    def test_every_private_file_is_pinned_by_a_full_sha256(self):
        self.assertIn(pp.RUNNER, pp.PINS)
        self.assertTrue(set(pp.sb.FROZEN) < set(pp.PINS))
        self.assertTrue(all(len(v) == 64 and set(v) <= set('0123456789abcdef') for v in pp.PINS.values()))

    def test_status_says_nothing_live_reads_it(self):
        self.assertIs(pp.STATUS_BASE['live_writes'], False)
        self.assertIs(pp.STATUS_BASE['alerts'], False)


@unittest.skipUnless(os.environ.get('TENNIS_REBUILD_CODE'), 'set TENNIS_REBUILD_CODE to the private frozen code folder to run the full pipeline')
class FullPipeline(unittest.TestCase):
    """End to end on a small made-up OnCourt history, through the real private files."""

    @classmethod
    def setUpClass(cls):
        import numpy as np
        cls.tmp = tempfile.TemporaryDirectory(); root = Path(cls.tmp.name) / 'repo'; cls.root = root; cls.out = Path(cls.tmp.name) / 'out'
        oc = root / 'data/oncourt'; oc.mkdir(parents=True)
        rng = np.random.default_rng(7); n = 60; skill = rng.normal(0, 1, n)
        (oc / 'players_atp.csv').write_text('id,name,birthdate,country\n' + ''.join(f'{i+1},Player {i+1},{1990+i%12}-03-0{1+i%9},ITA\n' for i in range(n)), encoding='utf-8')
        tours, games, stats, tid = [], [], [], 1
        scores = {'6-3 6-4': 19, '7-6(4) 6-2': 21, '4-6 6-3 6-2': 27, '6-4 3-6 7-5': 31}
        for year in range(2012, 2027):
            for week in range(26):
                for rank in (1, 2):
                    start = datetime(year, 1, 5) + timedelta(days=14 * week)
                    tours.append(f"{tid},{'City%d Challenger' % (week % 9) if rank == 1 else 'Open %d - Town%d' % (week, week % 7)},{1 + (week % 3)},{start:%Y-%m-%d},{rank},ITA")
                    field = rng.permutation(n)[:16] + 1
                    for rnd, day in ((4, 0), (5, 1), (9, 2), (12, 3)):
                        nxt = []
                        for a, b in zip(field[::2], field[1::2]):
                            w, l = (a, b) if rng.random() < 1 / (1 + np.exp(skill[b - 1] - skill[a - 1])) else (b, a)
                            score = rng.choice(list(scores)); pts = scores[score] * 3
                            games.append(f"{w},{l},{tid},{rnd},{score},{start + timedelta(days=day):%Y-%m-%d}")
                            stats.append(f'{w},{l},{tid},{rnd},{int(pts*.48)},{int(pts*.20)},{int(pts*.42)},{int(pts*.19)},{pts},{pts},{rng.integers(1, 9)},{rng.integers(1, 9)},2,3')
                            nxt.append(w)
                        field = np.array(nxt)
                    tid += 1
        tours.append(f'{tid},City1 Challenger,1,2027-01-04,1,ITA'); cls.tid = tid
        (oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank,country\n' + '\n'.join(tours) + '\n', encoding='utf-8')
        (oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n' + '\n'.join(games) + '\n', encoding='utf-8')
        (oc / 'courts.csv').write_text('id,name\n1,Hard\n2,Clay\n3,I.hard\n', encoding='utf-8')
        (oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,w_w1s,w_w2s,l_w1s,l_w2s,w_svpt,l_svpt,w_ace,l_ace,w_df,l_df\n' + '\n'.join(stats) + '\n', encoding='utf-8')
        (oc / 'today_atp.csv').write_text(HEAD + f'{tid},,1,2,4,1,,,,\n{tid},,3,4,4,2,,,,\n', encoding='utf-8')
        (oc / 'extraction-status.json').write_text(json.dumps({'state': 'VERIFIED', 'completed_at': (NOW - timedelta(minutes=13)).isoformat()}), encoding='utf-8')
        cls.skill = skill; cls.code = Path(os.environ['TENNIS_REBUILD_CODE'])
        cls.status = pp.run(root, cls.out, cls.code, NOW)             # the first run of a new year: no 2027 result exists yet

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows(self, status):
        with gzip.open(self.out / status['file'], 'rt', encoding='utf-8') as h:
            return list(csv.DictReader(h))

    def test_first_run_of_a_new_year_prices_every_pair(self):
        rows = self.rows(self.status)
        f1 = [r for r in rows if r['record'] == 'F1']
        self.assertEqual(sorted((int(r['p1_id']), int(r['p2_id'])) for r in f1), [(1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)])
        self.assertTrue(all(0.01 < float(r['chance']) < 0.99 for r in f1))
        self.assertTrue(all(0.01 <= float(r['chance']) <= 0.99 for r in rows))       # ladder ends are capped at 1% and 99%
        for market in ('total_games', 'games_handicap'):
            self.assertEqual(len({(r['p1_id'], r['p2_id']) for r in rows if r['market'] == market}), 6, market)

    def test_an_unlisted_pair_gets_five_total_lines_and_five_handicap_lines(self):
        """Overnight matches are listed only after they start, so the evening file is their last forecast."""
        rows = [r for r in self.rows(self.status) if (r['p1_id'], r['p2_id']) == ('1', '3')]
        self.assertEqual({r['listed'] for r in rows}, {'0'})
        lines = sorted(float(r['line']) for r in rows if r['market'] == 'total_games')
        self.assertEqual([b - a for a, b in zip(lines, lines[1:])], [1.0] * 4)
        handicaps = sorted(float(r['line']) for r in rows if r['market'] == 'games_handicap')
        self.assertEqual([b - a for a, b in zip(handicaps, handicaps[1:])], [1.0] * 4)
        chances = [float(r['chance']) for r in sorted((r for r in rows if r['market'] == 'games_handicap'), key=lambda r: float(r['line']))]
        self.assertEqual(chances, sorted(chances))                                   # more games in hand, a higher chance to cover

    def test_the_runner_is_the_one_that_saves_what_the_market_derived_record_needs(self):
        self.assertEqual(pp.RUNNER, 'live_prices_v5.py')

    def test_every_h2_row_carries_the_pairs_starting_log_odds_and_serve_levels(self):
        """Saved at forecast time, inside the hash-chained file, so a later scorer never has to rebuild them."""
        import math
        rows = self.rows(self.status)
        f1 = {(r['p1_id'], r['p2_id']): float(r['chance']) for r in rows if r['record'] == 'F1'}
        h2 = [r for r in rows if r['record'] == 'H2']
        self.assertTrue(h2)
        for r in h2:
            note = json.loads(r['notes'])
            self.assertEqual(note['ref_group'], 'CH')
            self.assertAlmostEqual(note['start_logit'], math.log(f1[r['p1_id'], r['p2_id']] / (1 - f1[r['p1_id'], r['p2_id']])), places=4)
            self.assertTrue(0.4 < note['serve_level'] < 0.9 and 0.4 < note['serve_level_speed'] < 0.9, note)
        self.assertTrue(all('start_logit' not in (r['notes'] or '') for r in rows if r['record'] == 'F1'))
        one = {json.dumps({k: json.loads(r['notes'])[k] for k in ('start_logit', 'serve_level', 'serve_level_speed')}) for r in h2 if (r['p1_id'], r['p2_id']) == ('1', '2')}
        self.assertEqual(len(one), 1)                                               # the same on every line of a pair

    def test_the_reference_matches_of_the_year_are_frozen_once_with_their_hash(self):
        import pandas as pd
        path = self.out / 'frozen' / 'h2-reference-2027.pkl'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), path.with_suffix('.sha256').read_text(encoding='utf-8').strip())
        ref = pd.read_pickle(path)
        self.assertEqual(list(ref.columns), ['grp', 'bo5', 'yr', 'z', 'L', 'L2', 'm', 't'])
        self.assertEqual((int(ref.yr.min()), int(ref.yr.max())), (2018, 2026))      # completed matches of 2018 to last year, never this year's
        before = path.read_bytes()
        pp.run(self.root, self.out, self.code, NOW + timedelta(minutes=45))
        self.assertEqual(path.read_bytes(), before)

    def test_the_reference_hash_is_part_of_the_state_stamp_on_every_row(self):
        seen, real = [], pp.sb.digest
        with patch.object(pp.sb, 'digest', side_effect=lambda x: (seen.append(x), real(x))[1]):
            pp.run(self.root, self.out, self.code, NOW + timedelta(minutes=40))
        states = [x for x in seen if isinstance(x, dict) and 'fit_year' in x]
        mark = (self.out / 'frozen' / 'h2-reference-2027.sha256').read_text(encoding='utf-8').strip()
        self.assertEqual([x.get('reference_sha256') for x in states], [mark])

    def test_this_years_results_never_enter_the_reference_matches(self):
        """A run later in the year, with its own fresh folder: the frozen reference still ends with last year."""
        import pandas as pd, shutil
        games = self.root / 'data/oncourt/games_atp.csv'; keep = games.read_text(encoding='utf-8'); out = Path(self.tmp.name) / 'out-later'
        try:
            games.write_text(keep + f'5,6,{self.tid},4,6-3 6-4,2027-01-04\n7,8,{self.tid},4,6-4 6-4,2027-01-04\n', encoding='utf-8')
            pp.run(self.root, out, self.code, NOW)
            ref = pd.read_pickle(out / 'frozen' / 'h2-reference-2027.pkl')
            self.assertEqual(int(ref.yr.max()), 2026)
        finally:
            games.write_text(keep, encoding='utf-8'); shutil.rmtree(out, ignore_errors=True)

    def test_a_changed_reference_file_stops_the_run(self):
        path = self.out / 'frozen' / 'h2-reference-2027.pkl'
        keep = path.read_bytes()
        try:
            path.write_bytes(keep + b'x')
            with self.assertRaises(RuntimeError):
                pp.run(self.root, self.out, self.code, NOW + timedelta(minutes=50))
        finally:
            path.write_bytes(keep)
            pp.run(self.root, self.out, self.code, NOW + timedelta(minutes=55))     # leaves a good status behind

    def test_the_stronger_player_is_favoured(self):
        for r in self.rows(self.status):
            a, b = self.skill[int(r['p1_id']) - 1], self.skill[int(r['p2_id']) - 1]
            if r['record'] == 'F1' and abs(a - b) > 1.0:
                self.assertEqual(float(r['chance']) > 0.5, a > b, r)

    def test_total_ladders_fall_as_the_line_rises_and_centre_near_even(self):
        rows = [r for r in self.rows(self.status) if r['market'] == 'total_games' and (r['p1_id'], r['p2_id']) == ('1', '2')]
        ladder = sorted((float(r['line']), float(r['chance'])) for r in rows)
        self.assertGreater(len(ladder), 3)
        self.assertEqual([c for _, c in ladder], sorted((c for _, c in ladder), reverse=True))
        self.assertLess(min(abs(c - 0.5) for _, c in ladder), 0.15)

    def test_a_later_run_reuses_the_frozen_state_and_gives_the_same_prices(self):
        again = pp.run(self.root, self.out, self.code, NOW + timedelta(minutes=30))
        self.assertEqual(again['state_sha256'], self.status['state_sha256'])
        pick = lambda s: [(r['record'], r['market'], r['p1_id'], r['p2_id'], r['line'], r['chance']) for r in self.rows(s)]
        self.assertEqual(pick(again), pick(self.status))
        self.assertGreaterEqual(pp.verify_manifest(self.out), 2)


if __name__ == '__main__':
    unittest.main()
