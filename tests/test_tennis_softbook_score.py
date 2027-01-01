import csv, gzip, hashlib, io, json, math, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_softbook_capture as cap
import tennis_softbook_forecast as fc
import tennis_softbook_score as sc

UTC = timezone.utc
T = lambda text: datetime.fromisoformat(text).replace(tzinfo=UTC)
# Made-up values only. The real weights and money rule live in a private file, never in the repo.
RULES = {'weights': {'Challenger': {'book': 0.5, 'model': 0.5}, 'ATP main': {'book': 0.4, 'model': 0.6}},
         'ev_min': 0.05, 'ev_max': 0.40, 'max_odds': 5.0, 'looks': [2, 4], 'final_date': '2027-06-30',
         'primary': {'bookmaker': 'Bet365', 'segments': ['Challenger', 'ATP main']}}


def price(book, event, home, away, side, odds, *, run='2026-12-16T08:15:00+00:00', kickoff='2026-12-16T12:00:00Z',
          price_time='2026-12-16T08:00:00Z', ids=('1', '2'), suspended='False', market='ML', league='Challenger Test'):
    return {'captured_at': run, 'source': 'x', 'bookmaker': book, 'event_id': event, 'league': league, 'tour': 'Challenger',
            'kickoff_utc': kickoff, 'home': home, 'away': away, 'home_oncourt_id': ids[0], 'away_oncourt_id': ids[1],
            'market': market, 'group_id': '', 'group_name': 'ML', 'side': side, 'line': '', 'handicap': '',
            'price': str(odds), 'price_time': price_time, 'suspended': suspended}


def pair(book='Bet365', event='e1', odds=(2.10, 1.70), **kw):
    return [price(book, event, 'Ada One', 'Ben Two', 'Ada One', odds[0], **kw),
            price(book, event, 'Ada One', 'Ben Two', 'Ben Two', odds[1], **kw)]


def write_prices(folder, rows, hourly=()):
    """One price file per run, as the capture saves them. A main read has its raw file beside it; a run named in `hourly` is a
    Bet365-only read, saved with a board file instead."""
    by_run = {}
    for r in rows:
        by_run.setdefault(r['captured_at'], []).append(r)
    for run, part in by_run.items():
        stamp = datetime.fromisoformat(run)
        path = Path(folder) / f'{stamp:%Y/%m/%d}' / f'{stamp:%H%M}-prices.csv.gz'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_name(f"{stamp:%H%M}-{'board' if run in hourly else 'raw'}.json.gz").write_bytes(gzip.compress(b'{}'))
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=cap.FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(part)
        path.write_bytes(gzip.compress(text.getvalue().encode()))


def forecast_file(out, when, rows, train_through):
    """rows: (tour_id, level, best_of, p1, p2, chance for the lower id, listed_round)."""
    recs = [{'tour_id': t, 'tournament': f'Tour {t}', 'level': lv, 'court_id': 1, 'best_of': bo, 'p1_id': a, 'p2_id': b,
             'listed': int(rd != ''), 'listed_round': rd, 'p_f1': p, 'cal_slope': 1.0, 'fit_year': 2026} for t, lv, bo, a, b, p, rd in rows]
    meta = {'ratings_day': train_through[:10], 'train_through': train_through, 'export_completed_at': train_through,
            'code_sha256': 'c', 'train_rows_sha256': 't'}
    return fc.write_forecasts(out, T(when), recs, meta)[0]


def write_results(folder, games=(), nonplayed=()):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'games_atp.csv').open('w', newline='') as handle:
        w = csv.writer(handle)
        w.writerow(['winner_id', 'loser_id', 'tour_id', 'round_id', 'result', 'date'])
        w.writerows(games)
    with (folder / 'nonplayed-results_atp.csv').open('w', newline='') as handle:
        w = csv.writer(handle)
        w.writerow(['winner_id', 'loser_id', 'tour_id', 'round_id', 'result', 'date', 'date_source', 'status'])
        w.writerows(nonplayed)


class MarginFree(unittest.TestCase):
    def test_power_method_sums_to_one_and_keeps_the_order(self):
        q = sc.margin_free(1.50, 2.70)
        self.assertAlmostEqual(q + sc.margin_free(2.70, 1.50), 1.0, places=9)
        self.assertGreater(q, 0.5)
        k = math.log(q) / math.log(1 / 1.50)
        self.assertAlmostEqual((1 / 1.50) ** k + (1 / 2.70) ** k, 1.0, places=7)

    def test_even_prices_give_a_half(self):
        self.assertAlmostEqual(sc.margin_free(1.90, 1.90), 0.5, places=9)

    def test_blend_is_the_weighted_sum_of_logits(self):
        logit = lambda p: math.log(p / (1 - p))
        got = sc.blend(0.60, 0.70, {'book': 0.4, 'model': 0.6})
        self.assertAlmostEqual(logit(got), 0.4 * logit(0.60) + 0.6 * logit(0.70), places=9)


