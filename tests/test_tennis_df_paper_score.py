import csv, json, math, sys, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import tennis_df_forecast as fc
import tennis_df_paper_score as sc

UTC = timezone.utc
T0 = datetime(2027, 1, 4, 10, 20, tzinfo=UTC)                 # the first forecast file
START = datetime(2027, 1, 5, 3, 0, tzinfo=UTC)                # the match
PLAYERS = {1: 'Ada One', 2: 'Ben Two', 3: 'Cal Three', 4: 'Dan Four', 5: 'Eve Five', 6: 'Fay Six', 7: 'Ada One/Ben Two'}
TOURS = {100: ('Test International - Brisbane', 2), 400: ('Test Open - Melbourne', 4), 300: ('Test Challenger', 1)}
LINE_HEAD = ['event_id', 'date', 'tour', 'tournament', 'player', 'opponent', 'market', 'line', 'over_odds', 'under_odds', 'bookmaker', 'capture_ts', 'match_start_utc', 'raw_market_name']
P1, P2, MATCH = (3.0, 0.15), (2.0, 0.18), (5.0, 0.10)        # mean and alpha in the forecast for pair 1 v 2


def price_for(edge, mean, alpha, line):
    return round((1 + edge) / sc.chance_over(mean, alpha, line), 4)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); base = Path(self.tmp.name)
        self.fdir, self.lines, self.oc, self.out, self.alias = base / 'forecasts', base / 'inbox', base / 'oncourt', base / 'out', base / 'aliases.csv'
        self.lines.mkdir(); self.oc.mkdir()
        (self.oc / 'players_atp.csv').write_text('id,name\n' + ''.join(f'{i},{n}\n' for i, n in PLAYERS.items()), encoding='utf-8')
        (self.oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank\n' + ''.join(f'{i},"{n}",1,2027-01-04,{r}\n' for i, (n, r) in TOURS.items()), encoding='utf-8')
        self.alias.write_text('tour,alias,player_name\nATP,Benny Two,Ben Two\nWTA,Cal Three,Dan Four\n', encoding='utf-8')
        self.games, self.stats, self.rows = [], [], []
        self.forecast(T0, [self.pair(1, 2)])

    def tearDown(self):
        self.tmp.cleanup()

    def pair(self, a, b, tour=100, best_of=3, listed=1, p1=P1, p2=P2, match=MATCH, listed_round=4):
        return ({'tour_id': tour, 'tournament': TOURS[tour][0], 'court_id': 1, 'best_of': best_of, 'p1_id': a, 'p2_id': b, 'listed': listed, 'listed_round': listed_round if listed else ''},
                {'fit_year': 2027, 'p1_df_mean': p1[0], 'p1_df_alpha': p1[1], 'p2_df_mean': p2[0], 'p2_df_alpha': p2[1], 'match_df_mean': match[0], 'match_df_alpha': match[1],
                 'p1_serve_points': 80.0, 'p2_serve_points': 78.0})

    def forecast(self, at, pairs, train_through=None):
        keys = [k for k, _ in pairs]; rows = [{'key': n, **r} for n, (_, r) in enumerate(pairs)]
        meta = {'ratings_day': at.date().isoformat(), 'train_through': (train_through or at.replace(hour=7, minute=59, second=59)).isoformat(), 'export_completed_at': at.isoformat(),
                'model': 'AD1', 'code_sha256': 'c' * 64, 'state_sha256': 's' * 64}
        fc.write_forecasts(self.fdir, at, keys, rows, meta)

    def price(self, at, line, odds, player='Ada One', opponent='Ben Two', market='double_faults', name='Player Double Faults', start=START, book='Bet365', tour='ATP', event='9001'):
        self.rows.append([event, start.date().isoformat(), tour, 'Brisbane', player, opponent, market, line, odds, '', book, at.strftime('%Y-%m-%dT%H:%M:%S.123456789Z'),
                          start.strftime('%Y-%m-%dT%H:%M:%SZ'), name])

    def result(self, w, l, w_df, l_df, score='6-3 6-4', tour=100, rnd=4, day='2027-01-05', stats=True):
        self.games.append(f'{w},{l},{tour},{rnd},{score},{day}')
        if stats:
            self.stats.append(f'{w},{l},{tour},{rnd},{w_df},{l_df},80,78')

    def score(self, now=datetime(2027, 1, 6, 12, 0, tzinfo=UTC)):
        with (self.lines / 'bet365-lines-2027-01-04.csv').open('w', encoding='utf-8', newline='') as h:
            w = csv.writer(h); w.writerow(LINE_HEAD); w.writerows(self.rows)
        (self.oc / 'games_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n' + '\n'.join(self.games) + '\n', encoding='utf-8')
        (self.oc / 'stat_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,w_df,l_df,w_svpt,l_svpt\n' + '\n'.join(self.stats) + '\n', encoding='utf-8')
        summary = sc.run(self.fdir, self.lines, self.oc, self.alias, self.out, now)
        with (self.out / 'ledger.csv').open(encoding='utf-8') as h:
            return summary, list(csv.DictReader(h))


class Chance(unittest.TestCase):
    def test_with_almost_no_spread_it_is_the_poisson_chance(self):
        self.assertAlmostEqual(sc.chance_over(2.0, 1e-7, 1.5), 1 - math.exp(-2) * 3, places=5)
        self.assertAlmostEqual(sc.chance_over(2.0, 1e-7, 0.5), 1 - math.exp(-2), places=5)

    def test_more_spread_fattens_the_tail_and_a_higher_line_is_less_likely(self):
        self.assertGreater(sc.chance_over(3.0, 0.4, 7.5), sc.chance_over(3.0, 0.1, 7.5))
        ladder = [sc.chance_over(3.0, 0.15, x) for x in (0.5, 1.5, 2.5, 4.5, 7.5)]
        self.assertEqual(ladder, sorted(ladder, reverse=True)); self.assertTrue(all(0 < c < 1 for c in ladder))

    def test_time_reader_takes_nine_decimals(self):
        self.assertEqual(sc.when('2027-01-04T16:27:35.434790828Z'), datetime(2027, 1, 4, 16, 27, 35, 434790, tzinfo=UTC))
        self.assertEqual(sc.when('2027-01-04T10:20:00+00:00'), T0)


class PriceRule(Base):
    def test_the_first_price_with_a_forecast_before_it_is_used_and_the_earlier_one_is_only_shown(self):
        good = price_for(0.10, *P1, 2.5)
        self.price(T0 - timedelta(hours=1), 2.5, 3.33); self.price(T0 + timedelta(hours=1), 2.5, good); self.price(T0 + timedelta(hours=9), 2.5, good - 0.2)
        summary, bets = self.score()
        self.assertEqual(len(bets), 1); b = bets[0]
        self.assertEqual((float(b['price']), b['price_time'], float(b['earlier_price']), float(b['later_price'])), (good, '2027-01-04T11:20:00+00:00', 3.33, round(good - 0.2, 4)))
        self.assertAlmostEqual(float(b['edge']), 0.10, places=3)
        self.assertEqual(summary['counts']['player_had_an_earlier_price'], 1)
        self.assertEqual((b['forecast_file'], b['forecast_written'], b['status']), ('2027/01/04/1020-forecasts.csv.gz', '2027-01-04T10:20:00+00:00', 'pending'))

    def test_a_price_only_seen_before_the_forecast_gets_no_bet(self):
        self.price(T0 - timedelta(minutes=5), 2.5, 9.0)
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_no_forecast_before_any_price']), ([], 1))

    def test_a_forecast_older_than_36_hours_is_not_used(self):
        late = START + timedelta(days=2)
        self.price(T0 + timedelta(hours=36, minutes=1), 2.5, 9.0, start=late)
        self.assertEqual(self.score()[1], [])
        self.price(T0 + timedelta(hours=35, minutes=59), 2.5, price_for(0.10, *P1, 2.5), start=late)
        self.assertEqual(len(self.score()[1]), 1)

    def test_a_forecast_whose_results_cutoff_is_after_the_price_is_not_used(self):
        self.tmp.cleanup(); self.setUp_again(train_through=T0 + timedelta(hours=2))
        self.price(T0 + timedelta(hours=1), 2.5, price_for(0.10, *P1, 2.5))
        self.assertEqual(self.score()[1], [])

    def setUp_again(self, train_through):
        self.tmp = tempfile.TemporaryDirectory(); base = Path(self.tmp.name)
        self.fdir, self.lines, self.oc, self.out, self.alias = base / 'forecasts', base / 'inbox', base / 'oncourt', base / 'out', base / 'aliases.csv'
        self.lines.mkdir(); self.oc.mkdir()
        (self.oc / 'players_atp.csv').write_text('id,name\n' + ''.join(f'{i},{n}\n' for i, n in PLAYERS.items()), encoding='utf-8')
        (self.oc / 'tours_atp.csv').write_text('id,name,court_id,date,rank\n' + ''.join(f'{i},"{n}",1,2027-01-04,{r}\n' for i, (n, r) in TOURS.items()), encoding='utf-8')
        self.games, self.stats, self.rows = [], [], []
        self.forecast(T0, [self.pair(1, 2)], train_through=train_through)

    def test_the_newest_eligible_forecast_is_the_one_used(self):
        self.forecast(T0 + timedelta(hours=12), [self.pair(1, 2, p1=(4.0, 0.15), match=(6.0, 0.10))])
        self.price(T0 + timedelta(hours=13), 2.5, price_for(0.10, 4.0, 0.15, 2.5))
        b = self.score()[1][0]
        self.assertEqual((b['forecast_file'], float(b['mean'])), ('2027/01/04/2220-forecasts.csv.gz', 4.0))

    def test_prices_at_or_after_the_start_are_ignored(self):
        good = price_for(0.10, *P1, 2.5)
        self.price(T0 + timedelta(hours=1), 2.5, good); self.price(START, 2.5, 1.5); self.price(START + timedelta(minutes=30), 2.5, 1.2)
        self.assertEqual(float(self.score()[1][0]['later_price']), good)

    def test_a_match_moved_to_the_next_day_is_still_one_bet(self):
        good = price_for(0.10, *P1, 2.5)
        self.price(T0 + timedelta(hours=1), 2.5, good); self.price(T0 + timedelta(hours=20), 2.5, good + 0.1, start=START + timedelta(days=1), event='9002')
        bets = self.score()[1]
        self.assertEqual((len(bets), float(bets[0]['price']), float(bets[0]['later_price']), bets[0]['start_utc']), (1, good, round(good + 0.1, 4), '2027-01-06T03:00:00+00:00'))


class BetRule(Base):
    def test_edge_and_price_limits(self):
        for edge, line, bets in ((0.04, 2.5, 0), (0.05, 2.5, 1), (0.40, 2.5, 1), (0.41, 2.5, 0)):
            self.rows = []; self.price(T0 + timedelta(hours=1), line, (1 + edge) / sc.chance_over(*P1, line) + (1e-6 if bets else 0) * (1 if edge < 0.2 else -1))
            self.assertEqual(len(self.score()[1]), bets, edge)
        self.rows = []; self.price(T0 + timedelta(hours=1), 0.5, 1.39); self.price(T0 + timedelta(hours=1), 9.5, 6.01)
        self.assertEqual(self.score()[1], [])

    def test_one_bet_per_player_the_line_with_the_highest_edge(self):
        self.price(T0 + timedelta(hours=1), 2.5, price_for(0.08, *P1, 2.5)); self.price(T0 + timedelta(hours=1), 4.5, price_for(0.20, *P1, 4.5))
        self.price(T0 + timedelta(hours=1), 1.5, price_for(0.12, *P2, 1.5), player='Ben Two', opponent='Ada One')
        bets = self.score()[1]
        self.assertEqual(sorted((b['player_id'], b['line']) for b in bets), [('1', '4.5'), ('2', '1.5')])
        self.assertAlmostEqual(float(next(b for b in bets if b['player_id'] == '2')['mean']), 2.0)

    def test_only_the_two_registered_row_names_from_one_bookmaker_are_read(self):
        good = price_for(0.10, *P1, 2.5); t = T0 + timedelta(hours=1)
        self.price(t, 2.5, good, name='Team Total (Double Faults) Home'); self.price(t, 2.5, good, book='Grosvenor'); self.price(t, 2.5, good, tour='WTA')
        self.price(t, 2.5, good, market='match_double_faults', name='Team Total (Double Faults) Home'); self.price(t, 2.5, good, market='aces', name='Player Aces')
        summary, bets = self.score()
        self.assertEqual((bets, summary['price_rows_matched']), ([], 0))

    def test_a_row_with_no_over_price_is_counted_not_read(self):
        self.price(T0 + timedelta(hours=1), 2.5, '', market='match_double_faults', name='Totals (Double Faults)')
        summary, bets = self.score()
        self.assertEqual((bets, summary['rows_without_an_over_price'], summary['rows_unreadable']), ([], 1, 0))

    def test_whole_number_lines_are_left_out_and_counted(self):
        self.price(T0 + timedelta(hours=1), 3.0, 4.0)
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_whole_number_line']), ([], 1))

    def test_match_total_uses_the_match_forecast(self):
        self.price(T0 + timedelta(hours=1), 5.5, price_for(0.10, *MATCH, 5.5), market='match_double_faults', name='Totals (Double Faults)')
        b = self.score()[1][0]
        self.assertEqual((b['test'], b['player_id'], float(b['mean']), float(b['alpha'])), ('match', '', 5.0, 0.10))


class MatchLadder(Base):
    """Amendment 3: Bet365's "Match N+" ladder is a third reading of its own. Same forecast and rules as the match test, never pooled with it."""
    LADDER = dict(market='match_double_faults', name='Match Double Faults')
    TWO_WAY = dict(market='match_double_faults', name='Totals (Double Faults)')

    def test_a_ladder_row_is_a_bet_of_the_ladder_test_on_the_match_forecast(self):
        self.price(T0 + timedelta(hours=1), 5.5, price_for(0.10, *MATCH, 5.5), **self.LADDER)
        summary, bets = self.score()
        (b,) = bets
        self.assertEqual((b['test'], b['market'], b['player_id'], float(b['mean']), float(b['alpha'])), ('ladder', 'match_double_faults', '', 5.0, 0.10))
        self.assertEqual((summary['tests']['ladder']['bets_picked'], summary['tests']['match']['bets_picked'], summary['tests']['player']['bets_picked']), (1, 0, 0))

    def test_the_ladder_and_the_two_way_total_are_never_pooled(self):
        t = T0 + timedelta(hours=1)
        two_way, ladder = price_for(0.08, *MATCH, 5.5), price_for(0.20, *MATCH, 5.5)
        self.price(t, 5.5, two_way, **self.TWO_WAY); self.price(t, 5.5, ladder, **self.LADDER)
        summary, bets = self.score()
        self.assertEqual({b['test']: float(b['price']) for b in bets}, {'match': two_way, 'ladder': ladder})
        self.assertEqual((summary['counts']['match_contracts'], summary['counts']['ladder_contracts']), (1, 1))

    def test_one_ladder_bet_a_match_the_line_with_the_highest_edge(self):
        t = T0 + timedelta(hours=1)
        for line, edge in ((4.5, 0.06), (5.5, 0.25), (6.5, 0.12)):
            self.price(t, line, price_for(edge, *MATCH, line), **self.LADDER)
        (b,) = self.score()[1]
        self.assertEqual((b['test'], float(b['line'])), ('ladder', 5.5))

    def test_a_ladder_bet_counts_both_players_double_faults(self):
        self.price(T0 + timedelta(hours=1), 5.5, price_for(0.10, *MATCH, 5.5), **self.LADDER); self.result(2, 1, 4, 2)
        b = self.score()[1][0]
        self.assertEqual((b['test'], b['count'], b['won'], b['status']), ('ladder', '6', '1', 'settled'))

    def test_a_ladder_bet_follows_the_same_retirement_rule(self):
        self.price(T0 + timedelta(hours=1), 5.5, price_for(0.10, *MATCH, 5.5), **self.LADDER); self.result(2, 1, 2, 1, score='6-3 2-1 ret.')
        self.assertEqual(self.score()[1][0]['status'], 'void')

    def test_the_ladder_name_under_the_player_market_is_not_read(self):
        self.price(T0 + timedelta(hours=1), 5.5, price_for(0.10, *MATCH, 5.5), market='double_faults', name='Match Double Faults')
        summary, bets = self.score()
        self.assertEqual((bets, summary['price_rows_matched']), ([], 0))

    def test_where_a_match_has_both_markets_the_two_first_prices_for_a_line_are_shown_side_by_side(self):
        t = T0 + timedelta(hours=1)
        self.price(t, 5.5, 1.90, **self.TWO_WAY); self.price(t + timedelta(hours=2), 5.5, 1.95, **self.TWO_WAY)
        self.price(t + timedelta(hours=1), 5.5, 2.05, **self.LADDER); self.price(t + timedelta(hours=1), 6.5, 2.90, **self.LADDER)
        summary, _ = self.score()
        with (self.out / 'both-markets.csv').open(encoding='utf-8') as h:
            rows = list(csv.DictReader(h))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['p1_id'], rows[0]['p2_id'], float(rows[0]['line']), float(rows[0]['two_way_price']), float(rows[0]['ladder_price'])), ('1', '2', 5.5, 1.90, 2.05))
        self.assertEqual((rows[0]['two_way_time'][:16], rows[0]['ladder_time'][:16]), ('2027-01-04T11:20', '2027-01-04T12:20'))
        self.assertEqual(summary['both_markets'], {'lines': 1, 'ladder_price_higher': 1, 'two_way_price_higher': 0, 'same_price': 0})

    def test_with_one_market_only_nothing_is_shown_side_by_side(self):
        self.price(T0 + timedelta(hours=1), 5.5, 2.05, **self.LADDER)
        summary, _ = self.score()
        self.assertEqual(summary['both_markets'], {'lines': 0, 'ladder_price_higher': 0, 'two_way_price_higher': 0, 'same_price': 0})
        with (self.out / 'both-markets.csv').open(encoding='utf-8') as h:
            self.assertEqual(list(csv.DictReader(h)), [])

    def test_the_side_by_side_file_is_description_only_and_changes_no_bet(self):
        t = T0 + timedelta(hours=1)
        self.price(t, 5.5, price_for(0.10, *MATCH, 5.5), **self.TWO_WAY)
        alone = self.score()[1]
        self.price(t, 5.5, price_for(0.30, *MATCH, 5.5), **self.LADDER)
        both = self.score()[1]
        self.assertEqual([b for b in both if b['test'] == 'match'], alone)


