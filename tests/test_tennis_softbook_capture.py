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
        self.assertEqual(files, ['2026/12/15/2015-prices.csv.gz', '2026/12/15/2015-raw.json.gz', '2026/12/15/2015-women.csv.gz'])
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

    def test_matches_read_before_a_refusal_are_kept(self):
        """From 5 Jan 2027 about nine calls a day are left for match odds, so a busy day's read stops part way."""
        class Denied(Exception):
            pass
        many = [{'id': i, 'home': f'Player, A{i}', 'away': f'Player, B{i}', 'date': '2026-12-16T03:30:00Z',
                 'league': {'name': 'ATP - Brisbane'}} for i in range(100, 195)]
        for error, status, failed in ((Denied, 'METER_SKIPPED', []), (RuntimeError, 'FAILED', ['odds_api'])):
            calls = []

            def odds_get(path, params):
                if path == 'events':
                    return many
                if len(calls) == 8:
                    raise error('stop')
                calls.append(path)
                return multi(params['eventIds'].split(','))

            with tempfile.TemporaryDirectory() as tmp:
                receipt = cap.capture(tmp, NOW, movi_get=board, odds_get=odds_get, players=PLAYERS)
                with gzip.open(Path(tmp) / '2026/12/15/2015-prices.csv.gz', 'rt') as handle:
                    rows = [r for r in csv.DictReader(handle) if r['bookmaker'] == 'Paddy Power']
                raw = json.loads(gzip.open(Path(tmp) / '2026/12/15/2015-raw.json.gz').read())
            self.assertEqual(len({r['event_id'] for r in rows}), 80)
            self.assertEqual(len(raw['odds_api_multi']), 80)
            self.assertEqual((receipt['odds_api']['status'], cap.failed_sources(receipt)), (status, failed))
            self.assertEqual((receipt['odds_api']['events'], receipt['odds_api']['rows']), (95, 320))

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


def women_board():
    data = board()
    q = lambda name, odds: {'group_id': '67', 'group_name': 'To Win', 'label': name, 'odds_dec': odds, 'ts': '2026-12-15T19:00:00Z', 'suspended': False}
    base = {'in_play': False, 'kickoff_utc': '2026-12-16T09:00:00Z', 'sport': 'tennis'}
    data['matches'] += [
        {'id': '7', 'home': 'Cara Y', 'away': 'Dora Z', 'league': 'Australian Open Women', **base, 'quotes': [q('Cara Y', 1.4), q('Dora Z', 2.9)]},
        {'id': '8', 'home': 'Ana W / Cara Y', 'away': 'Bea X / Dora Z', 'league': 'WTA Limoges WD', **base, 'quotes': [q('Ana W / Cara Y', 1.4)]},
        {'id': '9', 'home': 'Eva G', 'away': 'Fay H', 'league': 'W35 Lima', **base, 'quotes': [q('Eva G', 1.4)]}]
    return data


def women_events(n=1):
    return events() + [{'id': 100 + i, 'home': f'Woman{i}, Ana', 'away': f'Lady{i}, Bea', 'date': '2026-12-16T09:00:00Z',
                        'league': {'name': 'WTA 125K - Limoges, France'}} for i in range(n)] + [
        {'id': 99, 'home': 'A / B', 'away': 'C / D', 'date': '2026-12-16T09:00:00Z', 'league': {'name': 'WTA 125K - Limoges, France, Doubles'}}]


