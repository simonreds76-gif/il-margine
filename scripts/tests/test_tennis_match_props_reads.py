"""Bet365 double faults: one read after the forecast is out, one shortly before the start (AD1's registered reads)."""
import copy
import csv
import gzip
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import moviodds_prices as m
import tennis_match_props_reads as r


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


class WhichMatchesAreSaved(unittest.TestCase):
    def row(self, captured, player='One Player', opponent='Two Player', start='2027-01-12T09:00:00Z', tournament='ATP - Adelaide, Australia', **x):
        return {'bookmaker': 'Bet365', 'market': 'double_faults', 'capture_ts': captured, 'player': player, 'opponent': opponent,
                'match_start_utc': start, 'tournament': tournament, **x}

    def saved(self, *rows):
        return {tuple(sorted(pair)) for pair, _ in m.saved_matches(rows, at('2027-01-11T12:00:00'))}

    def test_a_first_day_read_before_the_next_forecast_does_not_count(self):
        """Forecasts cover the whole draw and are saved by about 10:45 and 22:45 UK. A new tournament read at 08:25 had none yet."""
        early = self.row('2027-01-11T08:25:01.123456789Z')
        self.assertEqual(self.saved(early), set())
        self.assertEqual(self.saved(early, self.row('2027-01-11T11:16:00Z')), {('oneplayer', 'twoplayer')})

    def test_later_matches_of_a_known_tournament_count_at_any_hour(self):
        known = self.row('2027-01-10T11:16:00Z', player='Old One', opponent='Old Two', start='2027-01-11T01:00:00Z')
        self.assertIn(('oneplayer', 'twoplayer'), self.saved(known, self.row('2027-01-11T08:25:00Z')))

    def test_brisbane_2027_had_forecasts_before_its_first_read(self):
        row = self.row('2027-01-02T10:21:51Z', start='2027-01-03T00:00:00Z', tournament='ATP - Brisbane, Australia')
        self.assertEqual(len(m.saved_matches([row], at('2027-01-02T12:00:00'))), 1)

    def test_a_read_right_after_a_forecast_counts_and_an_afternoon_one_waits_for_the_evening(self):
        self.assertEqual(len(self.saved(self.row('2027-01-11T11:17:00Z'))), 1)
        self.assertEqual(self.saved(self.row('2027-01-11T15:17:00Z')), set())
        self.assertEqual(len(self.saved(self.row('2027-01-11T15:17:00Z'), self.row('2027-01-11T23:17:00Z'))), 1)

    def test_other_books_markets_and_old_matches_do_not_count(self):
        good = self.row('2027-01-11T11:16:00Z')
        self.assertEqual(self.saved({**good, 'bookmaker': 'Ladbrokes'}, {**good, 'market': 'aces'}, {**good, 'match_start_utc': '2026-12-12T09:00:00Z'}), set())