class NamesAndFormats(Base):
    def test_alias_initial_and_word_order_match_and_a_stranger_is_listed(self):
        t = T0 + timedelta(hours=1); good = price_for(0.10, *P1, 2.5)
        self.price(t, 2.5, good, player='One Ada', opponent='Benny Two')
        self.price(t, 2.5, good, player='Zed Nobody', opponent='Ben Two', event='9009')
        summary, bets = self.score()
        self.assertEqual(([b['player_id'] for b in bets], summary['names_not_matched'], summary['counts']['rows_name_not_matched']), (['1'], ['Zed Nobody'], 1))

    def test_a_doubles_team_or_a_player_no_forecast_knows_is_not_matched(self):
        self.price(T0 + timedelta(hours=1), 2.5, 3.0, player='Cal Three', opponent='Dan Four')
        self.assertEqual(self.score()[0]['names_not_matched'], ['Cal Three', 'Dan Four'])

    def test_grand_slam_pair_takes_the_format_it_was_listed_in(self):
        slam = START + timedelta(days=14)
        self.forecast(slam - timedelta(hours=10), [self.pair(5, 6, tour=400, best_of=3, listed=0, p1=(3.0, 0.15)), self.pair(5, 6, tour=400, best_of=5, listed=1, p1=(4.5, 0.12))])
        self.price(slam - timedelta(hours=5), 4.5, price_for(0.10, 4.5, 0.12, 4.5), player='Eve Five', opponent='Fay Six', start=slam)
        b = self.score()[1][0]
        self.assertEqual((b['best_of'], float(b['mean'])), ('5', 4.5))

    def test_unlisted_grand_slam_pair_waits_for_the_played_round(self):
        slam = START + timedelta(days=14)
        self.forecast(slam - timedelta(hours=10), [self.pair(5, 6, tour=400, best_of=3, listed=0, p1=(3.0, 0.15)), self.pair(5, 6, tour=400, best_of=5, listed=0, p1=(4.5, 0.12))])
        self.price(slam - timedelta(hours=5), 2.5, price_for(0.10, 3.0, 0.15, 2.5), player='Eve Five', opponent='Fay Six', start=slam)
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_draw_or_format_not_known_yet']), ([], 1))
        self.result(5, 6, 4, 1, tour=400, rnd=2, day=slam.date().isoformat())             # a qualifying round: best of three
        b = self.score()[1][0]
        self.assertEqual((b['best_of'], float(b['mean']), b['status'], b['won']), ('3', 3.0, 'settled', '1'))


