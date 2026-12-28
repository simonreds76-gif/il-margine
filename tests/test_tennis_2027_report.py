import argparse, csv, gzip, hashlib, io, json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_2027_report as rp

UTC = timezone.utc
NOW = datetime(2027, 1, 20, 10, 40, tzinfo=UTC)


def bet(start, status, profit=None, odds=3.0, chance=.4, tour=1, **more):
    return {'start': start, 'status': status, 'profit': profit, 'odds': odds, 'chance': chance, 'tour': tour, **more}


class Record(unittest.TestCase):
    def test_figures_and_the_curve_agree(self):
        r = rp.record('x', 'X', 'live', [bet('2027-01-05T03:00:00Z', 'win', 2.0), bet('2027-01-05T09:00:00Z', 'loss', -1.0, tour=2),
                                         bet('2027-01-07T03:00:00Z', 'loss', -1.0, chance=.3), bet('2027-01-08T03:00:00Z', 'pending'), bet('2027-01-08T03:00:00Z', 'void')])
        self.assertEqual((r['bets'], r['settled'], r['wins'], r['losses'], r['pending'], r['void'], r['tournaments']), (5, 3, 1, 2, 1, 1, 2))
        self.assertEqual((r['profit'], r['roi'], r['expected_wins'], r['average_odds']), (0.0, 0.0, 1.1, 3.0))
        self.assertEqual(r['days'], [{'date': '2027-01-05', 'profit': 1.0, 'cumulative': 1.0, 'settled': 2}, {'date': '2027-01-07', 'profit': -1.0, 'cumulative': 0.0, 'settled': 1}])

    def test_no_bets_has_no_roi(self):
        r = rp.record('x', 'X', 'live', [])
        self.assertEqual((r['settled'], r['roi'], r['profit'], r['days']), (0, None, 0.0, []))


class DoubleFaults(unittest.TestCase):
    row = {'test': 'player', 'start_utc': '2027-01-05T03:00:00+00:00', 'tour_id': '100', 'p1_id': '1', 'p2_id': '2', 'player': 'Ada One', 'opponent': 'Ben Two', 'line': '2.5', 'price': '2.9',
           'chance': '0.4', 'later_price': '2.7', 'status': 'settled', 'won': '1', 'profit': '1.9', 'count': '4', 'result': '6-3 6-4', 'tournament': 'Brisbane'}

    def test_ledger_rows_become_bets(self):
        rows = [self.row, {**self.row, 'status': 'settled', 'won': '0', 'profit': '-1.0', 'count': '1'}, {**self.row, 'status': 'pending', 'won': '', 'profit': '', 'count': ''},
                {**self.row, 'status': 'void', 'won': '', 'profit': ''}, {**self.row, 'status': 'not_played', 'won': '', 'profit': '', 'count': ''}]
        got = rp.double_fault_bets(rows, {1: 'Ada One', 2: 'Ben Two'})
        self.assertEqual([b['status'] for b in got], ['win', 'loss', 'pending', 'void', 'other'])
        self.assertEqual((got[0]['match'], got[0]['pick'], got[0]['count'], got[0]['later']), ('Ada One v Ben Two', 'Ada One over 2.5', 4, 2.7))

    def test_a_match_total_is_named_from_the_player_ids(self):
        b = rp.double_fault_bets([{**self.row, 'test': 'match', 'player': '', 'opponent': ''}], {1: 'Ada One', 2: 'Ben Two'})[0]
        self.assertEqual((b['match'], b['pick']), ('Ada One v Ben Two', 'Match over 2.5'))