class Listings(unittest.TestCase):
    def test_a_listing_needs_both_sides_ids_no_suspension_and_a_price_time_before_the_start(self):
        rows = (pair(event='ok') + pair(event='susp', suspended='True') + pair(event='noid', ids=('1', ''))
                + pair(event='late', price_time='2026-12-16T12:00:00Z') + pair(event='one')[:1]
                + pair(event='notime', price_time='') + pair(event='spread', market='spread'))
        got = {l['event_id']: l['status'] for l in sc.listings(rows)}
        self.assertEqual(got, {'ok': 'ok', 'susp': 'suspended', 'noid': 'no_oncourt_id', 'late': 'price_time_not_before_start',
                               'one': 'one_side_only', 'notime': 'no_price_time'})

    def test_prices_are_turned_to_lower_id_first_by_name_not_by_position(self):
        rows = [price('Bet365', 'e', 'Ben Two', 'Ada One', 'Ada One', 2.10, ids=('2', '1')),
                price('Bet365', 'e', 'Ben Two', 'Ada One', 'Ben Two', 1.70, ids=('2', '1'))]
        (one,) = sc.listings(rows)
        self.assertEqual((one['lo'], one['hi'], one['o_lo'], one['o_hi']), (1, 2, 2.10, 1.70))

    def test_first_listing_is_the_first_run_that_shows_the_match_for_that_book(self):
        early = pair(odds=(2.10, 1.70), run='2026-12-15T20:15:00+00:00', price_time='2026-12-15T19:00:00Z')
        later = pair(odds=(1.90, 1.90), run='2026-12-16T08:15:00+00:00')
        other = pair(book='Ladbrokes', event='z', odds=(2.00, 1.80), run='2026-12-16T08:15:00+00:00')
        first = sc.pick_listings(sc.listings(early + later + other), 'first')
        self.assertEqual({(l['bookmaker'], l['o_lo']) for l in first}, {('Bet365', 2.10), ('Ladbrokes', 2.00)})
        last = sc.pick_listings(sc.listings(early + later + other), 'last')
        self.assertEqual({(l['bookmaker'], l['o_lo']) for l in last}, {('Bet365', 1.90), ('Ladbrokes', 2.00)})

    def test_an_unusable_first_listing_is_left_out_not_swapped_for_a_later_one(self):
        early = pair(run='2026-12-15T20:15:00+00:00', price_time='2026-12-15T19:00:00Z', suspended='True')
        later = pair(run='2026-12-16T08:15:00+00:00')
        (one,) = sc.pick_listings(sc.listings(early + later), 'first')
        self.assertEqual(one['status'], 'suspended')

    def test_a_new_event_id_never_swaps_in_after_an_unusable_first_listing(self):
        early = pair(event='old', run='2026-12-15T20:15:00+00:00', price_time='2026-12-15T19:00:00Z', suspended='True')
        later = pair(event='new', run='2026-12-16T08:15:00+00:00')
        (one,) = sc.pick_listings(sc.listings(early + later), 'first')
        self.assertEqual((one['status'], one['relisted']), ('suspended', 1))
        (last,) = sc.pick_listings(sc.listings(early + later), 'last')
        self.assertEqual((last['status'], last['event_id']), ('ok', 'new'))

    def test_the_same_event_moved_to_the_next_day_is_still_one_match(self):
        early = pair(run='2026-12-15T20:15:00+00:00', price_time='2026-12-15T19:00:00Z', odds=(2.10, 1.70))
        moved = pair(run='2026-12-16T14:15:00+00:00', kickoff='2026-12-17T10:00:00Z', odds=(1.80, 2.00))
        (one,) = sc.pick_listings(sc.listings(early + moved), 'first')
        self.assertEqual((one['o_lo'], one['relisted']), (2.10, 0))

    def test_a_relist_without_ids_is_keyed_by_the_names(self):
        early = pair(event='old', ids=('', ''), run='2026-12-15T20:15:00+00:00', price_time='2026-12-15T19:00:00Z')
        later = pair(event='new', ids=('', ''), run='2026-12-16T08:15:00+00:00')
        other_day = pair(event='next', ids=('', ''), run='2026-12-16T08:15:00+00:00', kickoff='2026-12-19T12:00:00Z')
        self.assertEqual(len(sc.pick_listings(sc.listings(early + later + other_day), 'first')), 2)

    def test_blank_ids_are_filled_only_by_the_exact_name_rule(self):
        rows = pair(ids=('', '')) + [price('Bet365', 'e2', 'Same Name', 'Ben Two', 'Same Name', 2.0, ids=('', ''))]
        players = [{'id': '1', 'name': 'Ada One'}, {'id': '2', 'name': 'Ben Two'}, {'id': '7', 'name': 'Same Name'}, {'id': '8', 'name': 'Same Name'}]
        sc.fill_ids(rows, players)
        self.assertEqual((rows[0]['home_oncourt_id'], rows[0]['away_oncourt_id']), ('1', '2'))
        self.assertEqual(rows[2]['home_oncourt_id'], '')


class IdFills(unittest.TestCase):
    PLAYERS = [{'id': '1', 'name': 'Ada One'}, {'id': '2', 'name': 'Ben Two'}]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prices, self.side = Path(self.tmp.name) / 'prices', Path(self.tmp.name) / 'score' / 'id-fills.json'
        write_prices(self.prices, pair(ids=('', '')) + [price('Bet365', 'e2', 'Cal Three', 'Ben Two', 'Cal Three', 2.0, ids=('', ''))])

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self, players):
        rows = sc.fill_ids(sc.read_prices(self.prices), players, self.side)
        return {(r['home'], r['home_oncourt_id']) for r in rows} | {(r['away'], r['away_oncourt_id']) for r in rows}

    def test_fills_are_saved_once_and_a_later_player_file_cannot_move_them(self):
        self.assertEqual(self.ids(self.PLAYERS), {('Ada One', '1'), ('Ben Two', '2'), ('Cal Three', '')})
        saved = self.side.read_bytes()
        later = [{'id': '9', 'name': 'Ada One'}, {'id': '2', 'name': 'Ben Two'}, {'id': '3', 'name': 'Cal Three'}]
        self.assertEqual(self.ids(later), {('Ada One', '1'), ('Ben Two', '2'), ('Cal Three', '')})
        self.assertEqual(self.side.read_bytes(), saved)
        self.assertEqual(self.ids(None), {('Ada One', '1'), ('Ben Two', '2'), ('Cal Three', '')})      # no player file: saved fills still apply

    def test_a_new_price_file_is_filled_with_the_player_file_of_its_own_day(self):
        self.ids(self.PLAYERS)
        write_prices(self.prices, [price('Bet365', 'e3', 'Cal Three', 'Ben Two', 'Cal Three', 2.0, ids=('', ''), run='2026-12-16T14:15:00+00:00')])
        later = self.PLAYERS + [{'id': '3', 'name': 'Cal Three'}]
        rows = sc.fill_ids(sc.read_prices(self.prices), later, self.side)
        self.assertEqual({(r['_file'][-18:], r['home_oncourt_id']) for r in rows if r['home'] == 'Cal Three'},
                         {('0815-prices.csv.gz', ''), ('1415-prices.csv.gz', '3')})

    def test_an_id_already_in_the_price_file_is_kept(self):
        write_prices(self.prices, pair(event='x', ids=('5', ''), run='2026-12-16T20:15:00+00:00'))
        rows = [r for r in sc.fill_ids(sc.read_prices(self.prices), self.PLAYERS, self.side) if r['event_id'] == 'x']
        self.assertEqual({(r['home_oncourt_id'], r['away_oncourt_id']) for r in rows}, {('5', '2')})