class TwoDraws(Base):
    """The same two players can sit in two draws listed at once, such as a final on Sunday and next week's field."""

    def both(self, listed_new):
        at = START + timedelta(days=5)
        self.forecast(at - timedelta(hours=10), [self.pair(1, 2, tour=100, listed=0, p1=(3.0, 0.15)), self.pair(1, 2, tour=400, best_of=3, listed=listed_new, p1=(4.0, 0.15), listed_round=2)])
        self.price(at - timedelta(hours=5), 2.5, price_for(0.10, 4.0 if listed_new else 3.0, 0.15, 2.5), start=at)
        return at

    def test_the_draw_the_match_was_listed_in_is_used(self):
        self.both(listed_new=1)
        b = self.score()[1][0]
        self.assertEqual((b['tour_id'], float(b['mean'])), ('400', 4.0))

    def test_listed_nowhere_it_waits_for_the_played_tournament(self):
        at = self.both(listed_new=0)
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_draw_or_format_not_known_yet']), ([], 1))
        self.result(1, 2, 3, 1, tour=100, day=at.date().isoformat())
        b = self.score()[1][0]
        self.assertEqual((b['tour_id'], float(b['mean']), b['status']), ('100', 3.0, 'settled'))

    def test_a_listing_older_than_three_days_before_the_start_is_not_used(self):
        at = START + timedelta(days=5)
        self.forecast(at - timedelta(hours=80), [self.pair(1, 2, tour=100, listed=1, p1=(3.0, 0.15))])            # their earlier meeting, 3 days 8 hours before
        self.forecast(at - timedelta(hours=10), [self.pair(1, 2, tour=100, listed=0, p1=(3.0, 0.15)), self.pair(1, 2, tour=400, best_of=3, listed=0, p1=(4.0, 0.15))])
        self.price(at - timedelta(hours=5), 2.5, price_for(0.10, 3.0, 0.15, 2.5), start=at)
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_draw_or_format_not_known_yet']), ([], 1))
        self.forecast(at - timedelta(hours=71), [self.pair(1, 2, tour=400, best_of=3, listed=1, p1=(4.0, 0.15), listed_round=2)])
        self.rows = []; self.price(at - timedelta(hours=5), 2.5, price_for(0.10, 4.0, 0.15, 2.5), start=at)
        self.assertEqual(self.score()[1][0]['tour_id'], '400')                                                       # 2 days 23 hours before: used

    def test_a_listing_that_disagrees_with_the_played_match_gives_no_bet(self):
        at = self.both(listed_new=1)
        self.result(1, 2, 3, 1, tour=100, day=at.date().isoformat())
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_draw_or_format_not_known_yet']), ([], 1))


