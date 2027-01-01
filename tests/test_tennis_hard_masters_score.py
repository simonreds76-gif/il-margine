import csv, json, math, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_score as sc
import tennis_hard_masters_score as hm
import test_tennis_softbook_score as base

UTC = timezone.utc
T = lambda text: datetime.fromisoformat(text).replace(tzinfo=UTC)
# Made-up tournament names and weights. The real names, weights and look points live in a private file, never in the repo.
RULES = {'primary': {'bookmaker': 'Bet365', 'price': 'last', 'segment': 'main'}, 'sharp_bookmaker': 'Sharp',
         'events': {'rank': 3, 'court_id': 1, 'names': ['Alpha', 'Omega']}, 'apart': {'rank': 3, 'court_id': 3, 'names': ['Indoor']},
         'first_year': 2027, 'bet': {'ev_min': 0.03, 'min_odds': 1.40, 'max_odds': 3.50},
         'bet_descriptive': {'ev_min': 0.05, 'ev_max': 0.40, 'max_odds': 5.0}, 'weights': {'book': 0.5, 'model': 0.5},
         'start_days': 3, 'close_minutes': 60, 'same_time_minutes': 15, 'hours_split': 6,
         'looks': [{'name': 'descriptive', 'kind': 'descriptive', 'after': 'Alpha', 'year': 2027},
                   {'name': 'failure', 'kind': 'failure', 'after': 'Omega', 'year': 2027},
                   {'name': 'verdict', 'kind': 'verdict', 'after': 'Omega', 'year': 2028}],
         'failure': {'min_bets': 80, 'small_below': 120, 'roi_floor_small_pct': -15.0, 'roi_floor_pct': -10.0},
         'verdict': {'min_bets': 200, 'min_tournaments': 9}, 'min_close_share': 0.8, 'rough_below_tournaments': 10,
         'draws': 200, 'seed': 7}
TOURS = [(500, 'Alpha Open - Alpha', 1, '2027-03-01', 3), (501, 'Omega Masters - Omega', 1, '2027-10-04', 3),
         (502, 'Indoor Masters - Indoor', 3, '2027-11-01', 3), (503, 'Clay Masters - Rome', 2, '2027-05-03', 3),
         (504, 'Alpha Open - Alpha', 1, '2026-03-02', 3), (505, 'Alpha Challenger - Alpha', 1, '2027-03-08', 1),
         (506, 'Omega Masters - Omega', 1, '2028-10-02', 3)]
PLAYERS = [(1, 'Ada One'), (2, 'Ben Two'), (3, 'Cy Three'), (4, 'Dan Four'), (5, 'Ed One'), (6, 'Flo Six')]


def sharp(p1, p2, o1, o2, seen, kickoff):
    return {'captured_at': seen, 'player1_name': p1, 'player2_name': p2, 'odds1': o1, 'odds2': o2, 'kickoff_iso': kickoff}


def listing(home='Ada One', away='Ben Two', odds=(2.10, 1.80), run='2027-03-10T14:15:00+00:00', kickoff='2027-03-10T19:00:00Z',
            ids=('1', '2'), book='Bet365', event='e1', price_time='2027-03-09T09:00:00Z', **kw):
    args = dict(run=run, kickoff=kickoff, price_time=price_time, ids=ids, league='ATP Alpha', **kw)
    return [base.price(book, event, home, away, home, odds[0], **args), base.price(book, event, home, away, away, odds[1], **args)]


def write_folder(folder, tours=TOURS, players=PLAYERS, games=()):
    base.write_results(folder, games)
    for name, head, rows in (('tours_atp.csv', ['id', 'name', 'court_id', 'date', 'rank'], tours), ('players_atp.csv', ['id', 'name'], players)):
        with (Path(folder) / name).open('w', newline='') as handle:
            w = csv.writer(handle)
            w.writerow(head)
            w.writerows(rows)


class Names(unittest.TestCase):
    def test_surname_matches_across_accents_initials_and_comma_order(self):
        self.assertTrue(hm.same_player('Ada One', 'A. One'))
        self.assertTrue(hm.same_player('Félix Auger-Aliassime', 'Auger Aliassime, Felix'))
        self.assertTrue(hm.same_player('Carlos Alcaraz Garfia', 'Carlos Alcaraz'))
        self.assertFalse(hm.same_player('Ada One', 'Ben Two'))