class Forecasts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        forecast_file(self.out, '2026-12-15T22:53:00', [(100, 'Challenger', 3, 1, 2, 0.60, 4)], '2026-12-15T07:59:59+00:00')
        forecast_file(self.out, '2026-12-16T10:08:00', [(100, 'Challenger', 3, 1, 2, 0.70, 4)], '2026-12-16T07:59:59+00:00')
        self.book = sc.load_forecasts(self.out)

    def tearDown(self):
        self.tmp.cleanup()

    def listing(self, price_time, kickoff, lo=1, hi=2):
        return {'lo': lo, 'hi': hi, 'price_time': T(price_time), 'kickoff': T(kickoff)}

    def test_newest_forecast_written_before_the_price_time(self):
        got = sc.pick_forecast(self.book, self.listing('2026-12-16T11:00:00', '2026-12-16T12:00:00'))
        self.assertEqual((got['status'], got['p_model'], got['tour_id']), ('matched', 0.70, 100))

    def test_a_forecast_written_after_the_price_time_does_not_count(self):
        # the 10:08 forecast did not exist when the 08:15 price was taken, so the evening one is used
        got = sc.pick_forecast(self.book, self.listing('2026-12-16T08:00:00', '2026-12-16T12:00:00'))
        self.assertEqual((got['status'], got['p_model']), ('matched', 0.60))
        none = sc.pick_forecast(self.book, self.listing('2026-12-15T19:00:00', '2026-12-16T12:00:00'))
        self.assertEqual(none['status'], 'no_forecast')

    def test_a_forecast_trained_on_results_after_the_price_time_does_not_count(self):
        forecast_file(self.out, '2026-12-16T12:30:00', [(100, 'Challenger', 3, 1, 2, 0.90, 4)], '2026-12-16T12:45:00+00:00')
        got = sc.pick_forecast(sc.load_forecasts(self.out), self.listing('2026-12-16T12:40:00', '2026-12-16T15:00:00'))
        self.assertEqual((got['status'], got['p_model']), ('matched', 0.70))

    def test_a_forecast_written_after_the_start_does_not_count(self):
        got = sc.pick_forecast(self.book, self.listing('2026-12-16T09:00:00', '2026-12-16T09:30:00'))
        self.assertEqual(got['p_model'], 0.60)
        none = sc.pick_forecast(self.book, self.listing('2026-12-15T09:00:00', '2026-12-15T22:00:00'))
        self.assertEqual(none['status'], 'no_forecast')

    def test_unknown_pair_has_no_forecast(self):
        self.assertEqual(sc.pick_forecast(self.book, self.listing('2026-12-16T09:00:00', '2026-12-16T12:00:00', 1, 9))['status'], 'no_forecast')

    def test_a_pair_in_two_draws_is_left_out_not_guessed(self):
        forecast_file(self.out, '2026-12-16T22:45:00', [(100, 'Challenger', 3, 1, 2, 0.7, ''), (101, 'Challenger', 3, 1, 2, 0.7, '')],
                      '2026-12-16T07:59:59+00:00')
        got = sc.pick_forecast(sc.load_forecasts(self.out), self.listing('2026-12-16T23:00:00', '2026-12-17T12:00:00'))
        self.assertEqual(got['status'], 'ambiguous_two_draws')

    def two_draws(self, games):
        """The pair sits in last week's draw (100) and in this week's (101), with a different chance in each."""
        forecast_file(self.out, '2026-12-16T22:45:00', [(100, 'Challenger', 3, 1, 2, 0.70, ''), (101, 'ATP', 3, 1, 2, 0.64, 4)],
                      '2026-12-16T07:59:59+00:00')
        write_results(self.out / 'oncourt', games)
        results = sc.load_results(self.out / 'oncourt')
        listing = self.listing('2026-12-16T23:00:00', '2026-12-17T12:00:00')
        home = sc.played_in(sc.draws_by_pair(results), results, 1, 2, listing['kickoff'])
        return home, sc.pick_forecast(sc.load_forecasts(self.out), listing, home)

    def test_a_pair_in_two_draws_takes_the_draw_that_holds_its_result(self):
        home, got = self.two_draws([(1, 2, 101, 4, '6-4 6-4', '2026-12-17')])
        self.assertEqual((home, got['status'], got['tour_id'], got['level'], got['p_model'], got['listed_round']), (101, 'matched', 101, 'ATP', 0.64, 4))

    def test_the_draw_is_the_same_whoever_won_and_also_after_a_retirement(self):
        for games in ([(2, 1, 101, 4, '6-4 6-4', '2026-12-17')], [(2, 1, 101, 4, '6-4 1-0 ret.', '2026-12-17')]):
            home, got = self.two_draws(games)
            self.assertEqual((home, got['tour_id'], got['p_model']), (101, 101, 0.64))

    def test_a_pair_in_two_draws_with_no_result_yet_is_left_out(self):
        home, got = self.two_draws([])
        self.assertEqual((home, got['status']), (None, 'ambiguous_two_draws'))

    def test_a_result_in_both_draws_inside_the_window_is_never_guessed(self):
        home, got = self.two_draws([(1, 2, 100, 12, '6-4 6-4', '2026-12-16'), (1, 2, 101, 4, '6-4 6-4', '2026-12-18')])
        self.assertEqual((home, got['status']), (None, 'ambiguous_two_draws'))

    def test_an_old_result_of_the_same_pair_outside_the_window_does_not_count(self):
        home, got = self.two_draws([(1, 2, 100, 4, '6-4 6-4', '2026-12-09'), (1, 2, 101, 4, '6-4 6-4', '2026-12-17')])
        self.assertEqual((home, got['tour_id']), (101, 101))

    def test_a_result_in_a_tournament_with_no_forecast_leaves_the_match_out(self):
        # the pair is only left over in a finished draw; the match was played somewhere the forecasts never listed
        write_results(self.out / 'oncourt', [(1, 2, 555, 4, '6-4 6-4', '2026-12-16')])
        results = sc.load_results(self.out / 'oncourt')
        listing = self.listing('2026-12-16T11:00:00', '2026-12-16T12:00:00')
        home = sc.played_in(sc.draws_by_pair(results), results, 1, 2, listing['kickoff'])
        self.assertEqual((home, sc.pick_forecast(self.book, listing, home)['status']), (555, 'no_forecast'))
        self.assertEqual(sc.pick_forecast(self.book, listing)['status'], 'matched')      # with no result yet it is joined and pending, as before

    def test_the_older_forecast_of_the_right_draw_is_used_when_the_newest_file_lists_only_the_other(self):
        forecast_file(self.out, '2026-12-16T22:45:00', [(101, 'ATP', 3, 1, 2, 0.64, 4)], '2026-12-16T07:59:59+00:00')
        write_results(self.out / 'oncourt', [(1, 2, 100, 5, '6-4 6-4', '2026-12-17')])
        results = sc.load_results(self.out / 'oncourt')
        listing = self.listing('2026-12-16T23:00:00', '2026-12-17T12:00:00')
        got = sc.pick_forecast(sc.load_forecasts(self.out), listing, sc.played_in(sc.draws_by_pair(results), results, 1, 2, listing['kickoff']))
        self.assertEqual((got['tour_id'], got['p_model'], got['file']), (100, 0.70, '2026/12/16/1008-forecasts.csv.gz'))

    def test_a_draw_with_two_formats_waits_for_the_round(self):
        forecast_file(self.out, '2026-12-16T22:45:00', [(300, 'ATP', 3, 5, 6, 0.61, ''), (300, 'ATP', 5, 5, 6, 0.66, '')],
                      '2026-12-16T07:59:59+00:00')
        got = sc.pick_forecast(sc.load_forecasts(self.out), self.listing('2026-12-16T23:00:00', '2026-12-17T12:00:00', 5, 6))
        self.assertEqual((got['status'], got['p_model'], got['formats']), ('matched', None, {3: 0.61, 5: 0.66}))

    def test_the_listed_round_picks_the_format_even_from_a_later_file_written_before_the_start(self):
        forecast_file(self.out, '2026-12-16T22:45:00', [(300, 'ATP', 3, 5, 6, 0.61, ''), (300, 'ATP', 5, 5, 6, 0.66, '')],
                      '2026-12-16T07:59:59+00:00')
        forecast_file(self.out, '2026-12-17T10:05:00', [(300, 'ATP', 3, 5, 6, 0.50, ''), (300, 'ATP', 5, 5, 6, 0.55, 4)],
                      '2026-12-17T07:59:59+00:00')
        book = sc.load_forecasts(self.out)
        got = sc.pick_forecast(book, self.listing('2026-12-16T23:00:00', '2026-12-17T12:00:00', 5, 6))
        self.assertEqual((got['p_model'], got['listed_round']), (0.66, 4))      # chance from the file that existed, format from the listing
        early = sc.pick_forecast(book, self.listing('2026-12-16T23:00:00', '2026-12-17T09:00:00', 5, 6))
        self.assertIsNone(early['p_model'])                                        # that listing came after this start: not used

    def test_a_changed_forecast_file_stops_the_run(self):
        path = next(self.out.rglob('1008-forecasts.csv.gz'))
        path.write_bytes(path.read_bytes() + b'x')
        with self.assertRaises(ValueError):
            sc.load_forecasts(self.out)