class Results(Base):
    def bet(self, line=2.5):
        self.good = price_for(0.10, *P1, line)
        self.price(T0 + timedelta(hours=1), line, self.good); self.price(T0 + timedelta(hours=9), line, self.good - 0.3)

    def test_a_win_and_a_loss(self):
        self.bet(); self.result(1, 2, 3, 1)
        b = self.score()[1][0]
        self.assertEqual((b['status'], b['count'], b['won'], float(b['profit']), float(b['profit_at_later_price'])), ('settled', '3', '1', round(self.good - 1, 4), round(self.good - 1.3, 4)))
        self.games, self.stats = [], []; self.result(2, 1, 5, 2)                            # player 1 lost the match and hit 2
        b = self.score()[1][0]
        self.assertEqual((b['count'], b['won'], float(b['profit'])), ('2', '0', -1.0))

    def test_retired_after_the_line_was_passed_is_paid(self):
        self.bet(); self.result(1, 2, 4, 0, score='6-3 2-1 ret.')
        summary, bets = self.score()
        self.assertEqual((bets[0]['status'], bets[0]['count'], bets[0]['won'], float(bets[0]['profit'])), ('settled', '4', '1', round(self.good - 1, 4)))
        t = summary['tests']['player']
        self.assertEqual((t['settled'], t['paid_before_a_retirement'], t['void'], t['settled_completed_only']), (1, 1, 0, 0))

    def test_retired_before_the_line_was_passed_is_void(self):
        self.bet(); self.result(1, 2, 2, 0, score='6-3 2-1 ret.')
        summary, bets = self.score()
        self.assertEqual((bets[0]['status'], bets[0]['count'], bets[0]['won'], bets[0]['profit']), ('void', '2', '', ''))
        self.assertEqual((summary['tests']['player']['void'], summary['tests']['player']['settled']), (1, 0))

    def test_a_walkover_is_void_and_a_retirement_without_stats_is_not_guessed(self):
        self.bet(); self.result(1, 2, 0, 0, score='w/o', stats=False)
        self.assertEqual(self.score()[1][0]['status'], 'void')
        self.games = []; self.result(1, 2, 0, 0, score='6-3 2-1 ret.', stats=False)
        self.assertEqual(self.score()[1][0]['status'], 'no_stats')

    def test_an_abandoned_match_is_void_even_when_the_line_was_passed(self):
        self.bet(); self.result(1, 2, 9, 0, score='6-3 2-1 unf.')
        self.assertEqual(self.score()[1][0]['status'], 'void')          # the rule names retirement and disqualification only

    def test_a_match_with_no_result_after_a_week_is_marked_not_played(self):
        self.bet()
        self.assertEqual(self.score(START + timedelta(days=6))[1][0]['status'], 'pending')
        summary, bets = self.score(START + timedelta(days=8))
        self.assertEqual((bets[0]['status'], summary['tests']['player']['not_played'], summary['tests']['player']['pending']), ('not_played', 1, 0))

    def test_no_result_is_pending_and_no_stats_is_not_a_loss(self):
        self.bet()
        self.assertEqual(self.score()[1][0]['status'], 'pending')
        self.result(1, 2, 0, 0, stats=False)
        self.assertEqual((self.score()[1][0]['status'], self.score()[0]['tests']['player']['settled']), ('no_stats', 0))

    def test_a_result_far_from_the_start_or_at_a_challenger_is_not_taken(self):
        self.bet(); self.result(1, 2, 9, 9, day='2027-01-09'); self.result(1, 2, 9, 9, tour=300)
        self.assertEqual(self.score()[1][0]['status'], 'pending')

    def test_two_results_near_the_start_are_left_unclear(self):
        self.bet(); self.result(1, 2, 3, 1); self.result(2, 1, 3, 1, rnd=5, day='2027-01-06')
        self.assertEqual(self.score()[1][0]['status'], 'unclear')

    def test_match_total_counts_both_players(self):
        self.price(T0 + timedelta(hours=1), 5.5, price_for(0.10, *MATCH, 5.5), market='match_double_faults', name='Totals (Double Faults)'); self.result(2, 1, 4, 2)
        b = self.score()[1][0]
        self.assertEqual((b['count'], b['won']), ('6', '1'))