class Tournaments(unittest.TestCase):
    def test_only_the_named_events_of_the_right_rank_court_and_year_count_and_the_indoor_one_is_apart(self):
        got = hm.target_tours([dict(zip(('id', 'name', 'court_id', 'date', 'rank'), t)) for t in TOURS], RULES)
        self.assertEqual({k: v['kind'] for k, v in got.items()}, {500: 'primary', 501: 'primary', 506: 'primary', 502: 'apart'})
        self.assertEqual((got[500]['year'], got[506]['year']), (2027, 2028))


class SharpFeed(unittest.TestCase):
    def test_a_start_that_moves_by_up_to_three_days_is_one_match_and_the_newest_start_is_used(self):
        rows = [sharp('Ada One', 'Ben Two', 2.0, 1.9, '2027-03-08T10:00:00Z', '2027-03-09T12:00:00Z'),
                sharp('Ben Two', 'Ada One', 1.9, 2.0, '2027-03-09T20:00:00Z', '2027-03-10T18:30:00Z'),
                sharp('Ada One', 'Ben Two', 2.2, 1.7, '2027-03-22T10:00:00Z', '2027-03-23T18:00:00Z'),
                sharp('Ada One / X', 'Ben Two / Y', 2.2, 1.7, '2027-03-09T10:00:00Z', '2027-03-10T18:00:00Z')]
        events = hm.sharp_events(rows, 3)
        self.assertEqual(sorted(e['start'] for e in events), [T('2027-03-10T18:30:00'), T('2027-03-23T18:00:00')])

    def test_the_start_is_found_by_both_names_near_the_listed_day_and_two_fits_are_never_guessed(self):
        events = hm.sharp_events([sharp('Ada One', 'Ben Two', 2.0, 1.9, '2027-03-09T20:00:00Z', '2027-03-10T18:30:00Z'),
                                  sharp('Ed One', 'Ben Two', 2.0, 1.9, '2027-03-09T20:00:00Z', '2027-03-11T18:30:00Z')], 3)
        index = hm.index_events(events)
        found, why = hm.find_event(index, 'Ada One', 'Ben Two', T('2027-03-10T19:00:00'), 3)
        self.assertEqual((found['start'], why), (T('2027-03-10T18:30:00'), 'ok'))       # the full names settle the shared surname
        self.assertEqual(hm.find_event(index, 'Flo One', 'Ben Two', T('2027-03-10T19:00:00'), 3), (None, 'two_sharp_events'))
        self.assertEqual(hm.find_event(index, 'Ada One', 'Ben Two', T('2027-03-20T19:00:00'), 3), (None, 'no_sharp_start'))
        self.assertEqual(hm.find_event(index, 'Cy Three', 'Dan Four', T('2027-03-10T19:00:00'), 3), (None, 'no_sharp_start'))

    def test_the_close_is_the_last_price_in_the_window_before_the_start_turned_to_the_lower_id(self):
        event = hm.sharp_events([sharp('Ben Two', 'Ada One', 1.50, 2.70, '2027-03-10T16:00:00Z', '2027-03-10T18:30:00Z'),
                                 sharp('Ben Two', 'Ada One', 1.60, 2.40, '2027-03-10T18:00:00Z', '2027-03-10T18:30:00Z'),
                                 sharp('Ben Two', 'Ada One', 1.10, 7.00, '2027-03-10T18:40:00Z', '2027-03-10T18:30:00Z')], 3)[0]
        self.assertEqual(hm.sharp_price(event, 'Ada One', 'Ben Two', event['start'], minutes=60), (2.40, 1.60))
        self.assertIsNone(hm.sharp_price(event, 'Ada One', 'Ben Two', event['start'], minutes=20))
        self.assertEqual(hm.sharp_price(event, 'Ada One', 'Ben Two', event['start'], near=T('2027-03-10T16:10:00'), minutes=15), (2.70, 1.50))

    def test_rows_are_read_page_by_page_and_the_key_is_never_part_of_the_address(self):
        pages = [[{'id': n} for n in range(1000)], [{'id': 1000}]]
        calls = []

        def opener(url, headers):
            calls.append((url, headers))
            return pages[len(calls) - 1]
        rows = hm.fetch_sharp('2027-02-25', 'Sharp', until='2027-03-19', base_url='https://x.example', key='SECRET', opener=opener)
        self.assertEqual((len(rows), len(calls)), (1001, 2))
        self.assertTrue(all('SECRET' not in url for url, _ in calls))
        self.assertIn('offset=1000', calls[1][0])
        self.assertIn('captured_at=gte.2027-02-25&captured_at=lt.2027-03-19', calls[0][0])

    def test_the_table_is_read_only_around_counted_tournaments_that_have_begun(self):
        tours = [dict(zip(('id', 'name', 'court_id', 'date', 'rank'), t)) for t in TOURS]
        self.assertEqual(hm.fetch_windows(tours, RULES, T('2027-03-05T00:00:00').date()), [('2027-02-25', '2027-03-19')])
        self.assertEqual(len(hm.fetch_windows(tours, RULES, T('2027-11-05T00:00:00').date())), 3)