class Results(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def settle(self, games=(), nonplayed=(), kickoff='2026-12-16T12:00:00', tour=100):
        write_results(self.dir, games, nonplayed)
        return sc.settle(sc.load_results(self.dir), tour, 1, 2, T(kickoff))

    def test_completed_match_gives_the_winner_and_round(self):
        self.assertEqual(self.settle([(2, 1, 100, 5, '6-4 6-4', '2026-12-16')]), {'status': 'completed', 'lo_won': 0, 'round_id': 5})
        self.assertEqual(self.settle([(1, 2, 100, 5, '6-4 6-4', '2026-12-16')])['lo_won'], 1)

    def test_retirement_and_walkover_are_void(self):
        self.assertEqual(self.settle([(1, 2, 100, 5, '6-4 2-1 ret.', '2026-12-16')])['status'], 'retired')
        self.assertEqual(self.settle([(1, 2, 100, 5, '6-4 6-5 def.', '2026-12-16')])['status'], 'retired')
        self.assertEqual(self.settle(nonplayed=[(1, 2, 100, 5, 'w/o', '2026-12-16', 'match', 'walkover')])['status'], 'walkover')

    def test_no_result_yet_is_pending_never_a_loss(self):
        self.assertEqual(self.settle([(1, 2, 999, 5, '6-4 6-4', '2026-12-16')])['status'], 'pending')

    def test_two_results_for_the_pair_in_one_tournament_are_ambiguous(self):
        rows = [(1, 2, 100, 3, '6-4 6-4', '2026-12-14'), (2, 1, 100, 5, '6-4 6-4', '2026-12-16')]
        self.assertEqual(self.settle(rows)['status'], 'ambiguous_result')

    def test_a_result_dated_far_from_the_start_is_not_joined(self):
        self.assertEqual(self.settle([(1, 2, 100, 5, '6-4 6-4', '2026-12-10')])['status'], 'ambiguous_result')
        self.assertEqual(self.settle([(1, 2, 100, 5, '6-4 6-4', '2026-12-17')])['status'], 'completed')


class Money(unittest.TestCase):
    def test_bet_needs_expected_value_inside_the_band_and_odds_under_the_cap(self):
        self.assertEqual(sc.choose_bet(0.55, 2.10, 1.70, RULES), 'lo')          # 0.55 x 2.10 - 1 = +15.5%
        self.assertEqual(sc.choose_bet(0.40, 2.10, 1.90, RULES), 'hi')          # 0.60 x 1.90 - 1 = +14%
        self.assertIsNone(sc.choose_bet(0.49, 2.10, 1.70, RULES))               # +2.9%: under the band
        self.assertIsNone(sc.choose_bet(0.90, 2.10, 1.70, RULES))               # +89%: over the band
        self.assertIsNone(sc.choose_bet(0.25, 5.50, 1.12, RULES))               # odds over the cap
        self.assertEqual(sc.choose_bet(0.50, 2.10, 1.70, RULES), 'lo')          # exactly +5% counts

    def test_profit_is_flat_one_unit_and_void_returns_the_stake(self):
        self.assertAlmostEqual(sc.profit('lo', 2.10, 1.70, {'status': 'completed', 'lo_won': 1}), 1.10)
        self.assertEqual(sc.profit('lo', 2.10, 1.70, {'status': 'completed', 'lo_won': 0}), -1.0)
        self.assertAlmostEqual(sc.profit('hi', 2.10, 1.70, {'status': 'completed', 'lo_won': 0}), 0.70)
        self.assertEqual(sc.profit('hi', 2.10, 1.70, {'status': 'retired'}), 0.0)

    def test_interval_resamples_whole_tournaments_and_repeats_exactly(self):
        rows = [{'tour_id': t, 'v': v} for t, v in ((1, 1.0), (1, 1.0), (2, -1.0), (3, 0.5), (3, 0.5))]
        mean = lambda part: sum(r['v'] for r in part) / len(part)
        a, b = sc.interval(rows, mean, draws=200, seed=7), sc.interval(rows, mean, draws=200, seed=7)
        self.assertEqual(a, b)
        self.assertLessEqual(a[0], a[1])
        self.assertEqual(sc.interval([{'tour_id': 1, 'v': 1.0}], mean, draws=50, seed=7), (None, None))   # one tournament: no interval


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.prices, self.forecasts, self.results, self.out = root / 'prices', root / 'fc', root / 'oncourt', root / 'score'
        rows = []
        for n in range(1, 6):                       # five Challenger matches, players (n, n+10), all priced by Bet365
            for name, odds in ((f'P{n}', 2.10), (f'P{n + 10}', 1.70)):
                rows.append(price('Bet365', f'e{n}', f'P{n}', f'P{n + 10}', name, odds, ids=(str(n), str(n + 10))))
        rows += pair(book='Ladbrokes', event='L1', ids=('1', '11'))
        rows += pair(event='blank', ids=('', '2'))
        write_prices(self.prices, rows)
        forecast_file(self.forecasts, '2026-12-16T07:00:00', [(100, 'Challenger', 3, n, n + 10, 0.60, 4) for n in range(1, 6)],
                      '2026-12-15T07:59:59+00:00')
        self.games = [(1, 11, 100, 4, '6-4 6-4', '2026-12-16'), (12, 2, 100, 4, '6-4 6-4', '2026-12-16'),
                      (3, 13, 100, 4, '6-4 1-0 ret.', '2026-12-16'), (4, 14, 100, 4, '7-6(3) 6-4', '2026-12-16')]
        write_results(self.results, self.games)
        (root / 'rules.json').write_text(json.dumps(RULES))
        self.rules = root / 'rules.json'

    def tearDown(self):
        self.tmp.cleanup()

    def run_score(self, *extra, today='2026-12-17'):
        return sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=json.loads(self.rules.read_text()),
                      out=self.out, today=today, **dict(extra))

    def test_coverage_counts_and_no_money_numbers_without_a_look(self):
        report = self.run_score()
        cell = report['coverage']['first']['Bet365']
        self.assertEqual(cell['listings'], 6)
        self.assertEqual(cell['left_out'], {'no_oncourt_id': 1})
        self.assertEqual(cell['matched'], {'Challenger': 5})
        self.assertEqual(cell['outcomes'], {'Challenger': {'completed': 3, 'retired': 1, 'pending': 1}})
        self.assertEqual(cell['bets']['Challenger'], {'blend': {'placed': 5, 'settled': 3, 'void': 1, 'pending': 1},
                                                      'model': {'placed': 5, 'settled': 3, 'void': 1, 'pending': 1}})
        self.assertEqual(report['coverage']['first']['Ladbrokes']['matched'], {'Challenger': 1})
        text = json.dumps(report)
        for word in ('roi', 'profit', 'log_loss', 'won'):
            self.assertNotIn(word, text)
        self.assertTrue((self.out / 'coverage.json').is_file())
        self.assertFalse(list(self.out.glob('look-*')))
        self.assertEqual(report['looks_due'], {'Challenger': 2})

    def test_a_look_is_refused_before_a_registered_point(self):
        rules = json.loads(self.rules.read_text())
        rules['looks'] = [200, 400, 800]
        self.rules.write_text(json.dumps(rules))
        with self.assertRaises(sc.LookNotDue):
            self.run_score(('reveal', True))

    def test_a_due_look_scores_once_and_is_logged(self):
        report = self.run_score(('reveal', True))
        look = report['look']['Challenger']
        self.assertEqual(look['look'], 2)
        line = next(r for r in look['rows'] if (r['bookmaker'], r['price'], r['reading']) == ('Bet365', 'first', 'blend'))
        self.assertEqual((line['bets'], line['won'], line['lost'], line['void']), (3, 2, 1, 1))
        self.assertAlmostEqual(line['profit'], 1.10 - 1.0 + 1.10, places=6)
        self.assertAlmostEqual(line['roi_pct'], 100 * 1.20 / 3, places=4)
        self.assertEqual(line['matches'], 3)
        logged = [json.loads(x) for x in (self.out / 'looks.jsonl').read_text().splitlines()]
        self.assertEqual([(x['segment'], x['look'], x['settled_primary_bets']) for x in logged], [('Challenger', 2, 3)])
        self.assertTrue((self.out / 'look-2-challenger.json').is_file())
        self.assertTrue((self.out / 'look-2-challenger-ledger.csv').is_file())
        with self.assertRaises(sc.LookNotDue):                      # the same point cannot be looked at twice
            self.run_score(('reveal', True))

    def test_the_final_date_opens_the_decision_look(self):
        rules = json.loads(self.rules.read_text())
        rules['looks'] = [200, 400, 800]
        self.rules.write_text(json.dumps(rules))
        report = self.run_score(('reveal', True), today='2027-06-30')
        self.assertEqual(report['look']['Challenger']['look'], 'final')

    def test_main_draw_and_qualifying_are_apart_and_a_segment_without_weights_has_no_blend(self):
        rows = []
        for a, b in ((21, 22), (23, 24)):
            rows += [price('Bet365', f'a{a}', f'P{a}', f'P{b}', n, o, ids=(str(a), str(b)), run='2026-12-16T09:15:00+00:00')
                     for n, o in ((f'P{a}', 2.10), (f'P{b}', 1.70))]
        write_prices(self.prices, rows)
        forecast_file(self.forecasts, '2026-12-16T07:30:00', [(300, 'ATP', bo, a, b, p, '') for a, b in ((21, 22), (23, 24))
                                                               for bo, p in ((3, 0.60), (5, 0.64))], '2026-12-15T07:59:59+00:00')
        write_results(self.results, self.games + [(21, 22, 300, 5, '6-4 6-4 6-4', '2026-12-16'), (23, 24, 300, 2, '6-4 6-4', '2026-12-16')])
        cell = self.run_score()['coverage']['first']['Bet365']
        self.assertEqual(cell['matched'], {'Challenger': 5, 'ATP main': 1, 'ATP qualifying': 1})
        self.assertEqual(cell['bets']['ATP qualifying']['blend']['placed'], 0)
        self.assertEqual(cell['bets']['ATP qualifying']['model']['placed'], 1)
        ledger = {(r['lo'], r['segment']): r for r in sc.join(sc.listings(sc.read_prices(self.prices)), sc.load_forecasts(self.forecasts),
                                                              sc.load_results(self.results), RULES, 'first')[0]}
        self.assertEqual(ledger[(21, 'ATP main')]['p_model'], 0.64)          # best of five from the first round on
        self.assertEqual(ledger[(23, 'ATP qualifying')]['p_model'], 0.60)

    def test_a_pair_in_two_draws_is_joined_to_the_tournament_it_was_played_in(self):
        rows = [price('Bet365', 'a41', 'P41', 'P42', n, o, ids=('41', '42'), run='2026-12-16T09:15:00+00:00') for n, o in (('P41', 2.10), ('P42', 1.70))]
        rows += [price('Bet365', 'a43', 'P43', 'P44', n, o, ids=('43', '44'), run='2026-12-16T09:15:00+00:00') for n, o in (('P43', 2.10), ('P44', 1.70))]
        write_prices(self.prices, rows)
        forecast_file(self.forecasts, '2026-12-16T07:30:00', [(100, 'Challenger', 3, 41, 42, 0.60, ''), (300, 'ATP', 3, 41, 42, 0.66, 2),
                                                               (100, 'Challenger', 3, 43, 44, 0.60, ''), (300, 'ATP', 3, 43, 44, 0.66, 2)],
                      '2026-12-15T07:59:59+00:00')
        write_results(self.results, self.games + [(42, 41, 300, 2, '6-4 6-4', '2026-12-16')])
        report = self.run_score()
        cell = report['coverage']['first']['Bet365']
        self.assertEqual(cell['matched'], {'Challenger': 5, 'ATP qualifying': 1})
        self.assertEqual(cell['left_out'], {'ambiguous_two_draws': 1, 'no_oncourt_id': 1})       # P43 v P44 has no result yet
        ledger = {r['lo']: r for r in sc.join(sc.listings(sc.read_prices(self.prices)), sc.load_forecasts(self.forecasts),
                                              sc.load_results(self.results), RULES, 'first')[0]}
        self.assertEqual((ledger[41]['tour_id'], ledger[41]['p_model'], ledger[41]['outcome'], ledger[41]['lo_won']), (300, 0.66, 'completed', 0))

    def test_the_listed_round_picks_the_format_before_the_played_round(self):
        rows = [price('Bet365', 'a31', 'P31', 'P32', n, o, ids=('31', '32'), run='2026-12-16T09:15:00+00:00') for n, o in (('P31', 2.10), ('P32', 1.70))]
        write_prices(self.prices, rows)
        forecast_file(self.forecasts, '2026-12-16T07:30:00', [(300, 'ATP', 3, 31, 32, 0.60, ''), (300, 'ATP', 5, 31, 32, 0.64, 4)],
                      '2026-12-15T07:59:59+00:00')
        write_results(self.results, self.games + [(31, 32, 300, 2, '6-4 6-4', '2026-12-16')])     # a result row with an odd round
        ledger = sc.join(sc.listings(sc.read_prices(self.prices)), sc.load_forecasts(self.forecasts), sc.load_results(self.results), RULES, 'first')[0]
        self.assertEqual(next(r for r in ledger if r['lo'] == 31)['p_model'], 0.64)

    def test_ids_filled_by_the_run_are_saved_beside_the_counts(self):
        self.run_score(('players', [{'id': '2', 'name': 'Ben Two'}, {'id': '77', 'name': 'Ada One'}]))
        saved = json.loads((self.out / 'id-fills.json').read_text())
        self.assertEqual(saved['files']['2026/12/16/0815-prices.csv.gz']['names'], {'Ada One': '77'})

    def test_relisted_match_is_counted_once_per_book(self):
        again = [price('Bet365', 'e1-new', 'P1', 'P11', n, o, ids=('1', '11'), run='2026-12-16T14:15:00+00:00', kickoff='2026-12-16T20:00:00Z',
                       price_time='2026-12-16T14:00:00Z') for n, o in (('P1', 1.95), ('P11', 1.85))]
        write_prices(self.prices, again)
        cell = self.run_score()['coverage']['first']['Bet365']
        self.assertEqual(cell['matched'], {'Challenger': 5})
        self.assertEqual(cell['left_out'], {'no_oncourt_id': 1, 'relisted': 1})