class TwoMeetings(Base):
    def test_a_line_offered_only_at_the_second_meeting_is_not_mixed_with_the_first(self):
        again = START + timedelta(days=30); at = again - timedelta(hours=16)
        self.forecast(at, [self.pair(1, 2)])
        self.price(T0 + timedelta(hours=1), 2.5, price_for(0.10, *P1, 2.5))
        self.price(at + timedelta(hours=1), 2.5, price_for(0.08, *P1, 2.5), start=again, event='9002')
        self.price(at + timedelta(hours=1), 3.5, price_for(0.20, *P1, 3.5), start=again, event='9002')
        bets = self.score()[1]
        self.assertEqual(sorted((b['start_utc'][:10], float(b['line'])) for b in bets), [('2027-01-05', 2.5), ('2027-02-04', 3.5)])


class WrongDraw(Base):
    """A price can come out while only last week's draw is saved. That forecast is for another tournament."""

    def test_last_weeks_draw_is_not_used_and_the_next_capture_with_the_right_draw_is(self):
        new = T0 + timedelta(hours=12); start = T0 + timedelta(hours=30)
        self.forecast(new, [self.pair(1, 2, tour=400, best_of=3, listed=1, listed_round=1, p1=(4.0, 0.15))])
        good = price_for(0.10, 4.0, 0.15, 2.5)
        self.price(T0 + timedelta(hours=1), 2.5, 3.0, start=start); self.price(new + timedelta(hours=1), 2.5, good, start=start)
        summary, bets = self.score()
        self.assertEqual([(b['tour_id'], float(b['mean']), float(b['price'])) for b in bets], [('400', 4.0, good)])
        self.assertEqual(summary['counts']['player_had_an_earlier_price'], 1)

    def test_a_forecast_for_another_tournament_than_the_played_one_gives_no_bet(self):
        self.price(T0 + timedelta(hours=1), 2.5, price_for(0.10, *P1, 2.5)); self.result(1, 2, 3, 1, tour=400, rnd=1)
        summary, bets = self.score()
        self.assertEqual((bets, summary['counts']['player_draw_or_format_not_known_yet']), ([], 1))