class Bet(unittest.TestCase):
    def test_value_floor_price_band_and_the_higher_value_side(self):
        rule = RULES['bet']
        self.assertEqual(hm.choose_bet(0.50, 2.10, 1.80, rule), 'lo')                   # +5% on the lower id
        self.assertIsNone(hm.choose_bet(0.48, 2.10, 1.80, rule))                         # +0.8%: under the floor
        self.assertIsNone(hm.choose_bet(0.30, 3.60, 1.30, rule))                         # value, but the price is above the band
        self.assertEqual(hm.choose_bet(0.26, 3.60, 1.45, rule), 'hi')                    # the other side at 1.45 is inside the band
        self.assertIsNone(hm.choose_bet(0.20, 5.00, 1.30, rule))                         # 1.30 is under the band
        self.assertEqual(hm.choose_bet(0.50, 2.10, 2.20, rule), 'hi')                    # both qualify: the higher value
        self.assertIsNone(hm.choose_bet(0.50, 2.10, 1.80, {'ev_min': 0.01, 'ev_max': 0.04, 'max_odds': 5}))


class Gates(unittest.TestCase):
    """Points 1, 2 and 4 of amendment 1: bet counts, the blend gate and the share of bets with a close."""

    def stats(self, **kw):
        s = {'settled': 220, 'tournaments': 10, 'roi_pct': 6.0, 'clv_95': (0.2, 1.4), 'close_share': 0.95,
             'blend_minus_book': -0.001, 'model_minus_book': 0.002}
        s.update(kw)
        return s

    def test_ready_needs_200_bets_from_9_tournaments(self):
        self.assertEqual(hm.verdict(self.stats(), RULES), 'READY FOR USER REVIEW')
        self.assertEqual(hm.verdict(self.stats(settled=200, tournaments=9), RULES), 'READY FOR USER REVIEW')
        self.assertEqual(hm.verdict(self.stats(settled=199), RULES), 'INCONCLUSIVE: NO CHANGE')
        self.assertEqual(hm.verdict(self.stats(tournaments=8), RULES), 'INCONCLUSIVE: NO CHANGE')
        self.assertEqual(hm.verdict(self.stats(settled=150, roi_pct=-20.0), RULES), 'INCONCLUSIVE: NO CHANGE')   # below 200 is never a reject

    def test_money_at_or_below_zero_is_a_reject_at_the_verdict(self):
        self.assertEqual(hm.verdict(self.stats(roi_pct=0.0), RULES), 'REJECT FOR THIS USE')
        self.assertEqual(hm.verdict(self.stats(roi_pct=-3.0, clv_95=(0.5, 1.0)), RULES), 'REJECT FOR THIS USE')

    def test_the_accuracy_gate_is_the_blend_not_the_model_alone(self):
        self.assertEqual(hm.verdict(self.stats(model_minus_book=0.01), RULES), 'READY FOR USER REVIEW')       # F1 alone worse: no block
        self.assertEqual(hm.verdict(self.stats(blend_minus_book=0.0), RULES), 'INCONCLUSIVE: NO CHANGE')      # must be below, not equal
        self.assertEqual(hm.verdict(self.stats(blend_minus_book=0.002, model_minus_book=-0.01), RULES), 'INCONCLUSIVE: NO CHANGE')

    def test_value_against_the_close_needs_its_whole_range_above_zero_and_a_close_on_80_percent(self):
        self.assertEqual(hm.verdict(self.stats(clv_95=(-0.1, 1.4)), RULES), 'INCONCLUSIVE: NO CHANGE')
        self.assertEqual(hm.verdict(self.stats(clv_95=(None, None)), RULES), 'INCONCLUSIVE: NO CHANGE')
        self.assertEqual(hm.verdict(self.stats(close_share=0.79), RULES), 'INCONCLUSIVE: NO CHANGE')
        self.assertEqual(hm.verdict(self.stats(close_share=0.80), RULES), 'READY FOR USER REVIEW')

    def test_the_failure_look_needs_80_bets_and_its_money_floor_is_lower_under_120(self):
        fail = lambda **kw: hm.failure_verdict(self.stats(**kw), RULES)
        self.assertEqual(fail(settled=79, roi_pct=-50.0), 'NO LOOK')
        self.assertEqual(fail(settled=80, roi_pct=-15.0), 'REJECT FOR THIS USE')
        self.assertEqual(fail(settled=119, roi_pct=-14.9), 'CONTINUE')
        self.assertEqual(fail(settled=120, roi_pct=-10.0), 'REJECT FOR THIS USE')
        self.assertEqual(fail(settled=120, roi_pct=-9.9), 'CONTINUE')
        self.assertEqual(fail(settled=150, roi_pct=40.0), 'CONTINUE')                    # nothing can pass at this look

    def test_the_failure_look_value_arm_needs_the_range_below_zero_the_blend_worse_and_enough_closes(self):
        fail = lambda **kw: hm.failure_verdict(self.stats(settled=130, roi_pct=2.0, **kw), RULES)
        self.assertEqual(fail(clv_95=(-2.0, -0.1), blend_minus_book=0.003), 'REJECT FOR THIS USE')
        self.assertEqual(fail(clv_95=(-2.0, -0.1), blend_minus_book=-0.003, model_minus_book=0.02), 'CONTINUE')   # the blend, not the model
        self.assertEqual(fail(clv_95=(-2.0, 0.1), blend_minus_book=0.003), 'CONTINUE')
        self.assertEqual(fail(clv_95=(-2.0, -0.1), blend_minus_book=0.003, close_share=0.5), 'CONTINUE')