class MatchModels(unittest.TestCase):
    row = {'tour_id': 9, 'p1': 'Ada One', 'p2': 'Ben Two', 'p1_id': 1, 'p2_id': 2, 'market': 'match_winner', 'group': 'ATP 250', 'tournament': 'Brisbane', 'kickoff': '2027-01-05T03:00:00+00:00', 'status': 'settled',
           'chance': .3, 'pick': 'p2', 'price': 1.6, 'close_price': 1.5, 'won': True, 'profit': .6, 'result': '6-3 6-4', 'line': None}

    def test_only_picks_and_the_chance_of_the_side_backed(self):
        got = rp.match_model_bets([self.row, {**self.row, 'pick': None}], 'match_winner')
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]['pick'], got[0]['chance'], got[0]['status'], got[0]['tier']), ('Ben Two', .7, 'win', 'ATP'))

    def test_total_games_side_line_push_and_challenger(self):
        got = rp.match_model_bets([{**self.row, 'market': 'total_games', 'group': 'Challenger', 'pick': 'under', 'line': 22.0, 'status': 'push', 'won': None, 'profit': 0.0}], 'total_games')
        self.assertEqual((got[0]['pick'], got[0]['status'], got[0]['tier']), ('Under 22', 'void', 'Challenger'))

    def test_recent_rows_replace_old_ones_and_older_rows_stay(self):
        old = [{**self.row, 'kickoff': '2027-01-05T03:00:00+00:00'}, {**self.row, 'kickoff': '2027-01-18T03:00:00+00:00', 'status': 'pending'}]
        new = [{**self.row, 'kickoff': '2027-01-18T03:00:00+00:00', 'status': 'settled'}]
        got = rp.merge_ledger(old, new, datetime(2027, 1, 13, tzinfo=UTC))
        self.assertEqual([(r['kickoff'][:10], r['status']) for r in got], [('2027-01-05', 'settled'), ('2027-01-18', 'settled')])


