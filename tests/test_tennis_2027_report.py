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

    def test_a_handicap_pick_names_the_player_and_his_own_line(self):
        row = {**self.row, 'market': 'games_handicap_bet365', 'pick': 'p1', 'line': -2.5, 'chance': .55, 'price': 2.05, 'won': False, 'profit': -1.0, 'close_price': None}
        got = rp.match_model_bets([row, {**row, 'pick': 'p2', 'won': True, 'profit': .8, 'price': 1.8}, {**row, 'status': 'push', 'won': None, 'profit': 0.0}, {**row, 'pick': None},
                                   {**row, 'market': 'games_handicap'}], 'games_handicap_bet365')
        self.assertEqual([(b['pick'], b['chance'], b['status'], b['odds'], b['line']) for b in got],
                         [('Ada One -2.5', .55, 'loss', 2.05, -2.5), ('Ben Two +2.5', .45, 'win', 1.8, 2.5), ('Ada One -2.5', .55, 'void', 2.05, -2.5)])
        self.assertEqual([b['pick'] for b in rp.match_model_bets([{**row, 'market': 'games_handicap'}], 'games_handicap')], ['Ada One -2.5'])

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


FAKE_REVIEW = """
import json, os
CALLS = []
def load_paper(folder): return [{'market': 'x'}], []
def load_oncourt(folder): return {}, {}, [], set()
def fetch_pinnacle(since): return []
def row(market, kickoff, **more): return {'tour_id': 9, 'p1_id': 1, 'p2_id': 2, 'p1': 'Ada One', 'p2': 'Ben Two', 'market': market, 'group': 'Challenger', 'tournament': 'Town', 'kickoff': kickoff, 'status': 'pending',
                                         'chance': .6, 'pick': 'p1', 'price': 2.0, 'close_price': None, 'won': None, 'profit': None, 'result': '', 'line': -2.5, **more}
def score(paper, captures, games, players, tours, nonplayed, since=None%(arg)s):
    %(body)s
    return [row('total_games', '2027-01-19T03:00:00+00:00', pick='over', line=22.5)], []
%(first)s
"""
WITH_HANDICAPS = {'arg': ', handicaps=None', 'body': "handicaps.append(row('games_handicap', '2027-01-19T03:00:00+00:00', left=''))",
                  'first': """def score_first_handicaps(matches, paper, soft):
    json.dump({'matches': len(matches), 'soft': [(r['captured_at'], r['bookmaker'], r['market']) for r in soft]}, open(os.environ['FAKE_SEEN'], 'w'))
    if os.environ.get('FAKE_FAIL'):
        raise RuntimeError('no')
    return [row('games_handicap_bet365', '2027-01-19T03:00:00+00:00')], {}
def score_first_totals(ledger, paper, soft):
    if os.environ.get('FAKE_SEEN_TOTALS'):
        json.dump({'ledger': [r['market'] for r in ledger], 'soft': [(r['captured_at'], r['bookmaker'], r['market']) for r in soft]}, open(os.environ['FAKE_SEEN_TOTALS'], 'w'))
    if os.environ.get('FAKE_FAIL_TOTALS'):
        raise RuntimeError('no')
    if not os.environ.get('FAKE_TOTALS'):
        return [], {}
    return [row('total_games', '2027-01-19T03:00:00+00:00', pick='under', line=21.5, price=1.9), row('total_games', '2027-01-19T05:00:00+00:00', pick=None)], {'line not in the paper file': 1}"""}