class MainReadsOnly(unittest.TestCase):
    """The test was registered on three reads a day with all three books. The hourly Bet365-only reads are never read here."""
    EARLY, MAIN, LATE = '2026-12-16T09:15:00+00:00', '2026-12-16T14:15:00+00:00', '2026-12-16T16:15:00+00:00'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.prices, self.forecasts, self.results, self.out = root / 'prices', root / 'fc', root / 'oncourt', root / 'score'
        kw = dict(kickoff='2026-12-16T19:00:00Z')
        self.rows = (pair(odds=(2.60, 1.45), run=self.EARLY, price_time='2026-12-16T09:00:00Z', **kw)
                     + pair(odds=(2.10, 1.70), run=self.MAIN, price_time='2026-12-16T13:00:00Z', **kw)
                     + pair(odds=(1.80, 1.95), run=self.LATE, price_time='2026-12-16T16:00:00Z', **kw))
        write_prices(self.prices, self.rows, hourly=(self.EARLY, self.LATE))

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_price_file_with_no_raw_file_beside_it_is_not_read(self):
        rows = sc.read_prices(self.prices)
        self.assertEqual({r['_file'] for r in rows}, {'2026/12/16/1415-prices.csv.gz'})
        self.assertEqual(len(rows), 2)

    def test_the_first_and_the_last_price_both_come_from_main_reads(self):
        entries = sc.listings(sc.read_prices(self.prices))
        for which in sc.PRICES:
            (one,) = sc.pick_listings(entries, which)
            self.assertEqual((which, one['run'], one['o_lo']), (which, T('2026-12-16T14:15:00'), 2.10))

    def test_a_match_an_hourly_read_showed_before_any_forecast_is_still_joined_at_the_main_read(self):
        forecast_file(self.forecasts, '2026-12-16T10:10:00', [(100, 'Challenger', 3, 1, 2, 0.60, 4)], '2026-12-16T07:59:59+00:00')
        write_results(self.results, [(1, 2, 100, 4, '6-4 6-4', '2026-12-16')])
        report = sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=RULES, out=self.out, today='2026-12-17')
        cell = report['coverage']['first']['Bet365']
        self.assertEqual((cell['listings'], cell['left_out'], cell['matched']), (1, {}, {'Challenger': 1}))

    def test_the_counts_file_says_how_many_price_files_were_read_and_how_many_hourly_ones_were_passed_over(self):
        forecast_file(self.forecasts, '2026-12-16T10:10:00', [(100, 'Challenger', 3, 1, 2, 0.60, 4)], '2026-12-16T07:59:59+00:00')
        write_results(self.results, [])
        report = sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=RULES, out=self.out, today='2026-12-17')
        self.assertEqual(report['price_files'], {'read': 1, 'hourly_not_read': 2})
        self.assertEqual((report['price_runs'], report['price_rows'], report['version']), (1, 2, 'tennis-softbook-score-v4'))
        self.assertEqual(json.loads((self.out / 'coverage.json').read_text())['price_files'], {'read': 1, 'hourly_not_read': 2})

    def test_the_raw_file_must_be_of_the_same_run(self):
        stamp = Path(self.prices) / '2026/12/16'
        (stamp / '0915-board.json.gz').rename(stamp / '0815-raw.json.gz')      # another run's raw file does not make 09:15 a main read
        self.assertEqual({r['_file'] for r in sc.read_prices(self.prices)}, {'2026/12/16/1415-prices.csv.gz'})