class Women(unittest.TestCase):
    """24 Dec: WTA and WTA 125 for the women's model, in their own file. Women's and men's OnCourt ids overlap."""
    def run_capture(self, tmp, found, odds_get=None, movi=women_board):
        self.calls = []
        def odds(path, params):
            self.calls.append((path, params))
            return found if path == 'events' else multi(params['eventIds'].split(','))
        return cap.capture(Path(tmp), NOW, movi_get=movi, odds_get=odds_get or odds, players=PLAYERS)

    def rows(self, tmp, name):
        with gzip.open(next(Path(tmp).rglob(name)), 'rt', encoding='utf-8') as handle:
            return list(csv.DictReader(handle))

    def test_labels(self):
        for label, tour in (('WTA Limoges', 'WTA'), ('WTA 125K - Limoges, France', 'WTA 125'), ('WTA - Brisbane, Australia', 'WTA'),
                            ('Australian Open Women', 'WTA'), ("Wimbledon - Women's Singles", 'WTA'), ('W35 Lima', ''), ('ATP Brisbane', ''),
                            ('Australian Open Men', ''), ('UTR Pro Nashville Women', ''), ('Tennis - ITF Women Lima - R16', ''),
                            ("Australian Open Women's Juniors", ''), ('Wimbledon Women Wheelchair', ''), ('United Cup', '')):
            self.assertEqual(cap.women_tour_of(label), tour, label)
        self.assertEqual(cap.tour_of('Australian Open Women'), '')

    def test_men_file_is_the_same_with_and_without_women(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.run_capture(a, women_events(60))
            self.run_capture(b, events(), movi=board)
            men = [next(Path(x).rglob('*-prices.csv.gz')).read_bytes() for x in (a, b)]
            self.assertEqual(men[0], men[1])
            self.assertEqual(len(list(Path(a).rglob('*-prices.csv.gz'))), 1)          # men's readers take every *-prices file

    def test_women_go_to_their_own_file_without_a_mans_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = women_events(1)
            found[-2]['home'] = 'Trotter, James Kent'                                # same name as a male player
            receipt = self.run_capture(tmp, found)
            rows = self.rows(tmp, '*-women.csv.gz')
            self.assertEqual({(r['bookmaker'], r['event_id'], r['tour']) for r in rows},
                             {('Bet365', '5', 'WTA'), ('Bet365', '7', 'WTA'), ('Ladbrokes', '100', 'WTA 125'), ('Paddy Power', '100', 'WTA 125')})
            self.assertEqual({r['home_oncourt_id'] + r['away_oncourt_id'] for r in rows}, {''})
            self.assertEqual((receipt['women']['status'], receipt['women']['rows'], receipt['women']['requests']), ('OK', len(rows), 1))
            raw = json.loads(gzip.open(next(Path(tmp).rglob('*-raw.json.gz'))).read())
            self.assertEqual(len(raw['odds_api_multi_women']), 1)

    def test_women_have_their_own_small_cap_after_the_men(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipt = self.run_capture(tmp, women_events(80))
            asked = [p['eventIds'].split(',') for path, p in self.calls if path == 'odds/multi']
            self.assertEqual(asked[0], ['11', '14'])
            self.assertEqual(len(asked) - 1, cap.MAX_WOMEN_CALLS)
            self.assertEqual(receipt['women']['events_skipped_by_cap'], 80 - 10 * cap.MAX_WOMEN_CALLS)
            self.assertLessEqual(1 + cap.MAX_MULTI_CALLS + cap.MAX_WOMEN_CALLS, 16)

    def test_a_women_problem_never_touches_the_men(self):
        class Denied(Exception):
            pass
        for error, status, failed in ((Denied, 'METER_SKIPPED', []), (RuntimeError, 'FAILED', ['women'])):
            def odds(path, params):
                if path == 'events':
                    return women_events(1)
                if '100' in params['eventIds']:
                    raise error('x')
                return multi(params['eventIds'].split(','))
            with tempfile.TemporaryDirectory() as tmp:
                receipt = self.run_capture(tmp, None, odds_get=odds)
                self.assertEqual((receipt['odds_api']['status'], receipt['women']['status']), ('OK', status))
                self.assertEqual(cap.failed_sources(receipt), failed)
                self.assertTrue(self.rows(tmp, '*-prices.csv.gz'))
                self.assertEqual({r['bookmaker'] for r in self.rows(tmp, '*-women.csv.gz')}, {'Bet365'})

    def test_slot_clock_reads_only_the_men_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_capture(tmp, women_events(1))
            self.assertEqual(cap.saved_capture_times(tmp), [NOW])

    def test_map_mode_uses_the_womens_players_for_the_womens_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_capture(tmp, women_events(1))
            self.assertEqual(cap.map_folder(tmp, [{'id': '77', 'name': 'Ana Woman0'}, {'id': '78', 'name': 'Bea Lady0'}], '*-women.csv.gz'), 1)
            got = {(r['home_oncourt_id'], r['away_oncourt_id']) for r in self.rows(tmp, '*-women.csv.gz') if r['event_id'] == '100'}
            self.assertEqual(got, {('77', '78')})
            self.assertNotIn('77', {r['home_oncourt_id'] for r in self.rows(tmp, '*-prices.csv.gz')})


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

    def saved(self, stamp, books=True):
        """A saved read: every read has a prices file; a read of all three books has the raw file, a Bet365-only read the board file."""
        folder = self.archive / stamp[:10].replace('-', '/')
        folder.mkdir(parents=True, exist_ok=True)
        for name in ('prices.csv.gz', 'raw.json.gz' if books else 'board.json.gz'):
            (folder / f'{stamp[11:13]}{stamp[14:16]}-{name}').write_bytes(b'')

    def test_saved_times_read_from_archive_names(self):
        self.saved('2026-12-16T08:16')
        self.saved('2026-12-16T09:17', books=False)
        at = lambda h, m: datetime(2026, 12, 16, h, m, tzinfo=timezone.utc)
        self.assertEqual(cap.saved_capture_times(self.archive), [at(8, 16), at(9, 17)])
        self.assertEqual(cap.saved_capture_times(self.archive, all_books=True), [at(8, 16)])

    def test_not_due_when_slot_already_saved(self):
        self.saved('2026-12-16T08:16')
        now = datetime(2026, 12, 16, 8, 47, tzinfo=timezone.utc)
        self.assertIsNone(cap.read_due(now, self.archive))

    def test_due_when_slot_missed(self):
        self.saved('2026-12-15T21:57')
        now = datetime(2026, 12, 16, 8, 32, tzinfo=timezone.utc)
        self.assertEqual(cap.read_due(now, self.archive), (datetime(2026, 12, 16, 8, 15, tzinfo=timezone.utc), True))

    def test_main_stops_before_any_call_when_not_due(self):
        self.saved('2026-12-16T08:16')
        out = self.archive / 'out'
        with patch.object(cap, '_live_getters', side_effect=AssertionError('no provider call allowed')), \
                patch.object(cap, '_now', return_value=datetime(2026, 12, 16, 9, 2, tzinfo=timezone.utc)):
            self.assertEqual(cap.main(['--out', str(out), '--due-in', str(self.archive)]), 0)
        self.assertFalse(out.exists() and any(out.rglob('*.gz')))


class HourlyReads(BackupClock):
    """1 January 2027: Bet365 is read every hour, at :15 UK. The 08:15, 14:15 and 20:15 reads take all three books as before; the other 21 read the Bet365 board only."""
    at = staticmethod(lambda d, h, m: datetime(2026, 12, d, h, m, tzinfo=timezone.utc))

    def test_there_is_a_slot_every_hour_and_three_of_them_read_all_books(self):
        self.assertEqual(cap.SLOTS_UK, tuple(f'{h:02d}:15' for h in range(24)))
        self.assertEqual(cap.MAIN_SLOTS_UK, ('08:15', '14:15', '20:15'))

    def test_an_hourly_slot_is_a_bet365_only_read(self):
        self.saved('2026-12-16T08:16')
        self.assertEqual(cap.read_due(self.at(16, 9, 17), self.archive), (self.at(16, 9, 15), False))

    def test_a_main_slot_reads_all_books_even_right_after_an_hourly_read(self):
        self.saved('2026-12-16T07:17', books=False)
        self.assertEqual(cap.read_due(self.at(16, 8, 17), self.archive), (self.at(16, 8, 15), True))

    def test_a_bet365_only_read_does_not_stand_in_for_a_missed_main_read(self):
        self.saved('2026-12-16T02:17')
        self.saved('2026-12-16T09:17', books=False)                     # the 08:15 read never ran; the 09:15 one did
        self.assertEqual(cap.read_due(self.at(16, 9, 47), self.archive), (self.at(16, 8, 15), True))
        self.assertEqual(cap.read_due(self.at(16, 13, 14), self.archive), (self.at(16, 8, 15), True))     # caught up within five hours, as before
        self.saved('2026-12-16T09:48')
        self.assertIsNone(cap.read_due(self.at(16, 10, 2), self.archive))

    def test_a_main_read_covers_the_hourly_slot_of_its_hour(self):
        self.saved('2026-12-16T14:17')
        self.assertIsNone(cap.read_due(self.at(16, 14, 47), self.archive))
        self.assertEqual(cap.read_due(self.at(16, 15, 17), self.archive), (self.at(16, 15, 15), False))

    def test_a_missed_hourly_slot_is_skipped_not_caught_up(self):
        self.saved('2026-12-16T08:16')
        self.assertEqual(cap.read_due(self.at(16, 9, 47), self.archive), (self.at(16, 9, 15), False))       # still inside 45 minutes
        self.assertIsNone(cap.read_due(self.at(16, 10, 2), self.archive))                                     # 47 minutes late: skipped
        self.assertEqual(cap.read_due(self.at(16, 10, 17), self.archive), (self.at(16, 10, 15), False))      # the next slot runs on time, once

    def test_an_hourly_slot_runs_once(self):
        self.saved('2026-12-16T08:16')
        self.saved('2026-12-16T09:17', books=False)
        for minute in (32, 47):
            self.assertIsNone(cap.read_due(self.at(16, 9, minute), self.archive))

    def test_slots_follow_the_uk_clock_in_summer(self):
        self.saved('2027-06-30T20:17')
        summer = lambda h, m: datetime(2027, 7, 1, h, m, tzinfo=timezone.utc)
        self.assertEqual(cap.read_due(summer(5, 17), self.archive), (summer(5, 15), False))                   # 06:15 UK
        self.assertEqual(cap.read_due(summer(7, 17), self.archive), (summer(7, 15), True))                    # 08:15 UK is the main read

    def test_the_slots_run_round_midnight(self):
        self.saved('2026-12-15T20:16')
        self.assertEqual(cap.read_due(self.at(15, 23, 32), self.archive), (self.at(15, 23, 15), False))
        self.assertEqual(cap.read_due(self.at(16, 0, 17), self.archive), (self.at(16, 0, 15), False))

    def run_main(self, now, odds=None):
        calls = {'movi': 0, 'odds': 0}

        def movi():
            calls['movi'] += 1
            return women_board()

        def odds_get(path, params):
            calls['odds'] += 1
            return events() if path == 'events' else multi(params['eventIds'].split(','))
        out = self.archive / 'out'
        with patch.object(cap, '_live_getters', return_value=(movi, odds or odds_get)), patch.object(cap, '_now', return_value=now):
            code = cap.main(['--out', str(out), '--due-in', str(self.archive), '--players', str(self.archive / 'none.csv')])
        return code, calls, sorted(p.relative_to(out).as_posix() for p in out.rglob('*') if p.is_file())

    def test_an_hourly_run_makes_one_board_request_and_no_other_call(self):
        self.saved('2026-12-16T08:16')
        def never(path, params):
            raise AssertionError('no odds-api.io call on a Bet365-only read')
        code, calls, files = self.run_main(self.at(16, 9, 17), odds=never)
        self.assertEqual((code, calls['movi']), (0, 1))
        self.assertEqual(files, ['2026/12/16/0917-board.json.gz', '2026/12/16/0917-prices.csv.gz', '2026/12/16/0917-women.csv.gz'])

    def test_a_main_run_reads_all_three_books_as_before(self):
        self.saved('2026-12-16T07:17', books=False)
        code, calls, files = self.run_main(self.at(16, 8, 17))
        self.assertEqual((code, calls['movi'], calls['odds'] >= 1), (0, 1, True))          # at least the list call to the other two books
        self.assertEqual(files, ['2026/12/16/0817-prices.csv.gz', '2026/12/16/0817-raw.json.gz', '2026/12/16/0817-women.csv.gz'])

    def test_a_run_by_hand_reads_all_three_books(self):
        calls = {'odds': 0}
        def odds_get(path, params):
            calls['odds'] += 1
            return events() if path == 'events' else multi(params['eventIds'].split(','))
        out = self.archive / 'out'
        with patch.object(cap, '_live_getters', return_value=(board, odds_get)), patch.object(cap, '_now', return_value=self.at(16, 9, 17)):
            self.assertEqual(cap.main(['--out', str(out), '--players', str(self.archive / 'none.csv')]), 0)
        self.assertGreaterEqual(calls['odds'], 1)
        self.assertTrue(list(out.rglob('*-raw.json.gz')))

    def test_a_bet365_only_read_saves_the_same_bet365_rows_as_a_read_of_all_books(self):
        def odds_get(path, params):
            return events() if path == 'events' else multi(params['eventIds'].split(','))
        rows = lambda tmp, name: list(csv.DictReader(gzip.open(next(Path(tmp).rglob(name)), 'rt', encoding='utf-8')))
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            full = cap.capture(Path(a), NOW, movi_get=women_board, odds_get=odds_get, players=PLAYERS)
            only = cap.capture(Path(b), NOW, movi_get=women_board, odds_get=None, players=PLAYERS, books=False)
            for name in ('*-prices.csv.gz', '*-women.csv.gz'):
                self.assertEqual([r for r in rows(a, name) if r['bookmaker'] == 'Bet365'], rows(b, name))
                self.assertTrue(rows(b, name))
            men = len(rows(b, '*-prices.csv.gz'))
            raw = json.loads(gzip.open(next(Path(b).rglob('*-board.json.gz'))).read())
        self.assertEqual((only['read'], full['read']), ('bet365', 'all'))
        self.assertEqual((only['bet365']['requests'], only['odds_api'], only['women']['requests']), (1, {'status': 'NOT_READ', 'requests': 0, 'rows': 0}, 0))
        self.assertEqual((cap.failed_sources(only), only['rows'], 'moviodds_board' in raw, 'odds_api_events' in raw), ([], men, True, False))

    def test_the_soft_book_scorer_reads_a_main_read_and_passes_over_a_bet365_only_one(self):
        # the soft-book forward test was registered on the three main reads: its reader goes by the raw file only a main read saves
        import tennis_softbook_score as score
        def odds_get(path, params):
            return events() if path == 'events' else multi(params['eventIds'].split(','))
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            cap.capture(Path(a), NOW, movi_get=women_board, odds_get=odds_get, players=PLAYERS)
            cap.capture(Path(b), NOW, movi_get=women_board, odds_get=None, players=PLAYERS, books=False)
            self.assertTrue(score.read_prices(a))
            self.assertEqual((score.read_prices(b), score.price_files(b)[1]), ([], 1))

    def test_a_failed_board_read_on_an_hourly_run_is_reported_and_a_meter_refusal_is_not(self):
        class Denied(Exception):
            pass
        for error, code in ((RuntimeError, 1), (Denied, 0)):
            def movi():
                raise error('x')
            with tempfile.TemporaryDirectory() as tmp:
                receipt = cap.capture(Path(tmp), NOW, movi_get=movi, odds_get=None, players=PLAYERS, books=False)
            self.assertEqual(1 if cap.failed_sources(receipt) else 0, code)