class Handicaps(unittest.TestCase):
    """The private scorer's handicap rows reach the page next to total games; a fault in them never touches the other figures."""
    old = [{**MatchModels.row, 'market': m, 'kickoff': k, 'pick': 'p1', 'line': -1.5} for m in ('games_handicap', 'games_handicap_bet365') for k in ('2027-01-05T03:00:00+00:00', '2027-01-18T03:00:00+00:00')]

    def go(self, tmp, review, saved=(), fail=False, sync=None):
        base = Path(tmp); (base / 'paper').mkdir(exist_ok=True); (base / 'out').mkdir(exist_ok=True)
        (base / 'review.py').write_text(FAKE_REVIEW % review, encoding='utf-8')
        if saved:
            (base / 'out/match-models.json').write_text(json.dumps({'at': '2027-01-18T22:40:00+00:00', 'rows': list(saved)}))
        problems = {}
        env = {'FAKE_SEEN': str(base / 'seen.json'), **({'FAKE_FAIL': '1'} if fail else {})}
        with mock.patch.dict('os.environ', env), mock.patch.object(rp, 'load_env'):
            rows = rp.score_match_models(base / 'review.py', base / 'paper', base / 'oncourt', set(), base / 'work', base / 'out', datetime(2027, 1, 20, 22, 40, tzinfo=UTC), faults=problems,
                                         sync=sync or (lambda folder, files: None))
        return rows, problems, json.loads((base / 'seen.json').read_text()) if (base / 'seen.json').is_file() else None

    def test_both_readings_are_scored_and_saved_with_the_other_rows(self):
        def sync(folder, files):
            self.assertEqual(files, '*-prices.csv.gz')
            for day, name, rows in (('2027/01/18', '0815-prices.csv.gz', [('Bet365', 'spread'), ('Bet365', 'total'), ('Ladbrokes', 'ML')]), ('2027/01/02', '0815-prices.csv.gz', [('Bet365', 'spread')]),
                                    ('2027/01/18', '0815-women.csv.gz', [('Bet365', 'spread')])):
                path = Path(folder) / 'prices/tennis-softbook' / day / name; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(gzip.compress(('captured_at,bookmaker,market\n' + ''.join(f'{day},{b},{m}\n' for b, m in rows)).encode()))
        with tempfile.TemporaryDirectory() as tmp:
            rows, problems, seen = self.go(tmp, WITH_HANDICAPS, sync=sync)
            saved = json.loads((Path(tmp) / 'out/match-models.json').read_text())['rows']
        self.assertEqual(sorted(r['market'] for r in rows), ['games_handicap', 'games_handicap_bet365', 'total_games'])
        self.assertEqual((problems, saved), ({}, rows))
        self.assertEqual(seen, {'matches': 1, 'soft': [['2027/01/18', 'Bet365', 'spread']]})          # only Bet365 handicap rows of the men's files, from the last two weeks

    def test_a_handicap_fault_keeps_the_last_handicap_rows_and_still_scores_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, problems, _ = self.go(tmp, WITH_HANDICAPS, saved=self.old + [{**MatchModels.row, 'market': 'total_games', 'kickoff': '2027-01-18T03:00:00+00:00', 'pick': 'under', 'line': 20.5}], fail=True)
        self.assertEqual(problems, {'h2-handicap': 'RuntimeError'})
        self.assertEqual(sorted((r['market'], r['kickoff'][:10]) for r in rows if 'handicap' in r['market']),
                         [('games_handicap', '2027-01-05'), ('games_handicap', '2027-01-18'), ('games_handicap_bet365', '2027-01-05'), ('games_handicap_bet365', '2027-01-18')])
        self.assertEqual([(r['kickoff'][:10], r['pick']) for r in rows if r['market'] == 'total_games'], [('2027-01-19', 'over')])       # the last week was scored again

    def test_a_private_scorer_without_handicaps_is_used_as_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, problems, seen = self.go(tmp, {'arg': '', 'body': 'pass', 'first': ''}, saved=self.old[:1])
        self.assertEqual((problems, seen), ({'h2-handicap': 'NotInThePrivateScorer', 'h2-total-bet365': 'NotInThePrivateScorer'}, None))
        self.assertEqual(sorted(r['market'] for r in rows), ['games_handicap', 'total_games'])

    def test_the_mens_records_count_from_1_january_so_qualifying_is_in(self):
        """Qualifying is played on the weekend before the first Monday. The record starts with the year, not with the main draws."""
        self.assertEqual(rp.MATCH_START, datetime(2027, 1, 1, tzinfo=UTC))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); (base / 'paper').mkdir(); (base / 'out').mkdir()
            (base / 'review.py').write_text(FAKE_REVIEW % WITH_HANDICAPS + "\n_score = score\ndef score(*a, since=None, **k):\n    open(os.environ['FAKE_SINCE'], 'w').write(since.isoformat())\n    return _score(*a, since=since, **k)\n", encoding='utf-8')
            with mock.patch.dict('os.environ', {'FAKE_SEEN': str(base / 'seen.json'), 'FAKE_SINCE': str(base / 'since.txt')}), mock.patch.object(rp, 'load_env'):
                before = rp.score_match_models(base / 'review.py', base / 'paper', base / 'oncourt', set(), base / 'work', base / 'out', datetime(2026, 12, 31, 22, 40, tzinfo=UTC), sync=lambda folder, files: None)
                rows = rp.score_match_models(base / 'review.py', base / 'paper', base / 'oncourt', set(), base / 'work', base / 'out', datetime(2027, 1, 2, 22, 40, tzinfo=UTC), sync=lambda folder, files: None)
            since = (base / 'since.txt').read_text()
        self.assertEqual((before, since, len(rows)), ([], '2027-01-01T00:00:00+00:00', 3))
        self.assertEqual(rp.build(now=NOW, statuses={}, past={}, df=([], {}), match_rows=[], problems={}, previous=None)['starts'], '2027-01-01')

    def test_a_morning_run_keeps_the_evenings_handicap_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.go(tmp, WITH_HANDICAPS, fail=True)
            faults = {}
            rows = rp.score_match_models(Path(tmp) / 'review.py', Path(tmp) / 'paper', Path(tmp) / 'oncourt', set(), Path(tmp) / 'work', Path(tmp) / 'out', datetime(2027, 1, 21, 10, 15, tzinfo=UTC), faults=faults)
        self.assertEqual((faults, [r['market'] for r in rows]), ({'h2-handicap': 'RuntimeError'}, ['total_games']))

    def test_recent_handicap_rows_replace_old_ones_and_older_rows_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _, _ = self.go(tmp, WITH_HANDICAPS, saved=self.old)
        self.assertEqual(sorted((r['market'], r['kickoff'][:10]) for r in rows if 'handicap' in r['market']),
                         [('games_handicap', '2027-01-05'), ('games_handicap', '2027-01-19'), ('games_handicap_bet365', '2027-01-05'), ('games_handicap_bet365', '2027-01-19')])


