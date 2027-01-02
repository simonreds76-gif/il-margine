"""Bet365 tennis aces and double faults from MoviOdds' per-match route (2 Jan 2027).

The all-matches board has carried main lines only since 5-7 December 2026, so no tennis
player price was saved after 22 November. The per-match read still has them.
"""
import copy
import csv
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
from moviodds_auth import AccessFailure


class Refused(RuntimeError):
    deferred_by_budget = True


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TennisMatchReads(unittest.TestCase):
    def setUp(self):
        raw = json.loads((SCRIPTS/'tests/fixtures/moviodds-prices.json').read_text())['tennis']
        self.full = copy.deepcopy(raw['matches'][0])
        self.start = m.utc(self.full['kickoff_utc'])
        self.now = m.utc(raw['server_time'])+timedelta(seconds=5)
        self.calls, self.waits, self.refuse_after = [], [], None
        self.matches = [self.match('1', self.full['home'], self.full['away'])]

    def match(self, ident, home, away, league='ATP Basel', hours=0, **extra):
        listed = {k: v for k, v in self.full.items() if k not in ('quotes', 'group_status')}
        listed.update({'id': ident, 'home': home, 'away': away, 'league': league, 'quotes': [],
                       'kickoff_utc': (self.start+timedelta(hours=hours)).isoformat().replace('+00:00', 'Z'), **extra})
        return listed

    def target(self, match):
        return {'id': 'E'+match['id'], 'home': match['home'], 'away': match['away'], 'date': match['kickoff_utc'],
                'league': {'name': 'ATP - Basel, Switzerland'}}

    def read(self, url, params, get=None, *, allow_main=False):
        self.calls.append(params.get('fi', 'board'))
        if self.refuse_after is not None and len(self.calls) > self.refuse_after:
            raise Refused('daily priority headroom')
        if url == m.URL:
            self.assertTrue(allow_main)
            return {'site': 'com', 'markets': 'main', 'server_time': (self.now-timedelta(seconds=5)).isoformat(), 'matches': self.matches}
        listed = next(x for x in self.matches if x['id'] == params['fi'])
        quotes = copy.deepcopy(self.full['quotes'])
        for q in quotes:
            q['fixture_id'] = listed['id']
            if q.get('side') == self.full['home']: q['side'] = listed['home']
            if q.get('side') == self.full['away']: q['side'] = listed['away']
        return {'site': 'com', 'fixture': listed['id'], 'group_status': copy.deepcopy(self.full['group_status']), 'quotes': quotes}

    def board(self, done=(), **kwargs):
        with patch.object(m, 'download_response', side_effect=self.read):
            return m.tennis_match_board([self.target(x) for x in self.matches], self.now, done=done, pause=self.waits.append,
                                        clock=lambda: self.now, **kwargs)

    def test_a_match_read_gives_the_same_rows_as_the_old_board(self):
        data, report = self.board()
        events, _ = m.normalize(data, 'tennis', self.now, targets=[self.target(self.matches[0])])
        names = [x['name'] for x in events[0]['bookmakers']['Bet365']]
        self.assertIn('Player Double Faults', names)
        self.assertIn('Player Aces', names)
        rows = [r for market in events[0]['bookmakers']['Bet365'] for r in load('tennis-props-scrape-bet365').extract_rows(events[0], 'Bet365', market)]
        faults = [r for r in rows if r['market'] == 'double_faults']
        self.assertTrue(faults)
        self.assertEqual({(r['tour'], r['raw_market_name'], r['bookmaker']) for r in faults}, {('ATP', 'Player Double Faults', 'Bet365')})
        self.assertEqual((report['requests'], report['read'], self.calls), (2, 1, ['board', '1']))

    def test_only_atp_main_tour_singles_ahead_are_read(self):
        self.matches += [self.match('2', 'A One', 'B Two', 'WTA Basel'), self.match('3', 'C Three', 'D Four', 'ATP Challenger Lyon'),
                         self.match('4', 'E Five / F Six', 'G Seven / H Eight'), self.match('5', 'I Nine', 'J Ten', hours=96),
                         self.match('6', 'K Eleven', 'L Twelve', hours=-240), {**self.match('7', 'M Thirteen', 'N Fourteen'), 'in_play': True}]
        self.board()
        self.assertEqual(self.calls, ['board', '1'])

    def test_a_match_already_saved_is_not_read_again(self):
        self.matches.append(self.match('2', 'Player Other', 'Somebody Else', hours=2))
        done = {(frozenset({m.key(self.full['home']), m.key(self.full['away'])}), self.start.date())}
        _, report = self.board(done=done)
        self.assertEqual(self.calls, ['board', '2'])
        self.assertEqual(report['already_saved'], 1)

    def test_a_moved_match_is_still_the_same_match(self):
        done = {(frozenset({m.key(self.full['home']), m.key(self.full['away'])}), (self.start-timedelta(days=1)).date())}
        self.board(done=done)
        self.assertEqual(self.calls, ['board'])

    def test_the_cap_takes_the_earliest_starts_and_reads_are_spaced(self):
        self.matches = [self.match(str(n), f'Home {chr(97+n)*3}', f'Away {chr(97+n)*3}', hours=20-n) for n in range(5)]
        _, report = self.board(cap=3)
        self.assertEqual(self.calls, ['board', '4', '3', '2'])
        self.assertEqual(report['deferred_by_cap'], 2)
        self.assertEqual(self.waits, [m.TENNIS_READ_GAP]*3)

    def test_a_match_with_far_fewer_markets_is_left_alone(self):
        """2 Jan 2027: qualifiers showed 31 markets and no aces or double faults, main draw matches 43 and both."""
        self.matches = [self.match('q', 'Early One', 'Early Two', hours=-2, market_count=31), self.match('a', 'Main One', 'Main Two', market_count=43),
                        self.match('b', 'Main Three', 'Main Four', hours=1, market_count=41), self.match('c', 'Main Five', 'Main Six', hours=2, market_count=None)]
        _, report = self.board()
        self.assertEqual(self.calls, ['board', 'a', 'b', 'c'])
        self.assertEqual(report['few_markets'], 1)

    def test_few_markets_is_judged_against_the_same_tournament(self):
        self.matches = [self.match('q', 'Early One', 'Early Two', 'ATP Lyon', market_count=31), self.match('a', 'Main One', 'Main Two', market_count=43)]
        self.board()
        self.assertEqual(sorted(self.calls[1:]), ['a', 'q'])

    def test_the_allowance_running_out_keeps_what_was_read(self):
        self.matches.append(self.match('2', 'Player Other', 'Somebody Else', hours=2))
        self.refuse_after = 2
        data, report = self.board()
        self.assertEqual([x['id'] for x in data['matches']], ['1'])
        self.assertEqual(report['held_by_allowance'], 1)

    def test_capture_goes_to_the_matches_and_never_asks_the_old_board(self):
        with patch.object(m, 'download_response', side_effect=self.read), patch.object(m, 'download', side_effect=AssertionError('old board')), \
                patch.object(m.time, 'sleep'), patch.object(m, 'datetime', wraps=datetime) as clock:
            clock.now.side_effect = lambda tz=None: self.now
            events, receipt = m.capture('tennis', targets=[self.target(self.matches[0])], force=True)
        self.assertEqual((receipt['status'], receipt['route'], receipt['requests']), ('OK', 'per_match', 2))
        self.assertEqual(len(events), 1)

    def test_nothing_left_to_read_is_not_an_outage(self):
        self.matches = []
        with patch.object(m, 'download_response', side_effect=self.read), patch.object(m, 'datetime', wraps=datetime) as clock:
            clock.now.side_effect = lambda tz=None: self.now
            events, receipt = m.capture('tennis', force=True)
        self.assertEqual((events, receipt['status'], receipt['errors']), ([], 'NO_MATCH_TO_READ', []))

    def test_a_refused_board_is_held_not_failed(self):
        self.refuse_after = 0
        with patch.object(m, 'download_response', side_effect=self.read):
            events, receipt = m.capture('tennis', force=True)
        self.assertEqual((events, receipt['status'], receipt['errors']), ([], 'HELD_BY_ALLOWANCE', ['MOVIODDS_ALLOWANCE']))

    def test_every_match_read_failing_is_an_outage(self):
        def read(url, params, get=None, *, allow_main=False):
            if url == m.URL:
                return self.read(url, params, allow_main=allow_main)
            raise AccessFailure('MOVIODDS_ACCESS_DENIED', 403)
        with patch.object(m, 'download_response', side_effect=read), patch.object(m.time, 'sleep'), patch.object(m, 'datetime', wraps=datetime) as clock:
            clock.now.side_effect = lambda tz=None: self.now
            events, receipt = m.capture('tennis', targets=[self.target(self.matches[0])], force=True)
        self.assertEqual((events, receipt['status'], receipt['errors']), ([], 'SOURCE_FAILED', ['MOVIODDS_ACCESS_DENIED']))