class TwoParts(unittest.TestCase):
    """Reporting only: tables of the books other than the primary one are shown before and from the split time, never pooled."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.prices, self.forecasts, self.results, self.out = root / 'prices', root / 'fc', root / 'oncourt', root / 'score'
        rows, fc_old, fc_new, games = [], [], [], []
        for n in range(1, 5):                       # matches 1 and 2 are listed before the split, 3 and 4 from it; players (n, n+10)
            late = n >= 3
            when = dict(run='2027-01-05T08:15:00+00:00', kickoff='2027-01-05T19:00:00Z', price_time='2027-01-05T08:00:00Z') if late else \
                dict(run='2027-01-04T20:15:00+00:00', kickoff='2027-01-05T03:00:00Z', price_time='2027-01-04T20:00:00Z')
            for book, odds in (('Bet365', (2.10, 1.70)), ('Ladbrokes', (2.20, 1.65)), ('Paddy Power', (2.00, 1.80))):
                if book == 'Paddy Power' and n in (2, 4):
                    continue                        # Paddy Power lists only matches 1 and 3
                for name, o in ((f'P{n}', odds[0]), (f'P{n + 10}', odds[1])):
                    rows.append(price(book, f'{book[0]}{n}', f'P{n}', f'P{n + 10}', name, o, ids=(str(n), str(n + 10)), **when))
            (fc_new if late else fc_old).append((100, 'Challenger', 3, n, n + 10, 0.60, 4))
            games.append((n, n + 10, 100, 4, '6-4 6-4', '2027-01-05') if n % 2 else (n + 10, n, 100, 4, '6-4 6-4', '2027-01-05'))
        write_prices(self.prices, rows)
        forecast_file(self.forecasts, '2027-01-04T10:00:00', fc_old + fc_new, '2027-01-04T07:59:59+00:00')
        write_results(self.results, games)

    def tearDown(self):
        self.tmp.cleanup()

    def look(self):
        return sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=RULES, out=self.out, today='2027-01-08',
                      reveal=True)['look']['Challenger']

    def test_a_run_is_before_or_from_the_split_time(self):
        self.assertEqual(sc.part_of({'run': '2027-01-04T23:59:59+00:00'}), 'before')
        self.assertEqual(sc.part_of({'run': '2027-01-05T00:00:00+00:00'}), 'from')
        self.assertEqual(sc.part_of({'run': '2027-01-05T01:00:00+01:00'}), 'from')

    def test_the_primary_book_stays_in_one_part_with_the_same_numbers_as_before(self):
        mine = [line for line in self.look()['rows'] if line['bookmaker'] == 'Bet365']
        self.assertEqual({line['part'] for line in mine}, {'all'})
        rows = [r for which in sc.PRICES for r in sc.join(sc.listings(sc.read_prices(self.prices)), sc.load_forecasts(self.forecasts),
                                                           sc.load_results(self.results), RULES, which)[0] if r['bookmaker'] == 'Bet365']
        old = sc.score_rows(rows)
        self.assertEqual([{k: v for k, v in line.items() if k != 'part'} for line in mine], old)
        self.assertEqual(next(line for line in mine if (line['price'], line['reading']) == ('first', 'model'))['matches'], 4)

    def test_every_other_book_is_shown_in_two_parts_and_never_pooled(self):
        lines = {(r['bookmaker'], r['part']): r for r in self.look()['rows'] if (r['price'], r['reading']) == ('first', 'model')}
        self.assertEqual(sorted(k for k in lines if k[0] != 'Bet365'),
                         [('Ladbrokes', 'before'), ('Ladbrokes', 'from'), ('Paddy Power', 'before'), ('Paddy Power', 'from')])
        self.assertEqual([lines[k]['matches'] for k in sorted(lines) if k[0] == 'Ladbrokes'], [2, 2])
        self.assertEqual([lines[k]['matches'] for k in sorted(lines) if k[0] == 'Paddy Power'], [1, 1])
        self.assertAlmostEqual(lines[('Ladbrokes', 'before')]['roi_pct'], 100 * (1.20 - 1) / 2, places=9)   # match 1 won at 2.20, match 2 lost
        self.assertNotIn(('Ladbrokes', 'all'), lines)

    def test_the_counts_file_gives_the_two_parts_for_the_other_books_only(self):
        cover = sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=RULES, out=self.out, today='2027-01-08')['coverage']['first']
        self.assertNotIn('parts', cover['Bet365'])
        self.assertEqual(cover['Ladbrokes']['parts'], {'before': {'listings': 2, 'matched': {'Challenger': 2}}, 'from': {'listings': 2, 'matched': {'Challenger': 2}}})
        self.assertEqual(cover['Paddy Power']['parts'], {'before': {'listings': 1, 'matched': {'Challenger': 1}}, 'from': {'listings': 1, 'matched': {'Challenger': 1}}})
        self.assertEqual(cover['Ladbrokes']['listings'], 4)                              # the old counts are still there
        text = json.dumps(json.loads((self.out / 'coverage.json').read_text()))
        for word in ('profit', 'roi', 'log_loss', 'p_model', 'o_lo'):
            self.assertNotIn(word, text)

    def test_best_of_three_takes_the_highest_price_on_each_side_and_needs_two_books(self):
        best = {r['part']: r for r in self.look()['best_of_three']}
        self.assertEqual(sorted(best), ['before', 'from'])
        line = best['before']                        # matches 1 and 2, both with at least two books in the 4 Jan run
        self.assertEqual((line['matches'], line['bets'], line['won'], line['lost'], line['tournaments']), (2, 2, 1, 1, 1))
        self.assertAlmostEqual(line['profit'], (2.20 - 1) - 1, places=9)      # best price on the lower id is Ladbrokes' 2.20
        self.assertAlmostEqual(line['roi_pct'], 100 * 0.20 / 2, places=9)

    def test_best_of_three_groups_by_run_and_uses_the_newest_forecast_of_the_group(self):
        rows = [{'bookmaker': b, 'price': 'first', 'segment': 'Challenger', 'tour_id': 100, 'lo': 1, 'hi': 11, 'kickoff': k,
                 'run': run, 'o_lo': o, 'o_hi': 1.7, 'p_model': p, 'train_through': tt, 'outcome': 'completed', 'lo_won': 1}
                for b, run, k, o, p, tt in (('Bet365', '2027-01-04T08:15:00+00:00', '2027-01-05T03:00:00+00:00', 2.0, 0.40, '2027-01-03T07:59:59+00:00'),
                                             ('Ladbrokes', '2027-01-04T08:15:00+00:00', '2027-01-05T05:00:00+00:00', 2.2, 0.60, '2027-01-04T07:59:59+00:00'),
                                             ('Paddy Power', '2027-01-04T14:15:00+00:00', '2027-01-05T03:00:00+00:00', 9.0, 0.60, '2027-01-04T07:59:59+00:00'))]
        got = sc.best_of_three(rows, RULES)
        self.assertEqual(len(got), 1)                # the 14:15 listing is another run and stands alone: no line for it
        self.assertEqual((got[0]['part'], got[0]['matches'], got[0]['bets'], got[0]['won']), ('before', 1, 1, 1))
        self.assertAlmostEqual(got[0]['profit'], 2.2 - 1, places=9)           # chance 0.60 from the newer forecast, price 2.20
        alone = sc.best_of_three(rows[:1], RULES)
        self.assertEqual(alone, [])
        far = [dict(rows[0]), dict(rows[1], kickoff='2027-01-07T05:00:00+00:00')]         # starts two days apart: not the same match
        self.assertEqual(sc.best_of_three(far, RULES), [])

    def test_a_void_match_is_no_bet_in_best_of_three(self):
        rows = [{'bookmaker': b, 'price': 'first', 'segment': 'Challenger', 'tour_id': 100, 'lo': 1, 'hi': 11, 'kickoff': '2027-01-05T03:00:00+00:00',
                 'run': '2027-01-04T08:15:00+00:00', 'o_lo': o, 'o_hi': 1.7, 'p_model': 0.6, 'train_through': '2027-01-03T07:59:59+00:00',
                 'outcome': 'retired', 'lo_won': ''} for b, o in (('Bet365', 2.0), ('Ladbrokes', 2.2))]
        got = sc.best_of_three(rows, RULES)
        self.assertEqual((got[0]['matches'], got[0]['bets'], got[0]['void']), (0, 0, 1))


if __name__ == '__main__':
    unittest.main()