class FirstTotals(unittest.TestCase):
    """H2's total games at Bet365's first line (amendment 4 of the January review) are their own rows: never mixed with the totals at the sharp book's line, and a fault in them touches nothing else."""
    old = [{**MatchModels.row, 'market': 'total_games_bet365', 'kickoff': k, 'pick': 'over', 'line': 22.5} for k in ('2027-01-05T03:00:00+00:00', '2027-01-18T03:00:00+00:00')]

    def go(self, tmp, saved=(), env=None, review=WITH_HANDICAPS, sync=None, now=datetime(2027, 1, 20, 22, 40, tzinfo=UTC)):
        base = Path(tmp); (base / 'paper').mkdir(exist_ok=True); (base / 'out').mkdir(exist_ok=True)
        (base / 'review.py').write_text(FAKE_REVIEW % review, encoding='utf-8')
        if saved:
            (base / 'out/match-models.json').write_text(json.dumps({'at': '2027-01-18T22:40:00+00:00', 'rows': list(saved)}))
        faults = {}
        with mock.patch.dict('os.environ', {'FAKE_SEEN': str(base / 'seen.json'), 'FAKE_SEEN_TOTALS': str(base / 'seen-totals.json'), 'FAKE_TOTALS': '1', **(env or {})}), mock.patch.object(rp, 'load_env'):
            rows = rp.score_match_models(base / 'review.py', base / 'paper', base / 'oncourt', set(), base / 'work', base / 'out', now, faults=faults, sync=sync or (lambda folder, files: None))
        seen = {n: json.loads((base / f).read_text()) for n, f in (('handicaps', 'seen.json'), ('totals', 'seen-totals.json')) if (base / f).is_file()}
        return rows, faults, seen

    def prices(self, folder, files):
        for day, name, rows in (('2027/01/18', '0815-prices.csv.gz', [('Bet365', 'spread'), ('Bet365', 'total'), ('Bet365', 'ML'), ('Ladbrokes', 'total')]), ('2027/01/02', '0815-prices.csv.gz', [('Bet365', 'total')]),
                                ('2027/01/18', '0815-women.csv.gz', [('Bet365', 'total')])):
            path = Path(folder) / 'prices/tennis-softbook' / day / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(('captured_at,bookmaker,market\n' + ''.join(f'{day},{b},{m}\n' for b, m in rows)).encode()))

    def test_picks_are_saved_as_their_own_market_and_rows_without_a_pick_are_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, faults, seen = self.go(tmp, sync=self.prices)
            saved = json.loads((Path(tmp) / 'out/match-models.json').read_text())['rows']
        self.assertEqual(sorted((r['market'], r['pick'], r['line']) for r in rows), [('games_handicap', 'p1', -2.5), ('games_handicap_bet365', 'p1', -2.5), ('total_games', 'over', 22.5), ('total_games_bet365', 'under', 21.5)])
        self.assertEqual((faults, saved), ({}, rows))

    def test_the_scorer_gets_the_whole_ledger_and_only_bet365_total_rows_of_the_mens_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, seen = self.go(tmp, sync=self.prices)
        self.assertEqual(seen['totals'], {'ledger': ['total_games'], 'soft': [['2027/01/18', 'Bet365', 'total']]})
        self.assertEqual(seen['handicaps']['soft'], [['2027/01/18', 'Bet365', 'spread']])                  # and the handicap reading still gets handicap rows only

    def test_a_fault_keeps_the_last_first_line_totals_and_still_scores_everything_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, faults, _ = self.go(tmp, saved=self.old, env={'FAKE_FAIL_TOTALS': '1'})
        self.assertEqual(faults, {'h2-total-bet365': 'RuntimeError'})
        self.assertEqual(sorted((r['market'], r['kickoff'][:10]) for r in rows), [('games_handicap', '2027-01-19'), ('games_handicap_bet365', '2027-01-19'), ('total_games', '2027-01-19'),
                                                                                  ('total_games_bet365', '2027-01-05'), ('total_games_bet365', '2027-01-18')])

    def test_a_handicap_fault_does_not_stop_the_first_line_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, faults, _ = self.go(tmp, env={'FAKE_FAIL': '1'})
        self.assertEqual(faults, {'h2-handicap': 'RuntimeError'})
        self.assertEqual(sorted(r['market'] for r in rows), ['total_games', 'total_games_bet365'])

    def test_a_private_scorer_without_the_function_is_said_and_the_rest_is_scored(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, faults, _ = self.go(tmp, saved=self.old[:1], review={**WITH_HANDICAPS, 'first': WITH_HANDICAPS['first'].split('def score_first_totals')[0]})
        self.assertEqual(faults, {'h2-total-bet365': 'NotInThePrivateScorer'})
        self.assertEqual(sorted(r['market'] for r in rows), ['games_handicap', 'games_handicap_bet365', 'total_games', 'total_games_bet365'])

    def test_recent_rows_replace_old_ones_and_older_rows_stay_and_never_join_the_sharp_line_totals(self):
        sharp_old = {**MatchModels.row, 'market': 'total_games', 'kickoff': '2027-01-05T03:00:00+00:00', 'pick': 'under', 'line': 20.5}
        with tempfile.TemporaryDirectory() as tmp:
            rows, _, _ = self.go(tmp, saved=self.old + [sharp_old])
        self.assertEqual(sorted((r['kickoff'][:10], r['pick']) for r in rows if r['market'] == 'total_games_bet365'), [('2027-01-05', 'over'), ('2027-01-19', 'under')])
        self.assertEqual(sorted((r['kickoff'][:10], r['pick']) for r in rows if r['market'] == 'total_games'), [('2027-01-05', 'under'), ('2027-01-19', 'over')])

    def test_a_morning_run_keeps_the_evenings_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.go(tmp, env={'FAKE_FAIL_TOTALS': '1'})
            _, faults, _ = self.go(tmp, now=datetime(2027, 1, 21, 10, 15, tzinfo=UTC))
        self.assertEqual(faults, {'h2-total-bet365': 'RuntimeError'})

    def test_the_price_reader_gives_handicap_rows_unless_asked_and_never_another_market_or_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            since = datetime(2027, 1, 10, tzinfo=UTC); kinds = lambda rows: sorted((r['bookmaker'], r['market']) for r in rows)
            self.assertEqual(kinds(rp.handicap_prices(tmp, since, self.prices)), [('Bet365', 'spread')])
            self.assertEqual(kinds(rp.handicap_prices(tmp, since, self.prices, markets=('spread', 'total'))), [('Bet365', 'spread'), ('Bet365', 'total')])

    def test_the_prices_are_read_once_for_both_bet365_readings(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            self.go(tmp, sync=lambda folder, files: calls.append(files))
        self.assertEqual(calls, ['*-prices.csv.gz'])


FAKE_HT1 = """
import json, os
MARKET = 'games_handicap_ht1'
def run(jr, code, paper, out, matches, soft_rows, captures, now, since=None, frozen=None):
    json.dump({'code': str(code), 'paper': str(paper), 'frozen': str(frozen), 'out': str(out), 'matches': [m['market'] for m in matches], 'captures': captures,
               'soft': sorted({r['market'] for r in soft_rows}), 'since': since.isoformat(), 'scorer': jr.__name__}, open(os.environ['FAKE_SEEN_HT1'], 'w'))
    if os.environ.get('FAKE_FAIL_HT1'):
        raise RuntimeError('no')
    row = lambda kickoff, pick: {'tour_id': 9, 'p1_id': 1, 'p2_id': 2, 'p1': 'Ada One', 'p2': 'Ben Two', 'market': MARKET, 'group': 'Challenger', 'tournament': 'Town', 'kickoff': kickoff,
                                 'status': 'pending', 'chance': .6, 'pick': pick, 'price': 2.0, 'won': None, 'profit': None, 'result': '', 'line': -2.5, 'sharp_o1': 1.8, 'tier': 'Challenger'}
    return [row('2027-01-19T03:00:00+00:00', 'p2'), row('2027-01-19T05:00:00+00:00', None)], {}
"""


class MarketDerivedRecord(unittest.TestCase):
    """HT1, the market-derived handicap record: its private scorer is run beside the January scorer, its rows stand apart, and a fault in it touches nothing else."""
    old = [{**MatchModels.row, 'market': 'games_handicap_ht1', 'kickoff': k, 'pick': 'p1', 'line': -1.5} for k in ('2027-01-05T03:00:00+00:00', '2027-01-18T03:00:00+00:00')]

    def go(self, tmp, saved=(), env=None, with_record=True, now=datetime(2027, 1, 20, 22, 40, tzinfo=UTC), sync=None):
        base = Path(tmp); (base / 'paper').mkdir(exist_ok=True); (base / 'out').mkdir(exist_ok=True)
        (base / 'review.py').write_text(FAKE_REVIEW % WITH_HANDICAPS + "\ndef fetch_pinnacle(since): return [{'sharp': 'capture'}]\n", encoding='utf-8')
        (base / 'ht1_record.py').write_text(FAKE_HT1, encoding='utf-8')
        if saved:
            (base / 'out/match-models.json').write_text(json.dumps({'at': '2027-01-18T22:40:00+00:00', 'rows': list(saved)}))
        faults = {}
        with mock.patch.dict('os.environ', {'FAKE_SEEN': str(base / 'seen.json'), 'FAKE_SEEN_HT1': str(base / 'seen-ht1.json'), **(env or {})}), mock.patch.object(rp, 'load_env'):
            rows = rp.score_match_models(base / 'review.py', base / 'paper', base / 'oncourt', set(), base / 'work', base / 'out', now, faults=faults, sync=sync or (lambda folder, files: None),
                                         ht1=(base / 'ht1_record.py', base / 'code') if with_record else None)
        return rows, faults, json.loads((base / 'seen-ht1.json').read_text()) if (base / 'seen-ht1.json').is_file() else None

    def test_picks_are_saved_as_their_own_market_and_nothing_else_moves(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            rows, faults, _ = self.go(tmp)
            plain, _, _ = self.go(other, with_record=False)
        self.assertEqual(sorted((r['market'], r['pick']) for r in rows), [('games_handicap', 'p1'), ('games_handicap_bet365', 'p1'), ('games_handicap_ht1', 'p2'), ('total_games', 'over')])
        self.assertEqual(faults, {})
        self.assertEqual([r for r in rows if r['market'] != 'games_handicap_ht1'], plain)
        mine = next(r for r in rows if r['market'] == 'games_handicap_ht1')
        self.assertTrue('sharp_o1' not in mine and 'tier' not in mine)                        # only the page's fields leave the private scorer

    def test_the_private_scorer_gets_the_matches_the_reads_the_sharp_captures_and_the_frozen_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, seen = self.go(tmp)
            base = Path(tmp)
            self.assertEqual((seen['matches'], seen['captures'], seen['soft'], seen['scorer']), (['games_handicap'], [{'sharp': 'capture'}], [], 'january_review_private'))
            self.assertEqual((Path(seen['code']), Path(seen['frozen']), Path(seen['paper']), Path(seen['out'])), (base / 'code', base / 'paper/frozen', base / 'work/paper', base / 'out/ht1'))
            self.assertEqual(seen['since'], '2027-01-13T00:00:00+00:00')

    def test_the_private_scorer_gets_bet365s_handicap_rows_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, seen = self.go(tmp, sync=FirstTotals().prices)
        self.assertEqual(seen['soft'], ['spread'])

    def test_a_fault_keeps_the_last_rows_says_so_and_scores_everything_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, faults, _ = self.go(tmp, saved=self.old, env={'FAKE_FAIL_HT1': '1'})
        self.assertEqual(faults, {'ht1-record': 'RuntimeError'})
        self.assertEqual(sorted((r['market'], r['kickoff'][:10]) for r in rows), [('games_handicap', '2027-01-19'), ('games_handicap_bet365', '2027-01-19'), ('games_handicap_ht1', '2027-01-05'),
                                                                                  ('games_handicap_ht1', '2027-01-18'), ('total_games', '2027-01-19')])

    def test_without_the_private_scorer_the_record_has_not_started_and_nothing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, faults, seen = self.go(tmp, with_record=False)
        self.assertEqual((faults, seen), ({}, None))
        self.assertEqual(sorted(r['market'] for r in rows), ['games_handicap', 'games_handicap_bet365', 'total_games'])

    def test_recent_rows_replace_old_ones_and_older_rows_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _, _ = self.go(tmp, saved=self.old)
        self.assertEqual(sorted((r['kickoff'][:10], r['pick']) for r in rows if r['market'] == 'games_handicap_ht1'), [('2027-01-05', 'p1'), ('2027-01-19', 'p2')])

    def test_a_morning_run_keeps_the_evenings_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.go(tmp, env={'FAKE_FAIL_HT1': '1'})
            _, faults, _ = self.go(tmp, now=datetime(2027, 1, 21, 10, 15, tzinfo=UTC))
        self.assertEqual(faults, {'ht1-record': 'RuntimeError'})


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
            def faulty(*a, **k):
                a[-1]['h2-handicap'] = 'RuntimeError'             # the handicap part says what went wrong; the rest was scored
                return []
            with mock.patch.object(rp.women, 'score', return_value=[row]), mock.patch.object(rp, 'score_match_models', side_effect=faulty):
                h2 = rp.run(args, NOW)['models'][2]
            def faulty_totals(*a, **k):
                a[-1]['h2-total-bet365'] = 'RuntimeError'         # the same for total games at Bet365's first line
                return []
            with mock.patch.object(rp.women, 'score', return_value=[row]), mock.patch.object(rp, 'score_match_models', side_effect=faulty_totals):
                h2_totals = rp.run(args, NOW)['models'][2]
        self.assertEqual((h2['problem'], [bool(r['note']) for r in h2['records']]), (None, [False, False, False, False, True, True, True, True]))
        self.assertEqual((h2_totals['problem'], [bool(r['note']) for r in h2_totals['records']]), (None, [False, False, True, True, False, False, False, False]))
        self.assertEqual([m['problem'] for m in report['models']], [None] * 6)
        self.assertEqual([x['note'] for x in report['models'][5]['records']], [rp.NOT_STARTED] * 2)                 # no HT1 scorer was named for this run
        self.assertEqual([m['forecast']['state'] for m in report['models']], ['CURRENT'] * 6)
        self.assertEqual([(b['record'], b['pick'], b['status']) for b in report['bets']], [('w1-125', 'Ada One', 'win')])
        self.assertEqual(score.call_args.args[:2], (base / 'code', base / 'women'))


class Report(unittest.TestCase):
    past = {'records': [{'model': 'ad1', **rp.record('ad1-past-player', 'Player double faults', 'past', [bet('2026-08-05T03:00:00Z', 'win', 2.0)])}]}

    def build(self, **k):
        base = dict(now=NOW, statuses={}, past=self.past, df=([], {}), match_rows=[], problems={}, previous=None)
        return rp.build(**{**base, **k})

    def test_the_match_ladder_is_a_third_double_fault_record_and_says_not_started_until_its_first_row(self):
        row = {**DoubleFaults.row, 'test': 'ladder', 'player': '', 'opponent': ''}
        names = {'_names': {1: 'Ada One', 2: 'Ben Two'}}
        ad1 = self.build()['models'][0]
        self.assertEqual([(x['id'], x['label']) for x in ad1['records'][:3]],
                         [('ad1-player', 'Player double faults'), ('ad1-match', 'Match double faults'), ('ad1-ladder', 'Match double faults: the ladder (third reading)')])
        self.assertEqual((ad1['records'][2]['note'], ad1['records'][2]['bets'], ad1['records'][1]['note']), (rp.NOT_STARTED, 0, ''))
        self.assertEqual(ad1['records'][2]['target'], {'bets': 150, 'tournaments': 12, 'date': '2027-07-31'})
        waiting = self.build(df=([], {**names, 'counts': {'ladder_contracts': 4}, 'tests': {'ladder': {'word': 'RUNNING'}}}))['models'][0]['records'][2]
        self.assertEqual((waiting['note'], waiting['bets'], waiting['word']), ('', 0, 'RUNNING'))              # rows are in, no bet picked yet
        live = self.build(df=([row], {**names, 'counts': {'ladder_contracts': 4}}))
        ladder = live['models'][0]['records'][2]
        self.assertEqual((ladder['note'], ladder['bets'], live['models'][0]['records'][1]['bets']), ('', 1, 0))
        self.assertEqual([(b['record'], b['pick'], b['match']) for b in live['bets']], [('ad1-ladder', 'Match over 2.5', 'Ada One v Ben Two')])

    def test_a_live_bet_keeps_the_time_it_was_first_seen(self):
        row = {'market': 'total_games', 'pick': 'over', 'chance': .6, 'status': 'pending', 'won': None, 'p1': 'A', 'p2': 'B', 'line': 22.5, 'kickoff': '2027-01-21T03:00:00+00:00', 'profit': None, 'price': 1.9, 'tour_id': 7, 'close_price': None, 'group': 'ATP main'}
        first = self.build(match_rows=[row])
        later = self.build(match_rows=[{**row, 'kickoff': '2027-01-21T05:00:00+00:00'}, {**row, 'p2': 'C'}], previous=first, now=NOW + timedelta(hours=12))
        self.assertEqual({b['match']: b['seen'] for b in later['bets']}, {'A v B': NOW.isoformat(), 'A v C': (NOW + timedelta(hours=12)).isoformat()})

    def test_h2_shows_handicaps_next_to_total_games_and_the_two_readings_stay_apart(self):
        total = {**MatchModels.row, 'market': 'total_games', 'pick': 'over', 'line': 22.5, 'chance': .6}
        first = {**MatchModels.row, 'market': 'games_handicap_bet365', 'pick': 'p1', 'line': -2.5, 'chance': .55, 'price': 2.05, 'profit': 1.05}
        sharp = {**MatchModels.row, 'market': 'games_handicap', 'group': 'Challenger', 'pick': 'p2', 'line': -2.5, 'chance': .4, 'price': 1.9, 'won': False, 'profit': -1.0}
        plain, r = self.build(match_rows=[total]), self.build(match_rows=[total, first, sharp])
        h2 = r['models'][2]
        self.assertEqual((h2['what'], [x['id'] for x in h2['records']]), ('Total games and handicaps, men',
                         ['h2-atp', 'h2-challenger', 'h2-total-bet365-atp', 'h2-total-bet365-challenger', 'h2-handicap-atp', 'h2-handicap-challenger', 'h2-handicap-sharp-atp', 'h2-handicap-sharp-challenger']))
        self.assertEqual([(x['bets'], x['profit']) for x in h2['records']], [(1, .6), (0, 0.0), (0, 0.0), (0, 0.0), (1, 1.05), (0, 0.0), (0, 0.0), (1, -1.0)])
        drop = lambda x: {k: v for k, v in x.items() if k != 'label'}
        self.assertEqual([drop(x) for x in plain['models'][2]['records'][:2]], [drop(x) for x in h2['records'][:2]])          # the total games figures are the same with or without handicaps
        self.assertEqual(sorted((b['record'], b['pick'], b['label']) for b in r['bets'] if b['model'] == 'h2'),
                         [('h2-atp', 'Over 22.5', 'Total games, ATP: sharp book line'), ('h2-handicap-atp', 'Ada One -2.5', 'Handicaps, ATP: Bet365 first line'),
                          ('h2-handicap-sharp-challenger', 'Ben Two +2.5', 'Handicaps, Challenger: sharp book line, second reading')])

    def test_a_handicap_fault_is_said_on_the_handicap_records_only(self):
        h2 = self.build(problems={'h2-handicap': 'RuntimeError'})['models'][2]
        self.assertIsNone(h2['problem'])
        self.assertEqual([bool(x['note']) for x in h2['records']], [False, False, False, False, True, True, True, True])
        self.assertIn('last good', h2['records'][4]['note'])

    def test_total_games_at_bet365s_first_line_are_their_own_records_and_the_sharp_line_figures_do_not_move(self):
        sharp = {**MatchModels.row, 'market': 'total_games', 'pick': 'over', 'line': 22.5, 'chance': .6}
        first = {**MatchModels.row, 'market': 'total_games_bet365', 'pick': 'under', 'line': 21.5, 'chance': .42, 'price': 1.9, 'profit': .9}
        lower = {**first, 'group': 'Challenger', 'pick': 'over', 'chance': .58, 'won': False, 'profit': -1.0, 'p2': 'Cy Three'}
        plain, r = self.build(match_rows=[sharp]), self.build(match_rows=[sharp, first, lower])
        h2 = r['models'][2]
        self.assertEqual([(x['id'], x['label'], x['bets'], x['profit']) for x in h2['records'][:4]],
                         [('h2-atp', 'Total games, ATP: sharp book line', 1, .6), ('h2-challenger', 'Total games, Challenger: sharp book line', 0, 0.0),
                          ('h2-total-bet365-atp', 'Total games, ATP: Bet365 first line', 1, .9), ('h2-total-bet365-challenger', 'Total games, Challenger: Bet365 first line', 1, -1.0)])
        self.assertEqual(plain['models'][2]['records'][:2], h2['records'][:2])
        bets = {b['record']: (b['pick'], b['chance']) for b in r['bets'] if b['model'] == 'h2'}
        self.assertEqual(bets, {'h2-atp': ('Over 22.5', .6), 'h2-total-bet365-atp': ('Under 21.5', .58), 'h2-total-bet365-challenger': ('Over 21.5', .58)})

    def test_a_fault_in_the_first_line_totals_is_said_on_those_two_records_only(self):
        h2 = self.build(problems={'h2-total-bet365': 'RuntimeError'})['models'][2]
        self.assertIsNone(h2['problem'])
        self.assertEqual([bool(x['note']) for x in h2['records']], [False, False, True, True, False, False, False, False])
        self.assertIn('last good', h2['records'][2]['note'])

    def test_ht1_is_its_own_model_beside_h2_with_challenger_as_the_main_record(self):
        first = {**MatchModels.row, 'market': 'games_handicap_bet365', 'pick': 'p1', 'line': -2.5, 'chance': .55, 'price': 2.05, 'profit': 1.05}
        mine = {**MatchModels.row, 'market': 'games_handicap_ht1', 'group': 'Challenger', 'pick': 'p2', 'line': -2.5, 'chance': .4, 'price': 1.9, 'won': True, 'profit': .9}
        atp = {**mine, 'group': 'ATP 250', 'pick': 'p1', 'won': False, 'profit': -1.0, 'p2': 'Cy Three'}
        plain, r = self.build(match_rows=[first]), self.build(match_rows=[first, mine, atp])
        ht1 = r['models'][5]
        self.assertEqual((ht1['id'], ht1['name'], ht1['what']), ('ht1', 'HT1', 'Games handicaps, men: market-derived'))
        self.assertEqual([(x['id'], x['label'], x['bets'], x['profit']) for x in ht1['records']],
                         [('ht1-challenger', 'Handicaps, Challenger: Bet365 at the first read (main reading)', 1, .9), ('ht1-atp', 'Handicaps, ATP: Bet365 at the first read (descriptive)', 1, -1.0)])
        self.assertEqual(plain['models'][2], r['models'][2])                                    # H2's records are the same with or without HT1
        self.assertEqual(sorted((b['record'], b['pick'], b['chance']) for b in r['bets'] if b['model'] == 'ht1'), [('ht1-atp', 'Ada One -2.5', .4), ('ht1-challenger', 'Ben Two +2.5', .6)])

    def test_ht1_says_when_it_has_not_started_or_was_not_scored_and_the_model_itself_is_never_a_failed_one(self):
        for fault, word in (('NotStarted', 'not started'), ('RuntimeError', 'last good')):
            ht1 = self.build(problems={'ht1-record': fault})['models'][5]
            self.assertIsNone(ht1['problem'])
            self.assertTrue(all(word in x['note'] for x in ht1['records']), ht1['records'])
        self.assertEqual([x['note'] for x in self.build()['models'][5]['records']], ['', ''])
        self.assertEqual([bool(x['note']) for x in self.build(problems={'ht1-record': 'RuntimeError'})['models'][2]['records']], [False] * 8)

    def test_all_six_models_are_there_with_past_and_live_kept_apart(self):
        r = self.build()
        self.assertEqual((r['version'], [m['id'] for m in r['models']]), ('tennis-2027-1', ['ad1', 'f1', 'h2', 'w1', 't1', 'ht1']))
        ad1 = r['models'][0]
        self.assertEqual([x['kind'] for x in ad1['records']], ['live', 'live', 'live', 'past'])
        self.assertEqual((ad1['records'][3]['settled'], ad1['records'][3]['profit']), (1, 2.0))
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