class SourceCheck(unittest.TestCase):
    def test_nothing_new_to_read_counts_as_checked_and_held_counts_as_failed(self):
        from tennis_bookmaker_check import source_status
        self.assertEqual(source_status({'status': 'NO_MATCH_TO_READ', 'errors': []}, 0), 'NO_VERIFIED_MARKETS')
        self.assertEqual(source_status({'status': 'HELD_BY_ALLOWANCE', 'errors': ['MOVIODDS_ALLOWANCE']}, 0), 'SOURCE_FAILED')


class SavedMatches(unittest.TestCase):
    def test_saved_double_faults_mark_a_match_as_read(self):
        scraper = load('tennis-props-scrape-bet365')
        now = datetime(2027, 1, 2, 8, 25, tzinfo=timezone.utc)
        row = lambda **x: {'bookmaker': 'Bet365', 'market': 'double_faults', 'player': 'Nuno Borges', 'opponent': 'Sebastian Baez', 'match_start_utc': '2027-01-03T00:00:00Z', 'capture_ts': '2027-01-01T11:20:00Z', 'tournament': 'ATP - Brisbane, Australia', **x}
        with tempfile.TemporaryDirectory() as folder:
            def save(name, rows):
                with (Path(folder)/name).open('w', newline='') as f:
                    w = csv.DictWriter(f, list(row())); w.writeheader(); w.writerows(rows)
            save('bet365-lines-history-2026-12.csv', [row(player='Old One', opponent='Old Two', match_start_utc='2027-01-02T20:00:00Z')])
            save('bet365-lines-history-2027-01.csv', [row(), row(player='Aces Only', opponent='No Faults', market='aces'), row(player='Other Book', opponent='Some One', bookmaker='Ladbrokes')])
            done = scraper.saved_matches(Path(folder), now)
        self.assertEqual({tuple(sorted(pair)) for pair, _ in done}, {('nunoborges', 'sebastianbaez'), ('oldone', 'oldtwo')})


if __name__ == '__main__':
    unittest.main()
