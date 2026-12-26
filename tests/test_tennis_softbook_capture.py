import csv, gzip, json, sys, tempfile, unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_softbook_capture as cap

NOW = datetime(2026, 12, 15, 20, 15, tzinfo=timezone.utc)


def board():
    q = lambda gid, name, side, line, odds, **kw: {'fixture_id': '1', 'group_id': gid, 'group_name': name, 'market_id': 'm' + gid,
                                                   'side': side, 'line': line, 'odds_dec': odds, 'ts': '2026-12-15T19:00:00Z',
                                                   'suspended': False, 'phase': 'prematch', **kw}
    return {'site': 'com', 'markets': 'main', 'matches': [
        {'id': '1', 'home': 'James Kent Trotter', 'away': 'Yaroslav Demin', 'league': 'Challenger Nonthaburi',
         'in_play': False, 'kickoff_utc': '2026-12-16T03:30:00Z', 'sport': 'tennis',
         'quotes': [q('67', 'To Win', 'James Kent Trotter', 'Match', 2.1), q('67', 'To Win', 'Yaroslav Demin', 'Match', 1.66),
                    q('83', 'Match Handicap (Games)', 'Yaroslav Demin', '-2.5', 1.83, handicap='-2.5')]},
        {'id': '2', 'home': 'A One', 'away': 'B Two', 'league': 'ATP Brisbane', 'in_play': True,
         'kickoff_utc': '2026-12-15T19:00:00Z', 'sport': 'tennis', 'quotes': [q('67', 'To Win', 'A One', 'Match', 1.5)]},
        {'id': '3', 'home': 'C Three', 'away': 'D Four', 'league': 'M15 Antalya', 'in_play': False,
         'kickoff_utc': '2026-12-16T09:00:00Z', 'sport': 'tennis', 'quotes': [q('67', 'To Win', 'C Three', 'Match', 1.5)]},
        {'id': '4', 'home': 'E Five / F Six', 'away': 'G Seven / H Eight', 'league': 'Challenger Nonthaburi MD', 'in_play': False,
         'kickoff_utc': '2026-12-16T09:00:00Z', 'sport': 'tennis', 'quotes': [q('67', 'To Win', 'E Five / F Six', 'Match', 1.5)]},
        {'id': '5', 'home': 'Ana W', 'away': 'Bea X', 'league': 'WTA Limoges', 'in_play': False,
         'kickoff_utc': '2026-12-16T09:00:00Z', 'sport': 'tennis', 'quotes': [q('67', 'To Win', 'Ana W', 'Match', 1.5)]},
        {'id': '6', 'home': 'Old Start', 'away': 'Past Man', 'league': 'ATP Brisbane', 'in_play': False,
         'kickoff_utc': '2026-12-15T10:00:00Z', 'sport': 'tennis', 'quotes': [q('67', 'To Win', 'Old Start', 'Match', 1.5)]},
    ]}


def events():
    return [
        {'id': 11, 'home': 'Trotter, James Kent', 'away': 'Demin, Yaroslav', 'date': '2026-12-16T03:30:00Z',
         'league': {'name': 'Challenger - Nonthaburi 4, Thailand'}},
        {'id': 12, 'home': 'Delaney J / Purcell M', 'away': 'Hsieh C-P / Zheng B', 'date': '2026-12-16T04:40:00Z',
         'league': {'name': 'Challenger - Nonthaburi 4, Thailand, Doubles'}},
        {'id': 13, 'home': 'Amy Stevens', 'away': 'Ashleigh Simes', 'date': '2026-12-15T22:00:00Z',
         'league': {'name': 'Tennis - ITF Women Tauranga - R1'}},
        {'id': 14, 'home': 'Fitriadi, M Rifqi', 'away': 'Strombachs, Robert', 'date': '2026-12-16T04:40:00Z',
         'league': {'name': 'ATP - Brisbane, Australia'}},
    ]