class Files(Base):
    def test_a_changed_forecast_file_stops_the_scoring(self):
        (self.fdir / '2027/01/04/1020-forecasts.csv.gz').write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            self.score()

    def test_same_input_gives_the_same_ledger(self):
        self.price(T0 + timedelta(hours=1), 2.5, price_for(0.10, *P1, 2.5)); self.result(1, 2, 3, 1)
        a = self.score()[0]; first = (self.out / 'ledger.csv').read_bytes()
        b = self.score()[0]
        self.assertEqual((a['ledger_sha256'], (self.out / 'ledger.csv').read_bytes()), (b['ledger_sha256'], first))
        self.assertEqual(a['real_stake'], 0)

    def test_prices_before_the_record_starts_are_not_read(self):
        early = datetime(2026, 12, 30, 3, 0, tzinfo=UTC)
        self.forecast(early - timedelta(hours=12), [self.pair(1, 2)])
        self.price(early - timedelta(hours=5), 2.5, price_for(0.10, *P1, 2.5), start=early)
        self.assertEqual(self.score()[0]['price_rows_matched'], 0)


def made_bets(n, tournaments, win_every, price=3.0, chance=0.36):
    return [{'test': 'player', 'status': 'settled', 'result': '6-3 6-4', 'start_utc': f'2027-02-{1 + i % 27:02d}T10:{i % 60:02d}:00+00:00', 'p1_id': i, 'p2_id': i + 1000, 'player_id': i, 'tour_id': i % tournaments,
             'chance': chance, 'price': price, 'won': int((i // tournaments) % win_every == 0), 'profit': price - 1 if (i // tournaments) % win_every == 0 else -1.0,
             'profit_at_later_price': price - 1.1 if (i // tournaments) % win_every == 0 else -1.0}
            for i in range(n)]          # every tournament gets the same share of wins


class Words(unittest.TestCase):
    early, late = date(2027, 4, 1), date(2027, 7, 31)

    def test_running_until_the_counts_or_the_date(self):
        self.assertEqual(sc.read_test('player', made_bets(120, 20, 2), self.early)['word'], 'RUNNING')
        self.assertEqual(sc.read_test('player', made_bets(299, 20, 2), self.early)['word'], 'RUNNING')
        self.assertEqual(sc.read_test('player', made_bets(300, 19, 2), self.early)['word'], 'RUNNING')

    def test_ready_needs_the_counts_profit_and_both_lower_bounds_above_zero(self):
        t = sc.read_test('player', made_bets(300, 20, 2), self.early)             # wins 8 in 15 at 3.0: +60%
        self.assertEqual((t['word'], t['bets_counted'], t['tournaments'], t['profit_per_bet']), ('READY FOR USER REVIEW', 300, 20, round((8 * 2 - 7) / 15, 4)))
        self.assertGreater(min(t['lower_bound_by_tournament'], t['lower_bound_by_match']), 0)

    def test_small_profit_with_a_bound_below_zero_keeps_paper(self):
        t = sc.read_test('player', made_bets(300, 20, 3, price=3.1), self.early)  # wins a third at 3.1: about +3%
        self.assertEqual(t['word'], 'KEEP PAPER'); self.assertLess(min(t['lower_bound_by_tournament'], t['lower_bound_by_match']), 0)

    def test_ready_is_refused_when_wins_fall_well_short_of_what_was_expected(self):
        self.assertEqual(sc.read_test('player', made_bets(300, 20, 2, chance=0.70), self.early)['word'], 'KEEP PAPER')

    def test_reject_at_the_look_or_at_the_verdict(self):
        self.assertEqual(sc.read_test('player', made_bets(150, 10, 4), self.early)['word'], 'REJECT FOR THIS USE')        # a quarter at 3.0: -25% at the look
        self.assertEqual(sc.read_test('player', made_bets(300, 20, 3, price=2.8), self.early)['word'], 'REJECT FOR THIS USE')   # about -7% at the verdict

    def test_the_final_date_closes_a_short_record(self):
        self.assertEqual(sc.read_test('player', made_bets(149, 20, 2), self.late)['word'], 'INCONCLUSIVE: NO CHANGE')
        self.assertEqual(sc.read_test('player', made_bets(200, 20, 2), self.late)['word'], 'INCONCLUSIVE: NO CHANGE')         # profit, but the counts were not met
        self.assertEqual(sc.read_test('player', [], self.late)['word'], 'INCONCLUSIVE: NO CHANGE')

    def test_only_the_first_300_settled_bets_count(self):
        t = sc.read_test('player', made_bets(400, 20, 2), self.early)
        self.assertEqual((t['settled'], t['bets_counted']), (400, 300))

    def test_300_bets_from_too_few_tournaments_keep_counting_until_the_20th(self):
        bets = made_bets(300, 19, 2) + [dict(b, start_utc='2027-03-15T10:00:00+00:00', p1_id=9000 + i, tour_id=50) for i, b in enumerate(made_bets(5, 1, 2))]
        t = sc.read_test('player', bets, self.early)
        self.assertEqual((t['bets_counted'], t['tournaments'], t['word']), (301, 20, 'READY FOR USER REVIEW'))

    def test_bets_after_the_final_date_are_not_counted(self):
        bets = made_bets(200, 20, 2) + [dict(b, start_utc='2027-08-02T10:00:00+00:00', p1_id=9000 + i) for i, b in enumerate(made_bets(150, 20, 2))]
        t = sc.read_test('player', bets, date(2027, 8, 10))
        self.assertEqual((t['bets_counted'], t['word']), (200, 'INCONCLUSIVE: NO CHANGE'))

    def test_the_completed_only_number_is_shown_beside_the_main_one(self):
        bets = [dict(b, result='6-3 2-1 ret.' if i == 0 else '6-3 6-4') for i, b in enumerate(made_bets(40, 4, 2))]
        t = sc.read_test('player', bets, self.early)
        self.assertEqual((t['settled'], t['paid_before_a_retirement'], t['settled_completed_only']), (40, 1, 39))
        self.assertLess(t['profit_per_bet_completed_only'], t['profit_per_bet'])

    def test_match_test_has_its_own_counts(self):
        bets = [dict(b, test='match') for b in made_bets(150, 12, 2)]
        self.assertEqual(sc.read_test('match', bets, self.early)['word'], 'READY FOR USER REVIEW')
        self.assertEqual(sc.read_test('match', bets[:149], self.early)['word'], 'RUNNING')


    def test_the_ladder_has_the_match_tests_counts_and_is_judged_alone(self):
        bets = [dict(b, test='ladder') for b in made_bets(150, 12, 2)]
        self.assertEqual(sc.read_test('ladder', bets, self.early)['word'], 'READY FOR USER REVIEW')
        self.assertEqual(sc.read_test('ladder', bets[:149], self.early)['word'], 'RUNNING')
        self.assertEqual(sc.read_test('match', bets, self.early)['bets_picked'], 0)
        self.assertEqual(sc.read_test('ladder', [dict(b, test='match') for b in bets], self.late)['word'], 'INCONCLUSIVE: NO CHANGE')


class Safety(unittest.TestCase):
    def test_reads_no_credentials_calls_no_network_sends_no_alert(self):
        source = (S / 'tennis_df_paper_score.py').read_text(encoding='utf-8').lower()
        for word in ('api_key', 'token', 'secret', 'requests', 'urllib', 'http', 'supabase', 'telegram', 'socket'):
            self.assertNotIn(word, source, word)

    def test_the_registered_numbers(self):
        self.assertEqual(sc.RULE, {'ev_min': 0.05, 'ev_max': 0.40, 'odds_min': 1.40, 'odds_max': 6.00})
        self.assertEqual((sc.TESTS['player']['look'], sc.TESTS['player']['verdict'], sc.TESTS['player']['tournaments'], sc.TESTS['match']['verdict'], sc.TESTS['match']['tournaments']), (150, 300, 20, 150, 12))
        self.assertEqual((sc.MAX_FORECAST_AGE, sc.FINAL_DATE, sc.RECORD_START), (timedelta(hours=36), date(2027, 7, 31), date(2027, 1, 1)))
        self.assertEqual((sc.TESTS['player']['row_name'], sc.TESTS['match']['row_name']), ('Player Double Faults', 'Totals (Double Faults)'))
        self.assertEqual(sc.TESTS['ladder'], {'market': 'match_double_faults', 'row_name': 'Match Double Faults', 'look': None, 'verdict': 150, 'tournaments': 12, 'floor': 75})
        self.assertEqual(sorted(sc.TESTS), ['ladder', 'match', 'player'])


if __name__ == '__main__':
    unittest.main()
