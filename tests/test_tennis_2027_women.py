import json, sys, tempfile, types, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_2027_report as rp
import tennis_2027_women as wo

UTC = timezone.utc
NOW = datetime(2027, 1, 20, 22, 40, tzinfo=UTC)
LINE = {'moment': 'BOTH', 'bookmaker': 'Bet365', 'status': 'ok', 'side_model': 'A', 'market': 'match_odds', 'tour': 'WTA main tour', 'tour_id': 5.0, 'tournament': 'Town Open', 'kickoff': '2027-01-19T03:00:00+00:00',
        'lo': 10, 'hi': 20, 'line': float('nan'), 'oA': 2.1, 'oB': 1.7, 'pA_model': .55, 'result': 'completed', 'outcome': 'A', 'pnl_model': 1.1}
NAMES = {10: 'Ada One', 20: 'Bea Two'}


def bets(**change):
    return wo.women_bets(wo.ledger_rows([{**LINE, **change}], NAMES))


class Bets(unittest.TestCase):
    def test_only_the_models_bets_at_the_first_bet365_odds_with_a_forecast(self):
        self.assertEqual([len(bets(**c)) for c in ({}, {'moment': 'OPEN'}, {'bookmaker': 'Ladbrokes'}, {'side_model': ''}, {'status': 'no_row'})], [1, 0, 0, 0, 0])

    def test_a_match_whose_forecast_came_later_is_shown_at_the_later_odds(self):
        first = {**LINE, 'moment': 'OPEN', 'status': 'no_row', 'side_model': '', 'oA': 2.3, 'oB': 1.6}      # listed before we had a forecast
        later = {**LINE, 'oA': 2.2, 'oB': 1.65, 'runs_waited': 1, 'hours_waited': 2.0, 'waited_for': 'forecast'}
        shown = wo.women_bets(wo.ledger_rows([first, later], NAMES))
        self.assertEqual([(b['pick'], b['odds'], b['status']) for b in shown], [('Ada One', 2.2, 'win')])

    def test_a_match_odds_bet_is_told_from_the_side_backed(self):
        a, b = bets()[0], bets(side_model='B', outcome='A', pnl_model=-1.0)[0]
        self.assertEqual((a['record'], a['pick'], a['match'], a['odds'], a['chance'], a['status'], a['profit'], a['tour']), ('w1-main', 'Ada One', 'Ada One v Bea Two', 2.1, .55, 'win', 1.1, 5))
        self.assertEqual((b['pick'], b['odds'], b['chance'], b['status'], b['profit']), ('Bea Two', 1.7, .45, 'loss', -1.0))

    def test_games_markets_show_the_line_of_the_side_backed(self):
        self.assertEqual([(b['record'], b['pick']) for b in bets(market='total_games', line=21.5, side_model='B')], [('t1-total-main', 'Under 21.5')])
        self.assertEqual([(b['record'], b['pick']) for b in bets(market='games_handicap', line=3.5, side_model='B', tour='WTA 125')], [('t1-handicap-125', 'Bea Two -3.5')])
        self.assertEqual(bets(market='games_handicap', line=3.5)[0]['pick'], 'Ada One +3.5')

    def test_no_result_push_retirement_and_unclear(self):
        got = [bets(result=r, outcome=o, pnl_model=p)[0]['status'] for r, o, p in (('pending', 'pending', None), ('completed', 'push', 0.0), ('void', 'void', None), ('overdue', 'overdue', None), ('many', 'many', None))]
        self.assertEqual(got, ['pending', 'void', 'void', 'other', 'other'])


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_changed_or_missing_private_file_stops_the_run(self):
        code = self.base / 'code'; code.mkdir()
        with self.assertRaises(wo.PrivateCodeError):
            wo.check_code(code)
        (code / 'a.py').write_text('x = 1\n')
        good = {'a.py': wo.sha256(code / 'a.py')}
        wo.check_code(code, good)
        (code / 'a.py').write_text('x = 2\n')
        with self.assertRaises(wo.PrivateCodeError):
            wo.check_code(code, good)

    def test_only_recent_womens_price_files_are_copied(self):
        for day in ('2027/01/02', '2027/01/10', '2027/01/20'):
            p = self.base / 'archive' / wo.PRICES / day; p.mkdir(parents=True); (p / '0823-women.csv.gz').write_bytes(b'w'); (p / '0823-prices.csv.gz').write_bytes(b'm')
        self.assertEqual(wo.price_window(self.base / 'archive', self.base / 'w', datetime(2027, 1, 10, tzinfo=UTC)), 2)
        self.assertEqual(sorted(str(p.relative_to(self.base / 'w')).replace('\\', '/') for p in (self.base / 'w').rglob('*.gz')), ['2027/01/10/0823-women.csv.gz', '2027/01/20/0823-women.csv.gz'])

    def score(self, now, ledger, **k):
        calls = []
        def run(since):
            calls.append(since); return ledger
        return wo.keep(self.base, now, run), calls

    def test_scored_once_a_day_and_older_rows_stay(self):
        old, new = wo.ledger_rows([{**LINE, 'kickoff': '2027-01-05T03:00:00+00:00'}], NAMES), wo.ledger_rows([LINE], NAMES)
        self.score(datetime(2027, 1, 5, 22, 40, tzinfo=UTC), old)
        rows, calls = self.score(NOW, new)
        self.assertEqual(([r['kickoff'][:10] for r in rows], calls), (['2027-01-05', '2027-01-19'], [datetime(2027, 1, 13, tzinfo=UTC)]))
        self.assertEqual(self.score(NOW + timedelta(hours=11, minutes=30), [])[1], [])          # the next morning: nothing is scored again

    def test_nothing_is_scored_before_2027(self):
        self.assertEqual(self.score(datetime(2026, 12, 30, 22, 40, tzinfo=UTC), None), ([], []))


class InReport(unittest.TestCase):
    def test_the_women_get_their_own_records(self):
        r = rp.build(now=NOW, statuses={}, past={}, df=([], {}), match_rows=[], women_rows=wo.ledger_rows([LINE, {**LINE, 'market': 'total_games', 'line': 21.5}], NAMES), problems={}, previous=None)
        w1, t1 = r['models'][3], r['models'][4]
        self.assertEqual([x['id'] for x in w1['records'] + t1['records']], ['w1-main', 'w1-125', 't1-total-main', 't1-total-125', 't1-handicap-main', 't1-handicap-125'])
        self.assertEqual([(x['settled'], x['profit']) for x in (w1['records'][0], t1['records'][0], t1['records'][2])], [(1, 1.1), (1, 1.1), (0, 0.0)])
        self.assertEqual([b['model'] for b in r['bets']], ['w1', 't1'])