class Trim(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def paper(self, name, rows, day='2027-01-18T10:00:00+00:00'):
        head = ['generated_at', 'tour_id', 'p1_id', 'p2_id', 'listed', 'market']
        t = io.StringIO(); w = csv.writer(t); w.writerow(head); w.writerows([[day, *r] for r in rows]); raw = gzip.compress(t.getvalue().encode())
        src = self.base / 'src'; src.mkdir(exist_ok=True); (src / name).write_bytes(raw)
        with (src / 'manifest.jsonl').open('a') as h:
            h.write(json.dumps({'file': name, 'sha256': hashlib.sha256(raw).hexdigest(), 'generated_at': day}) + '\n')
        return src

    def test_keeps_every_row_of_a_pair_that_was_listed_or_played_and_drops_the_rest(self):
        src = self.paper('a.csv.gz', [[9, 1, 2, 0, 'match_winner'], [9, 1, 3, 0, 'match_winner'], [9, 4, 5, 0, 'match_winner']])
        self.paper('b.csv.gz', [[9, 1, 2, 1, 'match_winner'], [9, 1, 3, 0, 'match_winner']])
        self.paper('old.csv.gz', [[9, 1, 2, 1, 'match_winner']], day='2027-01-02T10:00:00+00:00')
        rp.trim_paper(src, self.base / 'dst', {(9, 4, 5)}, datetime(2027, 1, 10, tzinfo=UTC))
        rows = {}
        for line in (self.base / 'dst/manifest.jsonl').read_text().splitlines():
            m = json.loads(line); raw = (self.base / 'dst' / m['file']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), m['sha256'])
            rows[m['file']] = [(r['p1_id'], r['p2_id']) for r in csv.DictReader(io.StringIO(gzip.decompress(raw).decode()))]
        self.assertEqual(rows, {'a.csv.gz': [('1', '2'), ('4', '5')], 'b.csv.gz': [('1', '2')]})

    def test_a_changed_paper_file_is_refused(self):
        src = self.paper('a.csv.gz', [[9, 1, 2, 1, 'match_winner']]); (src / 'a.csv.gz').write_bytes(gzip.compress(b'x'))
        with self.assertRaises(ValueError):
            rp.trim_paper(src, self.base / 'dst', set(), datetime(2027, 1, 10, tzinfo=UTC))

    def test_oncourt_copy_holds_only_recent_matches_and_their_stats(self):
        oc = self.base / 'oc'; oc.mkdir()
        (oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n1,2,7,4,6-0 6-0,2026-05-01\n1,2,9,4,6-3 6-4,2027-01-05\n')
        (oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,w_df\n1,2,7,4,1\n1,2,9,4,3\n')
        for n in ('players_atp.csv', 'tours_atp.csv'):
            (oc / n).write_text('id,name\n1,A\n')
        played = rp.trim_oncourt(oc, self.base / 'small', '2026-12-28')
        self.assertEqual(played, {(9, 1, 2)})
        self.assertEqual((self.base / 'small/stat_atp.csv').read_text().splitlines(), ['winner_id,loser_id,tour_id,round_id,w_df', '1,2,9,4,3'])
        self.assertEqual(len((self.base / 'small/games_atp.csv').read_text().splitlines()), 2)


class Refresh(unittest.TestCase):
    def test_match_models_are_scored_in_the_evening_run_and_in_the_morning_only_if_an_evening_was_missed(self):
        evening, morning = datetime(2027, 1, 20, 22, 40, tzinfo=UTC), datetime(2027, 1, 21, 10, 15, tzinfo=UTC)
        self.assertTrue(rp.refresh_due(evening - timedelta(hours=24), evening))
        self.assertFalse(rp.refresh_due(evening, morning))
        self.assertTrue(rp.refresh_due(evening - timedelta(hours=24), morning))
        self.assertFalse(rp.refresh_due(evening - timedelta(minutes=30), evening))
        self.assertTrue(rp.refresh_due(datetime(2027, 6, 1, 21, 40, tzinfo=UTC), datetime(2027, 6, 2, 21, 40, tzinfo=UTC)))    # 22:40 in summer time


class WholeRun(unittest.TestCase):
    def test_every_part_runs_and_the_womens_rows_reach_the_report(self):
        row = {'market': 'match_odds', 'tour': 'WTA 125', 'tour_id': 5, 'tournament': 'Town', 'kickoff': '2027-01-19T03:00:00+00:00', 'p1_id': 10, 'p2_id': 20, 'p1': 'Ada One', 'p2': 'Bea Two', 'side': 'A', 'line': None,
               'odds': 2.1, 'chance': .55, 'result': 'completed', 'outcome': 'A', 'profit': 1.1}
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); oc = base / 'oncourt'; oc.mkdir()
            (oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n'); (oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id\n')
            for n in ('players_atp.csv', 'tours_atp.csv'):
                (oc / n).write_text('id,name\n')
            (base / 'past.json').write_text('{}')
            for n in ('df', 'paper', 'women'):
                (base / n).mkdir(); (base / n / 'status.json').write_text(json.dumps({'state': 'CURRENT', 'checked_at': '2027-01-20T10:10:00+00:00', 'pairs': 4, 'listed_matches': 2}))
            args = argparse.Namespace(out=base / 'out', past=base / 'past.json', df_forecasts=base / 'df', paper_prices=base / 'paper', review=base / 'review.py', women_status=base / 'women/status.json', women_code=base / 'code', oncourt=oc, no_upload=True)
            with mock.patch.object(rp.women, 'score', return_value=[row]) as score, mock.patch.object(rp, 'score_match_models', return_value=[]):
                report = rp.run(args, NOW)
        self.assertEqual([m['problem'] for m in report['models']], [None] * 5)
        self.assertEqual([m['forecast']['state'] for m in report['models']], ['CURRENT'] * 5)
        self.assertEqual([(b['record'], b['pick'], b['status']) for b in report['bets']], [('w1-125', 'Ada One', 'win')])
        self.assertEqual(score.call_args.args[:2], (base / 'code', base / 'women'))


class Report(unittest.TestCase):
    past = {'records': [{'model': 'ad1', **rp.record('ad1-past-player', 'Player double faults', 'past', [bet('2026-08-05T03:00:00Z', 'win', 2.0)])}]}

    def build(self, **k):
        base = dict(now=NOW, statuses={}, past=self.past, df=([], {}), match_rows=[], problems={}, previous=None)
        return rp.build(**{**base, **k})

    def test_a_live_bet_keeps_the_time_it_was_first_seen(self):
        row = {'market': 'total_games', 'pick': 'over', 'chance': .6, 'status': 'pending', 'won': None, 'p1': 'A', 'p2': 'B', 'line': 22.5, 'kickoff': '2027-01-21T03:00:00+00:00', 'profit': None, 'price': 1.9, 'tour_id': 7, 'close_price': None, 'group': 'ATP main'}
        first = self.build(match_rows=[row])
        later = self.build(match_rows=[{**row, 'kickoff': '2027-01-21T05:00:00+00:00'}, {**row, 'p2': 'C'}], previous=first, now=NOW + timedelta(hours=12))
        self.assertEqual({b['match']: b['seen'] for b in later['bets']}, {'A v B': NOW.isoformat(), 'A v C': (NOW + timedelta(hours=12)).isoformat()})

    def test_all_five_models_are_there_with_past_and_live_kept_apart(self):
        r = self.build()
        self.assertEqual((r['version'], [m['id'] for m in r['models']]), ('tennis-2027-1', ['ad1', 'f1', 'h2', 'w1', 't1']))
        ad1 = r['models'][0]
        self.assertEqual([x['kind'] for x in ad1['records']], ['live', 'live', 'past'])
        self.assertEqual((ad1['records'][2]['settled'], ad1['records'][2]['profit']), (1, 2.0))
        self.assertEqual(r['bets'], [])                          # past tests show figures and a graph, never a list of old bets
        self.assertEqual((ad1['records'][0]['target'], ad1['records'][0]['word']), ({'bets': 300, 'tournaments': 20, 'date': '2027-07-31'}, None))      # shown before the first bet

    def test_the_registered_word_and_counts_come_from_the_scorer(self):
        summary = {'tests': {'player': {'word': 'RUNNING', 'verdict_at': 300, 'tournaments_needed': 20, 'final_date': '2027-07-31'}}}
        live = self.build(df=([{**DoubleFaults.row}], summary))['models'][0]['records'][0]
        self.assertEqual((live['word'], live['target'], live['settled']), ('RUNNING', {'bets': 300, 'tournaments': 20, 'date': '2027-07-31'}, 1))

    def test_a_model_that_could_not_be_scored_keeps_its_last_figures_and_says_so(self):
        first = self.build(match_rows=[MatchModels.row])
        second = self.build(problems={'f1': 'TimeoutError', 'h2': 'TimeoutError'}, previous=first)
        f1 = second['models'][1]
        self.assertEqual((f1['records'][0]['settled'], f1['problem']), (1, 'TimeoutError'))
        self.assertIsNone(first['models'][1]['problem'])
        self.assertEqual([b['model'] for b in second['bets']], ['f1'])

    def test_forecast_status_is_passed_on(self):
        r = self.build(statuses={'ad1': {'state': 'CURRENT', 'checked_at': '2027-01-20T10:10:00+00:00', 'pairs': 40, 'listed_matches': 12}})
        self.assertEqual(r['models'][0]['forecast'], {'state': 'CURRENT', 'checked_at': '2027-01-20T10:10:00+00:00', 'pairs': 40, 'listed_matches': 12})
        self.assertIsNone(r['models'][3]['forecast'])


class Safety(unittest.TestCase):
    def test_a_public_bucket_is_refused_before_anything_is_sent(self):
        sent = []
        def fake(method, path, body=None, headers=None):
            sent.append((method, path)); return {'public': True}
        with self.assertRaises(PermissionError):
            rp.upload({'x': 1}, fake)
        self.assertEqual([m for m, _ in sent], ['GET'])

    def test_private_bucket_gets_one_file(self):
        sent = []
        def fake(method, path, body=None, headers=None):
            sent.append((method, path, headers)); return {'public': False}
        rp.upload({'x': 1}, fake)
        self.assertEqual([(m, p) for m, p, _ in sent], [('GET', f'bucket/{rp.BUCKET}'), ('POST', f'object/{rp.BUCKET}/{rp.PATH}')])
        self.assertEqual(sent[1][2]['x-upsert'], 'true')

    def test_no_telegram_and_no_result_number_in_the_public_file(self):
        source = (S / 'tennis_2027_report.py').read_text(encoding='utf-8').lower()
        for word in ('telegram', 'roi_pct', 'sackmann', 'print(key'):
            self.assertNotIn(word, source)


if __name__ == '__main__':
    unittest.main()
