"""Bet365 keeper saves and headed SOT from MoviOdds' per-match route (11 Dec 2026).

Since 5-7 Dec the all-matches board returns main lines only. The per-match
route (/quotes?fi=<id>) still carries the full Bet365 ladders, so the capture
reads it for target matches close to kickoff. Keeper prices from it are shown
as unconfirmed, and count only once Dot's bet365.com spot checks pass the gate.
"""
import copy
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
import moviodds_prices as adapter
import goalkeeper_quote_integrity as integrity
import bet365_keeper_spot_checks as spot
from moviodds_auth import AccessFailure


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checks(count, first, days, aligned=True):
    step = timedelta(days=days)/max(count-1, 1)
    return {'checks': [{'checked_at': (first+min(i*step, timedelta(days=days))).isoformat().replace('+00:00', 'Z'), 'fixture': f'F{i}',
                        'keeper': f'Keeper {i}', 'labels_aligned': aligned, 'rungs': 5, 'exact_prices': 5}
                       for i in range(count)]}


class PerMatchRoute(unittest.TestCase):
    def setUp(self):
        raw = json.loads((SCRIPTS/'tests/fixtures/moviodds-gk-atomic.json').read_text())
        self.live = raw['live']
        self.now = datetime(2026, 11, 6, 17, 16, 20, tzinfo=timezone.utc)
        listing = copy.deepcopy(raw['board'])
        for m in listing['matches']:
            m['quotes'] = []
            m.pop('group_status', None)
        listing.update(site='com', markets='main', server_time='2026-11-06T17:16:15Z')
        self.listing = listing
        self.targets = [{'id': 'E'+m['id'], 'home': m['home'], 'away': m['away'], 'date': m['kickoff_utc'],
                         'league': {'slug': adapter.LEAGUES[m['league']]}} for m in listing['matches']]
        self.calls = []
        self.closed = tempfile.TemporaryDirectory()
        path = Path(self.closed.name)/'checks.json'
        path.write_text(json.dumps(checks(6, self.now-timedelta(hours=1), 0)))
        self.gate = patch.object(spot, 'PATH', path)
        self.gate.start()

    def tearDown(self):
        self.gate.stop()
        self.closed.cleanup()

    def fake(self, url, params, get=None, *, allow_main=False):
        self.calls.append((url, dict(params)))
        if url == adapter.URL:
            if params.get('groups') and not allow_main:
                raise AccessFailure('MOVIODDS_MAIN_LINES_ONLY', 200)
            return copy.deepcopy(self.listing)
        return copy.deepcopy(self.live[params['fi']])

    def capture(self, **kw):
        with patch.object(adapter, 'download_response', side_effect=self.fake), \
             patch.object(adapter, 'enabled', return_value=True), \
             patch.object(adapter, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = self.now
            return adapter.capture('soccer', targets=self.targets, verify_goalkeepers=True, **kw)

    def test_main_lines_board_falls_back_to_per_match_reads_near_kickoff_only(self):
        events, receipt = self.capture()
        reads = [p['fi'] for url, p in self.calls if url == adapter.QUOTES_URL]
        # Venezia v Udinese kicks off in 149 minutes; Paderborn v Frankfurt tomorrow is left for a later run.
        self.assertEqual(reads, ['202802859'])
        self.assertEqual(receipt['route'], 'per_match')
        self.assertEqual(receipt['requests'], 3)   # failed board + listing + one match
        self.assertEqual(receipt['per_match']['deferred_outside_window'], 1)
        self.assertNotIn('MOVIODDS_MAIN_LINES_ONLY', receipt.get('errors', []))

    def test_a_day_without_games_is_not_a_feed_failure(self):
        """21 to 23 December: no games, so no fallback, and the old board error read as a two-day outage."""
        payload = [{'id': 1, 'bookmakers': {'Grosvenor': []}}]
        with patch.object(adapter, 'download_response', side_effect=self.fake), patch.object(adapter, 'enabled', return_value=True):
            merged, receipt = adapter.merge_football(payload, [])
        self.assertEqual((receipt['status'], receipt['errors'], receipt['requests']), ('NO_TARGETS', [], 0))
        self.assertEqual((merged, self.calls), (payload, []))
        with patch.object(adapter, 'enabled', return_value=False):
            self.assertEqual(adapter.merge_football(payload, [])[1]['status'], 'DISABLED')

    def test_run_cap_limits_per_match_reads(self):
        with patch.object(adapter, 'PER_MATCH_WITHIN', timedelta(days=2)), patch.object(adapter, 'PER_MATCH_RUN_CAP', 1):
            _, receipt = self.capture()
        self.assertEqual(sum(url == adapter.QUOTES_URL for url, _ in self.calls), 1)
        self.assertEqual(receipt['per_match']['deferred_by_cap'], 1)

    def test_keeper_ladder_gets_match_proof_but_stays_held_while_gate_closed(self):
        events, receipt = self.capture()
        market = [m for e in events for m in e['bookmakers']['Bet365'] if m['source_group_id'] == '177703'][0]
        okoye = {p['label']: p for p in market['odds'] if p['label'] == 'Maduka Okoye' and p['hdp'] == 3.5}['Maduka Okoye']
        proof = json.loads(okoye['quote_verification'])
        self.assertEqual(proof['version'], integrity.MATCH_VERSION)
        self.assertEqual((proof['line'], proof['odds_decimal'], proof['event_id']), (3.5, 1.9091, 'E202802859'))
        row = {'bookmaker': 'Bet365', 'source': 'moviodds_bet365', 'event_id': 'E202802859', 'player': 'Maduka Okoye',
               'side': 'over', 'line': '3.5', 'odds_decimal': '1.9091', 'captured_at': market['captured_at'],
               'quote_verification': okoye['quote_verification']}
        self.assertTrue(integrity.display_quote(row))
        self.assertFalse(integrity.verified_quote(row))
        self.assertEqual(integrity.current_quote_issue(row), integrity.REASON)
        self.assertEqual(integrity.recorded_quote_issue(row), integrity.REASON)
        self.assertEqual(receipt['goalkeeper_display_only'], 11)

    def test_open_gate_lets_the_same_proof_count(self):
        events, _ = self.capture()
        market = [m for e in events for m in e['bookmakers']['Bet365'] if m['source_group_id'] == '177703'][0]
        quote = market['odds'][0]
        row = {'bookmaker': 'Bet365', 'event_id': 'E202802859', 'player': quote['label'], 'side': 'over',
               'line': str(quote['hdp']), 'odds_decimal': str(quote['over']), 'captured_at': market['captured_at'],
               'quote_verification': quote['quote_verification']}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'open.json'
            path.write_text(json.dumps(checks(30, self.now-timedelta(days=8), 7)))
            with patch.object(spot, 'PATH', path):
                self.assertTrue(integrity.verified_quote(row))
                self.assertIsNone(integrity.current_quote_issue(row))
                # Never carried over to another price, line or keeper.
                for change in ({'odds_decimal': '2.0'}, {'line': '4.5'}, {'player': 'Someone Else'}, {'event_id': 'E1'}):
                    self.assertFalse(integrity.verified_quote({**row, **change}))

    def test_shifted_ladder_is_dropped_not_shown(self):
        # The 28 Nov fault: a keeper's 4+ price sitting on the 3+ label makes the ladder non-increasing.
        live = self.live['202802859']
        for q in live['quotes']:
            if q['line'] == 'Maduka Okoye' and q['side'] == '3+':
                q['odds_dec'], q['odds_frac'] = 1.9090909090909092, '10/11'
        events, receipt = self.capture()
        labels = {p['label'] for e in events for m in e['bookmakers']['Bet365'] if m['source_group_id'] == '177703' for p in m['odds']}
        self.assertNotIn('Maduka Okoye', labels)
        self.assertIn('Filip Stankovic', labels)
        self.assertEqual(receipt['goalkeeper_match_checks']['inconsistent_ladder'], 6)

    def test_label_and_handicap_must_agree(self):
        for q in self.live['202802859']['quotes']:
            if q['line'] == 'Filip Stankovic' and q['side'] == '4+':
                q['handicap'] = '2.5'
        events, _ = self.capture()
        stankovic = [p for e in events for m in e['bookmakers']['Bet365'] for p in m['odds'] if p['label'] == 'Filip Stankovic']
        self.assertEqual(stankovic, [])

    def test_wrong_fixture_response_is_never_used(self):
        self.live['202802859']['fixture'] = '999'
        events, receipt = self.capture()
        self.assertEqual(events, [])
        self.assertEqual(receipt['per_match']['wrong_fixture'], 1)

    def test_failed_match_read_does_not_stop_other_matches(self):
        def flaky(url, params, get=None, *, allow_main=False):
            if params.get('fi') == '202802859':
                raise AccessFailure('MOVIODDS_RATE_LIMITED', 429)
            return self.fake(url, params, get, allow_main=allow_main)
        with patch.object(adapter, 'PER_MATCH_WITHIN', timedelta(days=2)), \
             patch.object(adapter, 'download_response', side_effect=flaky), \
             patch.object(adapter, 'enabled', return_value=True), \
             patch.object(adapter, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = self.now
            events, receipt = adapter.capture('soccer', targets=self.targets, verify_goalkeepers=True)
        self.assertEqual(receipt['per_match']['errors'], {'MOVIODDS_RATE_LIMITED': 1})
        self.assertEqual(receipt['status'], 'PARTIAL_SOURCE_FAILURE')
        self.assertEqual(sum(url == adapter.QUOTES_URL for url, _ in self.calls), 1)

    def test_all_match_reads_failing_is_a_source_failure(self):
        def refused(url, params, get=None, *, allow_main=False):
            if url == adapter.QUOTES_URL:
                raise AccessFailure('MOVIODDS_KEY_REJECTED', 401)
            return self.fake(url, params, get, allow_main=allow_main)
        with patch.object(adapter, 'download_response', side_effect=refused), \
             patch.object(adapter, 'enabled', return_value=True), \
             patch.object(adapter, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = self.now
            events, receipt = adapter.capture('soccer', targets=self.targets, verify_goalkeepers=True)
        self.assertEqual((events, receipt['status'], receipt['errors']), ([], 'SOURCE_FAILED', ['MOVIODDS_KEY_REJECTED']))

    def test_held_display_rows_are_kept_apart_from_the_price_history(self):
        events, _ = self.capture()
        capture = load('goalkeeper-saves-capture')
        held = []
        rows = capture.extract_rows(events, {}, bookmaker_name='Bet365', captured_at='unused',
                                    capture_mode='publication', held=held)
        self.assertEqual(rows, [])
        self.assertEqual(len(held), 11)
        self.assertTrue(all(r['bookmaker'] == 'Bet365' and r['side'] == 'over' for r in held))


class Headed(unittest.TestCase):
    def test_headed_sot_comes_through_the_per_match_route(self):
        raw = json.loads((SCRIPTS/'tests/fixtures/moviodds-headed.json').read_text())
        now = datetime(2026, 10, 28, 18, 30, 4, tzinfo=timezone.utc)
        match = raw['matches'][0]
        live = {'site': 'com', 'fixture': match['id'], 'server_time': raw['server_time'], 'source': 'live-fetch',
                'group_status': match['group_status'], 'quotes': match['quotes']}
        listing = {'site': 'com', 'markets': 'main', 'server_time': raw['server_time'],
                   'matches': [{**{k: v for k, v in match.items() if k not in ('quotes', 'group_status')}, 'quotes': []}]}
        target = {'id': 71945354, 'home': 'Monza', 'away': 'Napoli', 'date': match['kickoff_utc'], 'league': {'slug': 'italy-serie-a'}}

        def fake(url, params, get=None, *, allow_main=False):
            if url == adapter.URL:
                if params.get('groups') and not allow_main:
                    raise AccessFailure('MOVIODDS_MAIN_LINES_ONLY', 200)
                return copy.deepcopy(listing)
            return copy.deepcopy(live)
        with patch.object(adapter, 'download_response', side_effect=fake), \
             patch.object(adapter, 'enabled', return_value=True), \
             patch.object(adapter, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = now
            events, receipt = adapter.capture('soccer', targets=[target])
        market = events[0]['bookmakers']['Bet365'][0]
        self.assertEqual((market['name'], len(market['odds'])), ('Player Headed Shots on Target', 72))
        self.assertEqual(receipt['route'], 'per_match')


class SpotCheckGate(unittest.TestCase):
    def status(self, payload, now):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'checks.json'
            path.write_text(json.dumps(payload))
            return spot.gate_status(now, path=path)

    def test_seeded_one_day_of_checks_keeps_gate_closed(self):
        now = datetime(2026, 12, 11, 17, tzinfo=timezone.utc)
        state = self.status(checks(6, now-timedelta(hours=1), 0), now)
        self.assertFalse(state['open'])
        self.assertEqual(state['reason'], 'fewer_than_30_keepers')

    def test_thirty_aligned_keepers_over_a_week_open_it(self):
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)
        self.assertTrue(self.status(checks(30, now-timedelta(days=7), 7), now)['open'])

    def test_any_misaligned_check_closes_it(self):
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)
        payload = checks(30, now-timedelta(days=7), 7)
        payload['checks'][3]['labels_aligned'] = False
        state = self.status(payload, now)
        self.assertEqual((state['open'], state['reason']), (False, 'label_mismatch_found'))

    def test_short_span_or_stale_checks_keep_it_closed(self):
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)
        self.assertEqual(self.status(checks(30, now-timedelta(days=3), 3), now)['reason'], 'checks_span_under_7_days')
        self.assertEqual(self.status(checks(30, now-timedelta(days=20), 7), now)['reason'], 'no_check_in_last_7_days')

    def test_checks_after_the_quote_do_not_count_for_it(self):
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)
        payload = checks(30, now-timedelta(days=7), 7)
        self.assertFalse(self.status(payload, now-timedelta(days=2))['open'])

    def test_missing_or_broken_file_is_closed(self):
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)
        self.assertFalse(spot.gate_status(now, path=Path('/nonexistent/checks.json'))['open'])
        self.assertFalse(self.status({'checks': 'x'}, now)['open'])

    def test_repository_file_holds_dots_11_dec_checks_and_is_closed(self):
        state = spot.gate_status(datetime(2026, 12, 11, 17, tzinfo=timezone.utc))
        self.assertEqual((state['open'], state['keepers']), (False, 6))


class CountLegRetired(unittest.TestCase):
    def test_team_shots_moviodds_leg_spends_no_request(self):
        import moviodds_count_prices as counts
        with patch.object(counts.source, 'download', side_effect=AssertionError('no request')):
            payload, receipt = counts.capture_and_merge([{'id': 1}], [{'id': 1}])
        self.assertEqual((payload, receipt['status'], receipt['requests']), ([{'id': 1}], 'RETIRED', 0))


if __name__ == '__main__':
    unittest.main()