def multi(ids):
    out = []
    for i in ids:
        out.append({'id': int(i), 'bookmakers': {
            'Ladbrokes': [{'name': 'ML', 'updatedAt': '2026-12-15T14:18:39Z', 'odds': [{'home': '2.10', 'away': '1.65'}]}],
            'Paddy Power': [{'name': 'ML', 'updatedAt': '2026-12-15T10:00:00Z', 'odds': [{'home': '2.05', 'away': '1.70'}]}]}})
    return out


PLAYERS = [
    {'id': '62166', 'name': 'James Kent Trotter'}, {'id': '75586', 'name': 'Alex Kobelt/James Kent Trotter'},
    {'id': '85075', 'name': 'Yaroslav Demin'}, {'id': '58441', 'name': 'Fitriadi M Rifqi'},
    {'id': '64479', 'name': 'Robert Strombachs'}, {'id': '1', 'name': 'Same Name'}, {'id': '2', 'name': 'Same Name'},
    {'id': '12100', 'name': 'Marat Sharipov (KAZ)'}, {'id': '80183', 'name': 'Marat Sharipov'},
]


class Bet365Board(unittest.TestCase):
    def test_keeps_prematch_atp_and_challenger_singles_only(self):
        rows, skipped = cap.normalize_bet365(board(), NOW)
        self.assertEqual({r['event_id'] for r in rows}, {'1'})
        self.assertEqual(skipped['in_play_or_started'], 2)
        self.assertEqual(skipped['not_atp_or_challenger'], 2)
        self.assertEqual(skipped['doubles'], 1)

    def test_rows_carry_capture_time_price_time_and_market(self):
        rows, _ = cap.normalize_bet365(board(), NOW)
        win = [r for r in rows if r['market'] == 'ML']
        self.assertEqual(len(win), 2)
        r = win[0]
        self.assertEqual(r['captured_at'], NOW.isoformat())
        self.assertEqual(r['price_time'], '2026-12-15T19:00:00Z')
        self.assertEqual(r['kickoff_utc'], '2026-12-16T03:30:00Z')
        self.assertEqual((r['bookmaker'], r['tour']), ('Bet365', 'Challenger'))
        spread = [r for r in rows if r['group_name'].startswith('Match Handicap')]
        self.assertEqual(spread[0]['market'], 'spread')
        self.assertEqual(spread[0]['handicap'], '-2.5')

    def test_unknown_group_kept_with_its_own_name(self):
        b = board(); b['matches'][0]['quotes'].append({**b['matches'][0]['quotes'][0], 'group_id': '999', 'group_name': 'Set Betting'})
        rows, _ = cap.normalize_bet365(b, NOW)
        self.assertIn('other', {r['market'] for r in rows})


class OddsApi(unittest.TestCase):
    def test_event_filter(self):
        kept, skipped = cap.select_events(events(), NOW)
        self.assertEqual([e['id'] for e in kept], [11, 14])
        self.assertEqual(skipped['doubles'], 1)
        self.assertEqual(skipped['not_atp_or_challenger'], 1)

    def test_rows_flip_last_first_names_and_keep_update_time(self):
        kept, _ = cap.select_events(events(), NOW)
        rows = cap.normalize_odds_api(kept, multi([11, 14]), NOW)
        lad = [r for r in rows if r['bookmaker'] == 'Ladbrokes' and r['event_id'] == '11']
        self.assertEqual({(r['side'], r['price']) for r in lad}, {('James Kent Trotter', '2.10'), ('Yaroslav Demin', '1.65')})
        self.assertEqual(lad[0]['price_time'], '2026-12-15T14:18:39Z')
        self.assertEqual(lad[0]['tour'], 'Challenger')
        self.assertEqual({r['bookmaker'] for r in rows}, {'Ladbrokes', 'Paddy Power'})