class Reads(unittest.TestCase):
    def setUp(self):
        raw = json.loads((SCRIPTS/'tests/fixtures/moviodds-prices.json').read_text())['tennis']
        self.full = copy.deepcopy(raw['matches'][0])
        self.start = m.utc(self.full['kickoff_utc'])
        self.polled = m.utc(raw['server_time'])
        self.calls = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root/'board').mkdir()
        self.inbox = self.root/'inbox'

    def board(self, kickoff, now, name='2027/01/02/1116-board.json.gz'):
        listed = {k: v for k, v in self.full.items() if k not in ('quotes', 'group_status')}
        listed.update(id='1', quotes=[], kickoff_utc=kickoff.isoformat().replace('+00:00', 'Z'))
        path = self.root/'board'/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(json.dumps({'moviodds_board': {'site': 'com', 'server_time': now.isoformat(), 'matches': [listed]}}).encode()))

    def go(self, now, kickoff, board=True):
        if board:
            self.board(kickoff, now)

        def read(url, params, get=None, *, allow_main=False):
            self.assertEqual(url, m.QUOTES_URL, 'the fixture list was already read by the capture')
            self.calls.append(params['fi'])
            quotes = copy.deepcopy(self.full['quotes'])
            for q in quotes:
                q['fixture_id'] = '1'
            status = {g: {**s, 'polled_at': now.isoformat()} if isinstance(s, dict) else now.isoformat() for g, s in self.full['group_status'].items()}
            return {'site': 'com', 'fixture': '1', 'group_status': status, 'quotes': quotes}
        with patch.object(m, 'download_response', side_effect=read), patch.object(m.time, 'sleep'), patch('builtins.print') as out:
            code = r.main(['--board', str(self.root/'board'), '--inbox', str(self.inbox)], clock=lambda: now)
        self.printed = ' '.join(str(c.args[0]) for c in out.call_args_list)
        return code

    def rows(self, now):
        path = self.inbox/f'bet365-lines-history-{now:%Y-%m}-matches.csv'
        return list(csv.DictReader(path.read_text(encoding='utf-8').splitlines())) if path.exists() else []

    def test_early_then_late_and_nothing_in_between(self):
        kickoff = at('2027-01-12T12:00:00')
        first = at('2027-01-11T11:17:00')
        self.assertEqual(self.go(first, kickoff), 0)
        early = self.rows(first)
        self.assertTrue([x for x in early if x['market'] == 'double_faults' and x['raw_market_name'] == 'Player Double Faults' and x['tour'] == 'ATP'])
        for hour in ('2027-01-11T15:17:00', '2027-01-12T08:17:00', '2027-01-12T10:17:00'):
            self.go(at(hour), kickoff)
        self.assertEqual(len(self.calls), 1)
        late = at('2027-01-12T11:17:00')                     # 43 minutes before
        self.go(late, kickoff)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len({x['capture_ts'] for x in self.rows(late)}), 2)
        self.go(at('2027-01-12T11:30:00'), kickoff)          # already read late
        self.assertEqual(len(self.calls), 2)

    def test_a_new_tournament_is_not_read_outside_the_forecast_hours(self):
        self.go(at('2027-01-11T09:17:00'), at('2027-01-12T12:00:00'))
        self.assertEqual(self.calls, [])

    def test_a_late_read_needs_an_early_one(self):
        """Without a saved line the match may have no such market (qualifiers): do not spend a call every time one starts."""
        self.go(at('2027-01-12T08:17:00'), at('2027-01-12T09:00:00'))
        self.assertEqual(self.calls, [])

    def test_no_board_is_quiet_and_makes_no_call(self):
        self.assertEqual(self.go(at('2027-01-11T11:17:00'), at('2027-01-12T12:00:00'), board=False), 0)
        self.assertEqual(self.calls, [])

    def test_counts_only_are_printed(self):
        self.go(at('2027-01-11T11:17:00'), at('2027-01-12T12:00:00'))
        self.assertNotIn('odds_dec', self.printed)
        self.assertNotIn(self.full['home'], self.printed)

    def test_every_read_failing_is_reported(self):
        now = at('2027-01-11T11:17:00')
        self.board(at('2027-01-12T12:00:00'), now)
        with patch.object(m, 'download_response', side_effect=ValueError('bad')), patch.object(m.time, 'sleep'), patch('builtins.print'):
            self.assertEqual(r.main(['--board', str(self.root/'board'), '--inbox', str(self.inbox)], clock=lambda: now), 1)


class MatchLadder(unittest.TestCase):
    """"Match N+" in the Double Fault Totals group: both players' double faults together, over prices only."""

    def setUp(self):
        raw = json.loads((SCRIPTS/'tests/fixtures/moviodds-prices.json').read_text())['tennis']
        self.data, self.now = raw, m.utc(raw['server_time'])+timedelta(seconds=5)
        self.game = raw['matches'][0]

    def rows(self, **options):
        events, _ = m.normalize(self.data, 'tennis', self.now, **options)
        scrape = r.scraper()
        return [x for e in events for market in e['bookmakers']['Bet365'] for x in scrape.extract_rows(e, 'Bet365', market)]

    def test_rows_carry_their_own_name_and_an_over_price_only(self):
        ladder = [x for x in self.rows(match_ladder=True) if x['market'] == 'match_double_faults']
        quoted = {float(q['line'].rstrip('+'))-.5: q['odds_dec'] for q in self.game['quotes'] if q['group_id'] == '130443' and q['side'] == 'Match'}
        self.assertEqual({float(x['line']): round(float(x['over_odds']), 3) for x in ladder}, {k: round(v, 3) for k, v in quoted.items()})
        self.assertEqual({(x['raw_market_name'], x['under_odds'], x['player'], x['opponent'], x['tour']) for x in ladder},
                         {('Match Double Faults', '', self.game['home'], self.game['away'], 'ATP')})

    def test_players_rows_do_not_change_and_match_aces_stay_out(self):
        names = lambda rows: sorted((x['raw_market_name'], x['player'], x['line'], x['over_odds']) for x in rows if x['raw_market_name'] != 'Match Double Faults')
        self.assertEqual(names(self.rows(match_ladder=True)), names(self.rows()))
        self.assertFalse([x for x in self.rows(match_ladder=True) if x['market'] == 'match_aces'])

    def test_other_jobs_never_see_it(self):
        self.assertFalse([x for x in self.rows() if x['market'] == 'match_double_faults'])


class HourlyJobSavesTheLadder(Reads):
    def test_saved_by_the_hourly_job(self):
        now = at('2027-01-11T11:17:00')
        self.go(now, at('2027-01-12T12:00:00'))
        self.assertTrue([x for x in self.rows(now) if x['raw_market_name'] == 'Match Double Faults'])


if __name__ == '__main__':
    unittest.main()