class Joined(unittest.TestCase):
    """Points 3 and 4 of amendment 1 on files: the forecast clock is the capture run, and the start is the sharp feed's."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.prices, self.forecasts, self.results, self.out = root / 'prices', root / 'fc', root / 'oncourt', root / 'hm1'
        self.sharp = [sharp('Ada One', 'Ben Two', 2.00, 1.85, '2027-03-09T12:00:00Z', '2027-03-10T19:00:00Z'),
                      sharp('Ada One', 'Ben Two', 2.20, 1.70, '2027-03-10T18:30:00Z', '2027-03-10T19:00:00Z')]

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, prices, forecasts, games=(), sharp_rows=None, reveal=False, rules=RULES, tours=TOURS, now='2027-03-12T09:00:00', hourly=()):
        base.write_prices(self.prices, prices, hourly=hourly)
        for when, rows, through in forecasts:
            base.forecast_file(self.forecasts, when, rows, through)
        write_folder(self.results, games=games, tours=tours)
        return hm.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=rules, out=self.out,
                      sharp=self.sharp if sharp_rows is None else sharp_rows, reveal=reveal, now=T(now))

    def row(self, report, price='last', book='Bet365'):
        rows = [r for r in report['_rows'] if r['bookmaker'] == book and r['price'] == price]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def test_a_forecast_written_after_the_price_last_moved_but_before_the_run_counts(self):
        # the price last moved on 9 March 09:00, the forecast was written on 10 March 10:08, the run read the price at 14:15
        fc = [('2027-03-10T10:08:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T07:59:59+00:00')]
        report = self.go(listing(), fc)
        row = self.row(report)
        self.assertEqual((row['p_model'], row['segment'], row['bet']), (0.55, 'main', 'lo'))
        # SB1 keeps its own clock: the same forecast is refused there, because it did not exist at the price time
        files = sc.load_forecasts(self.forecasts)
        entry = [e for e in sc.listings(sc.read_prices(self.prices)) if e['status'] == 'ok'][0]
        self.assertEqual(sc.pick_forecast(files, entry)['status'], 'no_forecast')

    def test_an_hourly_bet365_only_read_is_never_the_last_price(self):
        # the slice was registered on three reads a day: the 16:15 hourly read is nearer the start but is not read
        fc = [('2027-03-10T10:08:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T07:59:59+00:00')]
        late = '2027-03-10T16:15:00+00:00'
        report = self.go(listing() + listing(odds=(1.60, 2.40), run=late, price_time='2027-03-10T16:00:00Z'), fc, hourly=(late,))
        row = self.row(report)
        self.assertEqual((str(row['run'])[:16], row['o_lo']), ('2027-03-10T14:15', 2.10))

    def test_a_forecast_written_or_trained_after_the_run_does_not_count(self):
        late = [('2027-03-10T15:00:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T07:59:59+00:00')]
        self.assertEqual(self.go(listing(), late)['coverage']['Bet365']['left_out'], {'no_forecast': 1})

    def test_training_through_a_time_after_the_run_does_not_count(self):
        ahead = [('2027-03-10T10:08:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T16:00:00+00:00')]
        self.assertEqual(self.go(listing(), ahead)['coverage']['Bet365']['left_out'], {'no_forecast': 1})

    def test_the_start_comes_from_the_sharp_feed_and_a_run_after_it_is_never_the_last_price(self):
        # the soft-book file says 21:00; the sharp feed says 19:00. The 20:15 run is after the real start, so 14:15 is the last price.
        fc = [('2027-03-10T10:08:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T07:59:59+00:00')]
        prices = (listing(kickoff='2027-03-10T21:00:00Z') +
                  listing(kickoff='2027-03-10T21:00:00Z', run='2027-03-10T20:15:00+00:00', odds=(3.00, 1.35)))
        row = self.row(self.go(prices, fc))
        self.assertEqual((row['run'], row['o_lo'], row['start']), ('2027-03-10T14:15:00+00:00', 2.10, '2027-03-10T19:00:00+00:00'))
        self.assertEqual(row['hours_band'], 'under 6 hours')

    def test_no_run_before_the_sharp_start_leaves_the_match_out(self):
        fc = [('2027-03-10T10:08:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T07:59:59+00:00')]
        report = self.go(listing(kickoff='2027-03-10T21:00:00Z', run='2027-03-10T20:15:00+00:00'), fc)
        self.assertEqual(report['coverage']['Bet365']['left_out'], {'no_price_before_start': 1})

    def test_a_match_the_sharp_feed_does_not_have_is_left_out_and_counted(self):
        fc = [('2027-03-10T10:08:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-10T07:59:59+00:00')]
        report = self.go(listing(), fc, sharp_rows=[])
        self.assertEqual((report['coverage']['Bet365']['left_out'], report['_rows']), ({'no_sharp_start': 1}, []))

    def test_value_against_the_close_and_the_hours_to_the_start(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        prices = listing(run='2027-03-10T08:15:00+00:00')
        row = self.row(self.go(prices, fc, games=[(1, 2, 500, 4, '6-4 6-4', '2027-03-10')]))
        want = 2.10 * sc.margin_free(2.20, 1.70) - 1
        self.assertAlmostEqual(row['clv'], want, places=9)
        self.assertEqual((row['hours_band'], row['outcome'], row['profit']), ('6 hours or more', 'completed', 2.10 - 1))
        self.assertAlmostEqual(row['p_blend'], sc.blend(sc.margin_free(2.10, 1.80), 0.55, RULES['weights']), places=9)

    def test_a_bet_with_no_close_keeps_its_money_and_has_no_value_number(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        row = self.row(self.go(listing(), fc, games=[(2, 1, 500, 4, '6-4 6-4', '2027-03-10')], sharp_rows=self.sharp[:1]))
        self.assertEqual((row['clv'], row['profit']), ('', -1.0))

    def test_other_events_are_out_and_qualifying_and_the_indoor_event_are_apart(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 3), (505, 'Challenger', 3, 3, 4, 0.55, 4),
                                       (502, 'ATP', 3, 5, 6, 0.55, 4), (504, 'ATP', 3, 3, 6, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        prices = (listing() + listing('Cy Three', 'Dan Four', ids=('3', '4'), event='e2') +
                  listing('Ed One', 'Flo Six', ids=('5', '6'), event='e3') + listing('Cy Three', 'Flo Six', ids=('3', '6'), event='e4'))
        sharp_rows = self.sharp + [sharp('Ed One', 'Flo Six', 2.0, 1.85, '2027-03-10T18:30:00Z', '2027-03-10T19:00:00Z'),
                                   sharp('Cy Three', 'Dan Four', 2.0, 1.85, '2027-03-10T18:30:00Z', '2027-03-10T19:00:00Z')]
        report = self.go(prices, fc, sharp_rows=sharp_rows)
        self.assertEqual(sorted((r['lo'], r['segment']) for r in report['_rows'] if r['price'] == 'last'), [(1, 'qualifying'), (5, 'apart')])
        self.assertEqual(report['coverage']['Bet365']['left_out'], {})                    # other events are not HM1's and are not counted

    def test_one_bet_per_match_and_other_books_are_shown_apart(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        prices = (listing(run='2027-03-10T08:15:00+00:00', odds=(2.30, 1.65)) + listing(event='e1b') +
                  listing(book='Ladbrokes', event='L1', odds=(2.00, 1.80)))
        report = self.go(prices, fc)
        self.assertEqual(len([r for r in report['_rows'] if r['bookmaker'] == 'Bet365' and r['price'] == 'last']), 1)
        self.assertEqual((self.row(report)['o_lo'], self.row(report, 'first')['o_lo'], self.row(report, book='Ladbrokes')['o_lo']), (2.10, 2.30, 2.00))

    def test_coverage_has_counts_only_and_a_look_is_refused_until_it_is_due(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        self.go(listing(), fc, games=[(1, 2, 500, 4, '6-4 6-4', '2027-03-10')])
        saved = json.loads((self.out / 'coverage.json').read_text())
        text = json.dumps(saved)
        self.assertNotIn('_rows', saved)
        for word in ('profit', 'roi', 'log_loss', 'clv', 'p_model', 'o_lo'):
            self.assertNotIn(word, text)
        self.assertEqual(saved['coverage']['Bet365']['bets']['last']['main'], {'placed': 1, 'settled': 1, 'void': 0, 'pending': 0, 'with_close': 1})
        self.assertEqual(saved['coverage']['Bet365']['league_check'], {'ok': 1})
        self.assertEqual(saved['looks_due'], [])
        with self.assertRaises(hm.LookNotDue):
            self.go([], [], games=[(1, 2, 500, 4, '6-4 6-4', '2027-03-10')], reveal=True)

    def test_a_look_opens_three_days_after_the_final_scores_once_and_is_logged(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        games = [(1, 2, 500, 4, '6-4 6-4', '2027-03-10'), (5, 6, 500, 12, '6-4 6-4', '2027-03-13'), (3, 4, 500, 12, '6-4 6-4', '2027-03-14')]
        with self.assertRaises(hm.LookNotDue):                      # two days after the later final: not yet
            self.go(listing(), fc, games=games, reveal=True, now='2027-03-16T23:00:00')
        report = self.go([], [], games=games, reveal=True, now='2027-03-17T09:00:00')
        look = report['look']['descriptive']
        self.assertEqual((look['kind'], look['outcome']), ('descriptive', 'DESCRIPTIVE'))
        line = look['primary']
        self.assertEqual((line['settled'], line['won'], line['tournaments']), (1, 1, 1))
        self.assertAlmostEqual(line['roi_pct'], 110.0, places=6)
        self.assertTrue(line['rough'])
        self.assertTrue((self.out / 'look-descriptive.json').is_file() and (self.out / 'look-descriptive-ledger.csv').is_file())
        with self.assertRaises(hm.LookNotDue):
            self.go([], [], games=games, reveal=True, now='2027-03-18T09:00:00')

    def test_a_listed_match_with_no_result_after_the_tournament_was_not_played_and_is_void(self):
        # the forecasts hold every possible pair of a draw, so a listed match can lose a player and never be played
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        games = [(3, 4, 500, 12, '6-4 6-4', '2027-03-14')]
        self.assertEqual(self.row(self.go(listing(), fc, games=games, now='2027-03-16T09:00:00'))['outcome'], 'pending')
        report = self.go([], [], games=games, reveal=True, now='2027-03-17T09:00:00')
        self.assertEqual((self.row(report)['outcome'], self.row(report)['profit']), ('not_played', 0.0))
        line = report['look']['descriptive']['primary']
        self.assertEqual((line['settled'], line['void'], line['pending']), (0, 1, 0))

    def both_draws(self):
        # OnCourt keeps a finished draw on its list for days, so a pair can sit in last week's draw and in this week's at once
        return [('2027-10-05T22:30:00', [(500, 'ATP', 3, 1, 2, 0.40, ''), (501, 'ATP', 3, 1, 2, 0.55, '')], '2027-10-05T07:59:59+00:00')]

    def october(self):
        return (listing(run='2027-10-06T08:15:00+00:00', kickoff='2027-10-06T12:00:00Z'),
                [sharp('Ada One', 'Ben Two', 2.2, 1.7, '2027-10-06T11:30:00Z', '2027-10-06T12:00:00Z')])

    def test_a_pair_in_two_draws_belongs_to_the_draw_it_was_played_in(self):
        prices, sharp_rows = self.october()
        # they also met in the older event, months before: that result is not this match's
        games = [(2, 1, 500, 6, '6-4 6-4', '2027-03-10'), (1, 2, 501, 4, '6-4 6-4', '2027-10-06')]
        report = self.go(prices, self.both_draws(), games=games, sharp_rows=sharp_rows, now='2027-10-07T09:00:00')
        row = self.row(report)
        self.assertEqual((row['tour_id'], row['p_model'], row['outcome'], row['profit']), (501, 0.55, 'completed', 2.10 - 1))
        self.assertEqual(report['coverage']['Bet365']['left_out'], {})

    def test_a_pair_in_two_draws_with_no_result_yet_is_left_out_and_not_guessed(self):
        prices, sharp_rows = self.october()
        report = self.go(prices, self.both_draws(), sharp_rows=sharp_rows, now='2027-10-07T09:00:00')
        self.assertEqual((report['_rows'], report['coverage']['Bet365']['left_out']), ([], {'two_draws': 1}))

    def test_a_forecast_for_last_weeks_draw_is_never_used_for_this_weeks_match(self):
        # only the older draw holds the pair (one of them entered late): no forecast for this match, not a void bet
        prices, sharp_rows = self.october()
        old = [('2027-10-05T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, '')], '2027-10-05T07:59:59+00:00')]
        report = self.go(prices, old, games=[(1, 2, 501, 4, '6-4 6-4', '2027-10-06')], sharp_rows=sharp_rows, now='2027-10-07T09:00:00')
        self.assertEqual((report['_rows'], report['coverage']['Bet365']['left_out']), ([], {'no_forecast': 1}))

    def test_a_match_of_another_event_is_not_counted_while_the_old_draw_lingers(self):
        prices, sharp_rows = self.october()
        old = [('2027-10-05T22:30:00', [(501, 'ATP', 3, 1, 2, 0.55, '')], '2027-10-05T07:59:59+00:00')]
        report = self.go(prices, old, games=[(1, 2, 999, 4, '6-4 6-4', '2027-10-06')], sharp_rows=sharp_rows, now='2027-10-07T09:00:00')
        self.assertEqual((report['_rows'], report['coverage']['Bet365']['left_out']), ([], {}))

    def test_a_look_taken_late_counts_only_tournaments_up_to_its_event(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00'),
              ('2027-10-05T22:30:00', [(501, 'ATP', 3, 3, 4, 0.55, 4)], '2027-10-05T07:59:59+00:00')]
        prices = listing() + listing('Cy Three', 'Dan Four', ids=('3', '4'), event='e9', run='2027-10-06T08:15:00+00:00', kickoff='2027-10-06T12:00:00Z')
        sharp_rows = self.sharp + [sharp('Cy Three', 'Dan Four', 2.2, 1.7, '2027-10-06T11:30:00Z', '2027-10-06T12:00:00Z')]
        games = [(1, 2, 500, 4, '6-4 6-4', '2027-03-10'), (5, 6, 500, 12, '6-4 6-4', '2027-03-14'), (3, 4, 501, 4, '6-4 6-4', '2027-10-06')]
        report = self.go(prices, fc, games=games, sharp_rows=sharp_rows, reveal=True, now='2027-10-08T09:00:00')
        self.assertEqual(len([r for r in report['_rows'] if r['price'] == 'last']), 2)
        self.assertEqual((report['look']['descriptive']['primary']['settled'], report['look']['descriptive']['primary']['tournaments']), (1, 1))

    def test_a_look_is_not_spent_when_the_sharp_captures_were_not_read(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        games = [(1, 2, 500, 4, '6-4 6-4', '2027-03-10'), (5, 6, 500, 12, '6-4 6-4', '2027-03-14')]
        with self.assertRaisesRegex(hm.LookNotDue, 'no sharp captures'):
            self.go(listing(), fc, games=games, sharp_rows=[], reveal=True, now='2027-03-17T09:00:00')
        self.assertFalse((self.out / 'looks.jsonl').exists())
        self.assertIn('descriptive', self.go([], [], games=games, reveal=True, now='2027-03-17T09:00:00')['look'])     # still there to take

    def test_a_failure_look_with_too_few_bets_opens_no_numbers(self):
        fc = [('2027-10-05T22:30:00', [(501, 'ATP', 3, 1, 2, 0.55, 4)], '2027-10-05T07:59:59+00:00')]
        prices = listing(run='2027-10-06T08:15:00+00:00', kickoff='2027-10-06T12:00:00Z')
        sharp_rows = self.sharp + [sharp('Ada One', 'Ben Two', 2.2, 1.7, '2027-10-06T11:30:00Z', '2027-10-06T12:00:00Z')]
        games = [(1, 2, 501, 4, '6-4 6-4', '2027-10-06'), (3, 4, 501, 12, '6-4 6-4', '2027-10-10')]
        rules = dict(RULES, looks=[RULES['looks'][1]])
        report = self.go(prices, fc, games=games, sharp_rows=sharp_rows, reveal=True, rules=rules, now='2027-10-14T09:00:00')
        self.assertEqual(report['look']['failure'], {'kind': 'failure', 'outcome': 'NO LOOK', 'settled': 1})
        self.assertFalse((self.out / 'look-failure-ledger.csv').exists())

    def test_the_soft_book_scorer_and_its_folder_are_not_touched(self):
        fc = [('2027-03-09T22:30:00', [(500, 'ATP', 3, 1, 2, 0.55, 4)], '2027-03-09T07:59:59+00:00')]
        sb1 = Path(self.tmp.name) / 'sb1'
        self.go(listing(), fc)
        before = sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=base.RULES, out=sb1, today='2027-03-12',
                        now=T('2027-03-12T09:00:00'))
        hm.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=RULES, out=self.out, sharp=self.sharp,
               now=T('2027-03-12T09:05:00'))
        after = sc.run(prices=self.prices, forecasts=self.forecasts, results=self.results, rules=base.RULES, out=sb1, today='2027-03-12',
                       now=T('2027-03-12T09:00:00'))
        self.assertEqual(before, after)
        self.assertEqual(sorted(p.name for p in sb1.iterdir()), ['coverage.json'])


class Numbers(unittest.TestCase):
    def rows(self):
        out = []
        for n in range(40):
            won = n % 2 == 0
            out.append({'tour_id': 500 + n % 4, 'event': f'E{n % 4}', 'outcome': 'completed', 'lo_won': int(won), 'bet': 'lo', 'o_lo': 2.2, 'o_hi': 1.7,
                        'p_model': 0.5, 'p_book': 0.44, 'p_blend': 0.47, 'profit': 1.2 if won else -1.0, 'clv': 0.02 if n % 5 else '',
                        'hours_band': 'under 6 hours', 'start': f'2027-03-{1 + n % 20:02d}T10:00:00+00:00'})
        out.append(dict(out[0], bet='', profit=0.0, clv=''))
        out.append(dict(out[0], outcome='retired', profit=0.0, lo_won=''))
        return out

    def test_money_accuracy_and_value_lines(self):
        line = hm.summary(self.rows(), RULES)
        self.assertEqual((line['matches'], line['settled'], line['won'], line['lost'], line['void'], line['tournaments']), (41, 40, 20, 20, 1, 4))
        self.assertAlmostEqual(line['roi_pct'], 100 * (20 * 1.2 - 20) / 40, places=9)
        self.assertAlmostEqual(line['expected_wins'], 20.0, places=9)
        self.assertAlmostEqual(line['close_share'], 32 / 40, places=9)
        self.assertAlmostEqual(line['clv_pct'], 2.0, places=9)
        ll = lambda p: -(21 * math.log(p) + 20 * math.log(1 - p)) / 41
        self.assertAlmostEqual(line['blend_minus_book'], ll(0.47) - ll(0.44), places=9)
        self.assertAlmostEqual(line['model_minus_book'], ll(0.5) - ll(0.44), places=9)
        self.assertTrue(line['rough'])
        self.assertEqual(line['by_hours'], {'under 6 hours': {'settled': 40, 'profit': 4.0}})
        self.assertEqual(sorted(line['by_event']), ['E0', 'E1', 'E2', 'E3'])


if __name__ == '__main__':
    unittest.main()