class OnCourtIds(unittest.TestCase):
    def setUp(self):
        self.index = cap.player_index(PLAYERS)

    def test_exact_singles_name(self):
        self.assertEqual(cap.oncourt_id('James Kent Trotter', self.index), '62166')

    def test_reversed_order_and_accents(self):
        self.assertEqual(cap.oncourt_id('M Rifqi Fitriadi', self.index), '58441')
        self.assertEqual(cap.oncourt_id('Robert Strómbachs', self.index), '64479')

    def test_ambiguous_and_unknown_left_blank(self):
        self.assertEqual(cap.oncourt_id('Same Name', self.index), '')
        self.assertEqual(cap.oncourt_id('Nobody Here', self.index), '')

    def test_country_suffix_is_not_the_same_name(self):
        self.assertEqual(cap.oncourt_id('Marat Sharipov', self.index), '80183')

    def test_add_ids_fills_both_players(self):
        rows = [{'home': 'James Kent Trotter', 'away': 'Yaroslav Demin'}]
        cap.add_oncourt_ids(rows, self.index)
        self.assertEqual((rows[0]['home_oncourt_id'], rows[0]['away_oncourt_id']), ('62166', '85075'))


class Capture(unittest.TestCase):
    def test_request_counts_and_files(self):
        calls = {'movi': 0, 'events': 0, 'multi': 0}

        def movi():
            calls['movi'] += 1
            return board()

        def odds(path, params):
            calls[path.split('/')[-1]] += 1
            return events() if path == 'events' else multi(params['eventIds'].split(','))
        with tempfile.TemporaryDirectory() as tmp:
            receipt = cap.capture(Path(tmp), NOW, movi_get=movi, odds_get=odds, players=PLAYERS)
            files = sorted(p.relative_to(tmp).as_posix() for p in Path(tmp).rglob('*') if p.is_file())
            with gzip.open(Path(tmp) / '2026/12/15/2015-prices.csv.gz', 'rt', encoding='utf-8') as h:
                rows = list(csv.DictReader(h))
        self.assertEqual(calls, {'movi': 1, 'events': 1, 'multi': 1})
        self.assertEqual(files, ['2026/12/15/2015-prices.csv.gz', '2026/12/15/2015-raw.json.gz'])
        self.assertEqual(receipt['rows'], len(rows))
        self.assertEqual({r['bookmaker'] for r in rows}, {'Bet365', 'Ladbrokes', 'Paddy Power'})
        self.assertTrue(all(r['home_oncourt_id'] for r in rows if r['event_id'] in ('1', '11')))

    def test_multi_calls_are_capped(self):
        many = [{'id': i, 'home': f'P{i}', 'away': f'Q{i}', 'date': '2026-12-16T10:00:00Z',
                 'league': {'name': 'Challenger - Somewhere'}} for i in range(1, 501)]
        calls = []

        def odds(path, params):
            calls.append(path)
            return many if path == 'events' else []
        with tempfile.TemporaryDirectory() as tmp:
            receipt = cap.capture(Path(tmp), NOW, movi_get=board, odds_get=odds, players=[])
        self.assertEqual(calls.count('odds/multi'), cap.MAX_MULTI_CALLS)
        self.assertEqual(receipt['odds_api']['events_skipped_by_cap'], 500 - 10 * cap.MAX_MULTI_CALLS)

    def test_one_source_failing_keeps_the_other(self):
        def broken():
            raise RuntimeError('boom')

        def odds(path, params):
            return events() if path == 'events' else multi(params['eventIds'].split(','))
        with tempfile.TemporaryDirectory() as tmp:
            receipt = cap.capture(Path(tmp), NOW, movi_get=broken, odds_get=odds, players=PLAYERS)
        self.assertEqual(receipt['bet365']['status'], 'FAILED')
        self.assertEqual(receipt['bet365']['error'], 'RuntimeError')
        self.assertEqual(receipt['odds_api']['status'], 'OK')
        self.assertGreater(receipt['rows'], 0)

    def test_meter_refusal_is_a_skip_not_a_failure(self):
        class Denied(Exception):
            pass

        def refused():
            raise Denied('daily priority headroom')
        with tempfile.TemporaryDirectory() as tmp:
            receipt = cap.capture(Path(tmp), NOW, movi_get=refused, odds_get=lambda p, q: [], players=[])
        self.assertEqual(receipt['bet365']['status'], 'METER_SKIPPED')
        self.assertEqual(cap.failed_sources(receipt), [])

    def test_real_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipt = cap.capture(Path(tmp), NOW, movi_get=lambda: (_ for _ in ()).throw(ValueError('x')),
                                  odds_get=lambda p, q: [], players=[])
        self.assertEqual(cap.failed_sources(receipt), ['bet365'])

    def test_map_mode_fills_ids_in_saved_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cap.capture(Path(tmp), NOW, movi_get=board, odds_get=lambda p, q: [], players=[])
            changed = cap.map_folder(Path(tmp), PLAYERS)
            with gzip.open(Path(tmp) / '2026/12/15/2015-prices.csv.gz', 'rt', encoding='utf-8') as h:
                rows = list(csv.DictReader(h))
        self.assertEqual(changed, 1)
        self.assertEqual(rows[0]['home_oncourt_id'], '62166')

    def test_receipt_never_holds_keys_or_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipt = cap.capture(Path(tmp), NOW, movi_get=board, odds_get=lambda p, q: [], players=[])
        text = json.dumps(receipt)
        self.assertNotIn('apiKey', text)
        self.assertNotIn('http', text)


class Bet365MatchWinnerSide(unittest.TestCase):
    """Since the first capture the board names match-winner players in 'label', not 'side'. Every saved
    Bet365 match-winner row had a blank side, so the scorer read it as one side only."""

    def test_side_comes_from_the_label_when_blank(self):
        b = board()
        for quote in b['matches'][0]['quotes'][:2]:
            quote['label'] = quote.pop('side')
        rows, _ = cap.normalize_bet365(b, NOW)
        self.assertEqual([r['side'] for r in rows if r['market'] == 'ML'], ['James Kent Trotter', 'Yaroslav Demin'])

    def test_a_label_is_never_used_as_a_side_in_other_markets(self):
        b = board()
        quote = b['matches'][0]['quotes'][2]
        quote['label'] = '-2.5'
        quote.pop('side')
        rows, _ = cap.normalize_bet365(b, NOW)
        self.assertEqual([r['side'] for r in rows if r['market'] == 'spread'], [''])

    def test_scorer_accepts_the_saved_rows(self):
        import tennis_softbook_score as score
        b = board()
        for quote in b['matches'][0]['quotes'][:2]:
            quote['label'] = quote.pop('side')
        rows, _ = cap.normalize_bet365(b, NOW)
        cap.add_oncourt_ids(rows, cap.player_index(PLAYERS))
        self.assertEqual([x['status'] for x in score.listings(rows)], ['ok'])


if __name__ == '__main__':
    unittest.main()


class BackupClock(unittest.TestCase):
    """Started every 15 minutes by the tennis clock; captures only once per UK slot."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.archive = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def saved(self, stamp):
        folder = self.archive / stamp[:10].replace('-', '/')
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{stamp[11:13]}{stamp[14:16]}-prices.csv.gz').write_bytes(b'')

    def test_saved_times_read_from_archive_names(self):
        self.saved('2026-12-16T08:16')
        (self.archive / '2026/12/16/0816-raw.json.gz').write_bytes(b'')
        self.assertEqual(cap.saved_capture_times(self.archive), [datetime(2026, 12, 16, 8, 16, tzinfo=timezone.utc)])

    def test_not_due_when_slot_already_saved(self):
        self.saved('2026-12-16T08:16')
        now = datetime(2026, 12, 16, 8, 47, tzinfo=timezone.utc)
        self.assertIsNone(cap.slot_due(now, self.archive))

    def test_due_when_slot_missed(self):
        self.saved('2026-12-15T21:57')
        now = datetime(2026, 12, 16, 8, 32, tzinfo=timezone.utc)
        self.assertEqual(cap.slot_due(now, self.archive), datetime(2026, 12, 16, 8, 15, tzinfo=timezone.utc))

    def test_main_stops_before_any_call_when_not_due(self):
        self.saved('2026-12-16T08:16')
        out = self.archive / 'out'
        with patch.object(cap, '_live_getters', side_effect=AssertionError('no provider call allowed')), \
                patch.object(cap, '_now', return_value=datetime(2026, 12, 16, 9, 2, tzinfo=timezone.utc)):
            self.assertEqual(cap.main(['--out', str(out), '--due-in', str(self.archive)]), 0)
        self.assertFalse(out.exists() and any(out.rglob('*.gz')))
