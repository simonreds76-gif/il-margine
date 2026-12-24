"""Women's returns data build: results, exact ids, void matches, price joins."""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('wta', Path(__file__).parents[1] / 'build_wta_returns.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

PLAYERS = [
    {'id': '10', 'name': 'Aryna Sabalenka', 'country': 'BLR'},
    {'id': '11', 'name': 'Iga Swiatek', 'country': 'POL'},
    {'id': '12', 'name': 'Karolina Pliskova', 'country': 'CZE'},
    {'id': '13', 'name': 'Kristyna Pliskova', 'country': 'CZE'},
    {'id': '14', 'name': 'Coco Gauff', 'country': 'USA'},
    {'id': '20', 'name': 'Aryna Sabalenka/Iga Swiatek', 'country': ''},
]
TOURS = [
    {'id': '1', 'name': 'Miami Open - Miami', 'court_id': '1', 'date': '2024-03-19', 'rank': '3', 'country': 'USA'},
    {'id': '2', 'name': 'Open 35 de Saint-Malo - Saint-Malo', 'court_id': '2', 'date': '2024-04-29', 'rank': '1', 'country': 'FRA'},
    {'id': '3', 'name': 'W35 Monastir', 'court_id': '1', 'date': '2024-03-18', 'rank': '1', 'country': 'TUN'},
    {'id': '4', 'name': 'United Cup - Australia', 'court_id': '1', 'date': '2024-01-01', 'rank': '2', 'country': 'AUS'},
    {'id': '5', 'name': 'Billie Jean King Cup, Finals', 'court_id': '3', 'date': '2024-11-13', 'rank': '5', 'country': 'ESP'},
    {'id': '6', 'name': 'Olympics - Paris', 'court_id': '2', 'date': '2024-07-27', 'rank': '2', 'country': 'FRA'},
    {'id': '7', 'name': 'Wimbledon - London', 'court_id': '5', 'date': '2024-07-01', 'rank': '4', 'country': 'GBR'},
    {'id': '8', 'name': 'WTA Finals - Riyadh', 'court_id': '3', 'date': '2024-11-02', 'rank': '3', 'country': 'KSA'},
]


def game(winner, loser, tour='1', round_id='5', result='6-4 6-4', day='2024-03-22'):
    return {'winner_id': winner, 'loser_id': loser, 'tour_id': tour, 'round_id': round_id, 'result': result, 'date': day}


def archive(mid, p1, p2, winner, score='6-4 6-4', event='Miami Open - Miami', round_id='5', day='2024-03-22 18:00:00',
            close=('1.50', '2.70'), opening=('1.60', '2.45'), genre='wta', category='Masters', ids=None):
    ids = ids or {'Aryna Sabalenka': '900', 'Iga Swiatek': '901', 'Karolina Pliskova': '902', 'Kristyna Pliskova': '903', 'Coco Gauff': '904'}
    return {'match_id': mid, 'date': day, 'tournoi': event, 'categorie': category, 'genre': genre, 'surface': 'dur', 'tour': round_id,
            'joueur1': p1, 'joueur1_id': ids[p1], 'joueur2': p2, 'joueur2_id': ids[p2],
            'cote1_ouverture': opening[0], 'cote2_ouverture': opening[1], 'cote1_cloture': close[0], 'cote2_cloture': close[1],
            'vainqueur_id': ids[winner], 'score': score}


def results(games, as_of='2024-12-31'):
    return m.read_results(games, TOURS, PLAYERS, first_day='2022-01-01', as_of=as_of)


class CompleteTest(unittest.TestCase):
    def test_best_of_three_scores_count(self):
        self.assertTrue(m.complete('6-4 6-4'))
        self.assertTrue(m.complete('6-4 4-6 7-6(5)'))

    def test_retirement_walkover_and_unfinished_are_void(self):
        for score in ['6-2 2-1 ret.', 'w/o', '6-4', '6-4 6-4 6-4', '6-4 4-6', '', '6-4 4-6 [10-8]']:
            self.assertFalse(m.complete(score), score)


class TourKindTest(unittest.TestCase):
    def kinds(self):
        return {t['name']: m.tour_kind(t) for t in TOURS}

    def test_main_tour_and_wta125_are_told_apart(self):
        kinds = self.kinds()
        self.assertEqual(kinds['Miami Open - Miami'], 'main')
        self.assertEqual(kinds['Wimbledon - London'], 'main')
        self.assertEqual(kinds['Open 35 de Saint-Malo - Saint-Malo'], '125')

    def test_itf_team_events_and_olympics_are_out(self):
        kinds = self.kinds()
        for name in ['W35 Monastir', 'United Cup - Australia', 'Billie Jean King Cup, Finals', 'Olympics - Paris']:
            self.assertIsNone(kinds[name], name)

    def test_levels(self):
        level = {t['name']: m.level(t) for t in TOURS}
        self.assertEqual(level['Wimbledon - London'], 'slam')
        self.assertEqual(level['Miami Open - Miami'], 'w1000')
        self.assertEqual(level['WTA Finals - Riyadh'], 'finals')
        self.assertEqual(level['Open 35 de Saint-Malo - Saint-Malo'], '125')


class ResultsTest(unittest.TestCase):
    def test_completed_singles_are_kept(self):
        found = results([game('10', '11')])
        self.assertEqual(len(found.fixtures), 1)
        self.assertEqual(found.counts['main']['2024']['completed'], 1)

    def test_retirement_is_void_and_counted(self):
        found = results([game('10', '11', result='6-2 2-1 ret.')])
        self.assertEqual(len(found.fixtures), 0)
        self.assertEqual(found.counts['main']['2024']['void'], 1)

    def test_doubles_qualifying_and_unknown_players_are_left_out(self):
        found = results([game('20', '20'), game('10', '11', round_id='2'), game('10', '999')])
        self.assertEqual(len(found.fixtures), 0)
        self.assertEqual(found.counts['main']['2024']['unknown_player'], 1)

    def test_itf_and_team_events_never_enter(self):
        found = results([game('10', '11', tour='3'), game('10', '11', tour='4'), game('10', '11', tour='5'), game('10', '11', tour='6')])
        self.assertEqual(len(found.fixtures), 0)

    def test_results_after_the_check_day_are_ignored(self):
        self.assertEqual(len(results([game('10', '11', day='2025-01-05')]).fixtures), 0)

    def test_final_played_marks_the_edition_finished_even_if_retired(self):
        found = results([game('10', '11', round_id='12', result='6-2 2-1 ret.')])
        self.assertTrue(found.editions['1']['finalPlayed'])
        self.assertEqual(found.editions['1']['completed'], 0)


class ArchiveJoinTest(unittest.TestCase):
    def test_exact_fixture_gets_the_oncourt_ids_and_both_prices(self):
        found = results([game('10', '11')])
        prices, rejects = m.join_archive([archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Aryna Sabalenka', score='4-6 4-6')], found)
        key = next(iter(found.fixtures))
        self.assertEqual(prices[key]['close'], {'11': 1.5, '10': 2.7})
        self.assertEqual(prices[key]['open'], {'11': 1.6, '10': 2.45})
        self.assertEqual(sum(rejects.values()), 0)

    def test_mens_rows_are_never_read(self):
        found = results([game('10', '11')])
        prices, _ = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', genre='atp')], found)
        self.assertEqual(prices, {})

    def test_wrong_score_winner_or_round_is_left_out(self):
        found = results([game('10', '11')])
        rows = [archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', score='6-3 6-4'),
                archive('a2', 'Aryna Sabalenka', 'Iga Swiatek', 'Iga Swiatek', score='4-6 4-6'),
                archive('a3', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', round_id='6')]
        prices, rejects = m.join_archive(rows, found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['no_exact_result'], 3)

    def test_price_row_dated_two_days_from_the_result_still_joins(self):
        found = results([game('10', '11')])
        prices, _ = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', day='2024-03-20 11:00:00')], found)
        self.assertEqual(len(prices), 1)

    def test_price_row_from_another_week_does_not_join(self):
        found = results([game('10', '11')])
        prices, rejects = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', day='2024-03-30 11:00:00')], found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['no_exact_result'], 1)

    def test_surface_comes_from_the_results_file_and_a_clash_is_counted(self):
        found = results([game('10', '11')])
        row = archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka') | {'surface': 'terre battue'}
        prices, rejects = m.join_archive([row], found)
        self.assertEqual(len(prices), 1)
        self.assertEqual(rejects['note_surface_label_differs'], 1)

    def long_event(self):
        name = 'Grand Prix De SAR La Princesse Lalla Meryem - Rabat'
        tours = TOURS + [{'id': '30', 'name': name, 'court_id': '1', 'date': '2024-03-19', 'rank': '2', 'country': 'MAR'}]
        return name, tours

    def test_event_name_cut_short_by_the_price_source_joins_its_one_event(self):
        name, tours = self.long_event()
        found = m.read_results([game('10', '11', tour='30')], tours, PLAYERS, first_day='2022-01-01', as_of='2024-12-31')
        cut = name[:m.SOURCE_NAME_LIMIT]
        self.assertEqual(cut, 'Grand Prix De SAR La Princesse Lalla Meryem -')
        prices, rejects = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', event=cut)], found)
        self.assertEqual(len(prices), 1)
        self.assertEqual(rejects['note_event_name_cut_short'], 1)

    def test_cut_name_that_fits_two_events_is_left_out(self):
        name, tours = self.long_event()
        tours = tours + [{'id': '31', 'name': name[:m.SOURCE_NAME_LIMIT] + ' Marrakech', 'court_id': '1', 'date': '2024-03-19', 'rank': '2', 'country': 'MAR'}]
        games = [game('10', '11', tour='30'), game('14', '12', tour='31')]
        found = m.read_results(games, tours, PLAYERS, first_day='2022-01-01', as_of='2024-12-31')
        prices, _ = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', event=name[:m.SOURCE_NAME_LIMIT])], found)
        self.assertEqual(prices, {})

    def test_shorter_name_is_never_matched_as_a_prefix(self):
        found = results([game('10', '11')])
        prices, _ = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', event='Miami Open')], found)
        self.assertEqual(prices, {})

    def test_reviewed_other_name_for_the_same_event_joins(self):
        tours = TOURS + [{'id': '30', 'name': 'Jiangxi Open - Jiujiang', 'court_id': '1', 'date': '2024-03-19', 'rank': '2', 'country': 'CHN'}]
        found = m.read_results([game('10', '11', tour='30')], tours, PLAYERS, first_day='2022-01-01', as_of='2024-12-31')
        row = archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', event='Jiangxi Open - Nanchang')
        self.assertEqual(m.join_archive([row], found)[0], {})
        prices, _ = m.join_archive([row], found, {'Jiangxi Open - Nanchang': ['Jiangxi Open - Jiujiang']})
        self.assertEqual(len(prices), 1)

    def test_qualifying_rows_are_out(self):
        found = results([game('10', '11')])
        prices, rejects = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', round_id='3')], found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['qualifying'], 1)

    def test_two_price_rows_for_one_fixture_are_both_left_out(self):
        found = results([game('10', '11')])
        rows = [archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka'), archive('a2', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka')]
        prices, rejects = m.join_archive(rows, found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['duplicate_fixture'], 2)

    def test_one_source_id_on_two_players_leaves_both_matches_out(self):
        found = results([game('10', '11'), game('14', '12', day='2024-03-23')])
        ids = {'Aryna Sabalenka': '900', 'Iga Swiatek': '901', 'Coco Gauff': '900', 'Karolina Pliskova': '902'}
        rows = [archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', ids=ids),
                archive('a2', 'Coco Gauff', 'Karolina Pliskova', 'Coco Gauff', day='2024-03-23 12:00:00', ids=ids)]
        prices, rejects = m.join_archive(rows, found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['unclear_player'], 2)

    def test_missing_closing_price_keeps_the_match_unpriced(self):
        found = results([game('10', '11')])
        prices, rejects = m.join_archive([archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', close=('', ''))], found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['no_closing_price'], 1)

    def test_large_late_move_to_a_near_certain_price_is_held_out(self):
        found = results([game('10', '11')])
        row = archive('a1', 'Aryna Sabalenka', 'Iga Swiatek', 'Aryna Sabalenka', opening=('1.90', '1.90'), close=('1.02', '15.0'))
        prices, rejects = m.join_archive([row], found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['suspect_closing_price'], 1)


def sheet(winner, loser, sets, b365=(1.5, 2.6), ps=(1.52, 2.7), day='2024-03-22', comment='Completed'):
    row = {'Date': day, 'Winner': winner, 'Loser': loser, 'Comment': comment, 'B365W': b365[0], 'B365L': b365[1], 'PSW': ps[0], 'PSL': ps[1]}
    for i, (a, b) in enumerate(sets, 1):
        row[f'W{i}'], row[f'L{i}'] = a, b
    return row


class WorkbookJoinTest(unittest.TestCase):
    def test_short_name_joins_to_one_fixture_with_the_same_score(self):
        found = results([game('10', '11')])
        prices, rejects = m.join_workbook([sheet('Sabalenka A.', 'Swiatek I.', [(6, 4), (6, 4)])], found)
        key = next(iter(found.fixtures))
        self.assertEqual(prices[key]['bet365'], {'10': 1.5, '11': 2.6})
        self.assertEqual(prices[key]['pinnacle'], {'10': 1.52, '11': 2.7})
        self.assertEqual(sum(rejects.values()), 0)

    def test_two_players_who_fit_the_short_name_are_never_guessed(self):
        found = results([game('12', '10', result='6-4 6-4'), game('13', '10', result='6-4 6-4', tour='7', day='2024-03-22')])
        prices, rejects = m.join_workbook([sheet('Pliskova K.', 'Sabalenka A.', [(6, 4), (6, 4)])], found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['unclear_fixture'], 1)

    def test_different_score_or_retired_row_is_left_out(self):
        found = results([game('10', '11')])
        rows = [sheet('Sabalenka A.', 'Swiatek I.', [(6, 3), (6, 4)]), sheet('Sabalenka A.', 'Swiatek I.', [(6, 4), (6, 4)], comment='Retired')]
        prices, rejects = m.join_workbook(rows, found)
        self.assertEqual(prices, {})
        self.assertEqual(rejects['score_differs'], 1)
        self.assertEqual(rejects['not_completed'], 1)

    def test_missing_bet365_price_still_keeps_the_pinnacle_one(self):
        found = results([game('10', '11')])
        prices, _ = m.join_workbook([sheet('Sabalenka A.', 'Swiatek I.', [(6, 4), (6, 4)], b365=(None, None))], found)
        key = next(iter(found.fixtures))
        self.assertNotIn('bet365', prices[key])
        self.assertIn('pinnacle', prices[key])


def recording(home='Iga Swiatek', away='Aryna Sabalenka', prices=(1.44, 2.75), captured='2024-03-22T08:15:00+00:00',
              kickoff='2024-03-22T18:00:00Z', event='e1', league='WTA Miami', book='Bet365', market='ML', suspended=''):
    base = {'captured_at': captured, 'bookmaker': book, 'event_id': event, 'league': league, 'tour': 'WTA', 'kickoff_utc': kickoff,
            'home': home, 'away': away, 'market': market, 'suspended': suspended}
    return [{**base, 'side': name, 'price': str(price)} for name, price in zip((home, away), prices)]


class RecordingJoinTest(unittest.TestCase):
    """Our own Bet365 recordings: the last price saved before the match, one exact result each."""

    def join(self, *rows, games=None):
        self.found = results(games or [game('11', '10')])
        return m.join_recordings([r for part in rows for r in part], self.found)

    def only(self, prices):
        self.assertEqual(len(prices), 1)
        return next(iter(prices.values()))

    def test_the_last_recording_before_the_start_is_used(self):
        prices, rejects = self.join(recording(prices=(1.5, 2.6), captured='2024-03-21T20:15:00+00:00'),
                                    recording(prices=(1.44, 2.75), captured='2024-03-22T14:15:00+00:00'),
                                    recording(prices=(1.47, 2.7), captured='2024-03-22T08:15:00+00:00'))
        self.assertEqual(self.only(prices), {'11': 1.44, '10': 2.75})
        self.assertEqual(sum(rejects.values()), 0)

    def test_prices_follow_the_player_not_the_side_of_the_board(self):
        prices, _ = self.join(recording(home='Aryna Sabalenka', away='Iga Swiatek', prices=(2.75, 1.44)))
        self.assertEqual(self.only(prices), {'11': 1.44, '10': 2.75})

    def test_a_price_saved_after_the_listed_start_is_never_used(self):
        self.assertEqual(self.join(recording(captured='2024-03-22T18:00:00+00:00'))[0], {})

    def test_a_price_saved_after_an_earlier_listed_start_is_not_used(self):
        # A match that began, stopped for rain and is listed again for later must not lend its half-played price.
        prices, _ = self.join(recording(prices=(1.5, 2.6), captured='2024-03-22T08:15:00+00:00', kickoff='2024-03-22T13:00:00Z'),
                              recording(prices=(1.05, 9.0), captured='2024-03-22T20:15:00+00:00', kickoff='2024-03-23T13:00:00Z'))
        self.assertEqual(self.only(prices), {'11': 1.5, '10': 2.6})

    def test_a_price_older_than_a_day_is_left_out(self):
        prices, rejects = self.join(recording(captured='2024-03-20T14:15:00+00:00'))
        self.assertEqual((prices, rejects['recorded_too_early']), ({}, 1))

    def test_only_bet365_match_winner_prices_count(self):
        for part in (recording(book='Paddy Power'), recording(market='total'), recording(suspended='True'), recording(suspended='true')):
            self.assertEqual(self.join(part)[0], {})

    def test_one_side_or_an_impossible_pair_is_left_out(self):
        self.assertEqual(self.join(recording()[:1])[0], {})
        self.assertEqual(self.join(recording(prices=(1.05, 1.05)))[0], {})
        self.assertEqual(self.join(recording(prices=(2.4, 2.4)))[0], {})
        self.assertEqual(self.join(recording(), recording(prices=(1.4, 2.9)))[0], {})  # two answers in one recording

    def test_both_names_must_be_exact(self):
        self.assertEqual(self.join(recording(home='I Swiatek'))[1]['no_fixture'], 1)
        self.assertEqual(self.join(recording(home='Swiatek Iga', away='Aryna SABALENKA'))[1]['no_fixture'], 0)

    def test_the_result_may_carry_the_day_before_or_after_but_no_further(self):
        self.assertEqual(len(self.join(recording(captured='2024-03-23T08:15:00+00:00', kickoff='2024-03-23T01:00:00Z'))[0]), 0)
        self.assertEqual(len(self.join(recording(captured='2024-03-22T20:15:00+00:00', kickoff='2024-03-23T01:00:00Z'))[0]), 1)
        self.assertEqual(len(self.join(recording(captured='2024-03-24T08:15:00+00:00', kickoff='2024-03-24T18:00:00Z'))[0]), 0)

    def test_two_listings_for_one_result_are_not_guessed(self):
        prices, rejects = self.join(recording(), recording(event='e2', prices=(1.6, 2.3)))
        self.assertEqual((prices, rejects['duplicate_fixture']), ({}, 2))

    def test_players_who_also_met_in_qualifying_that_week_are_left_out(self):
        games = [game('11', '10'), game('10', '11', round_id='3', day='2024-03-21')]
        prices, rejects = self.join(recording(), games=games)
        self.assertEqual((prices, rejects['also_met_in_qualifying']), ({}, 1))

    def test_wta_125_results_take_no_bet365_price(self):
        self.assertEqual(self.join(recording(), games=[game('11', '10', tour='2')])[0], {})


def built(games, rows=(), sheets=(), as_of='2024-12-31'):
    found = results(games, as_of)
    closing, _ = m.join_archive(list(rows), found)
    book, _ = m.join_workbook(list(sheets), found)
    return m.build_index('main', found, closing, book, PLAYERS, as_of)


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.index = built([game('11', '10', result='6-4 6-4'), game('14', '12', day='2024-03-23')],
                           rows=[archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek')],
                           sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])])

    def test_public_ids_are_womens_only(self):
        self.assertTrue(all(p['id'].startswith('wta-') for p in self.index['players']))
        self.assertEqual({p['id'] for p in self.index['players']}, {'wta-10', 'wta-11'})

    def test_first_player_is_the_lower_id_and_prices_follow_her(self):
        row = self.index['matches'][0]
        players = self.index['players']
        self.assertEqual([players[row[2]]['id'], players[row[3]]['id']], ['wta-10', 'wta-11'])
        self.assertEqual(row[4], 1)  # the second player, Swiatek, won
        self.assertEqual(row[8:10], [2.7, 1.5])  # Pinnacle close: Sabalenka 2.70, Swiatek 1.50
        self.assertEqual(row[12:14], [2.6, 1.5])  # Bet365 close

    def test_unpriced_match_is_counted_but_not_listed(self):
        self.assertEqual(len(self.index['matches']), 1)
        cover = self.index['metadata']['coverage']['2024']
        self.assertEqual(cover['completed'], 2)
        self.assertEqual(cover['pinnacle'], 1)
        self.assertEqual(cover['bet365'], 1)

    def test_every_book_says_what_kind_of_price_and_which_dates(self):
        for book in self.index['metadata']['books'].values():
            self.assertTrue(book['label'] and book['kind'] and book['source'])
            self.assertEqual((book['first'], book['last']), ('2024-03-22', '2024-03-22'))

    def test_workbook_pinnacle_only_fills_a_gap_and_is_labelled_apart(self):
        index = built([game('11', '10', result='6-4 6-4')], sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])])
        row = index['matches'][0]
        self.assertEqual(row[8:10], [2.7, 1.52])
        self.assertEqual(index['sources'][row[14]], 'Pinnacle archived price (Tennis-Data, no clock time)')
        self.assertIn('Tennis-Data', index['metadata']['books']['pinnacle']['source'])
        self.assertEqual(self.index['metadata']['books']['pinnacle']['source'], 'Valuebetennis')

    def test_edition_counts_add_up(self):
        edition = self.index['editions'][0]
        self.assertEqual(edition['completed'], 2)
        self.assertEqual(edition['id'], '1')


def flat(index):
    return m.published_matches(index)


class PublishedHistoryTest(unittest.TestCase):
    """A daily run may add matches. It may not quietly rewrite a price or a result that is already public."""
    GAMES = [game('11', '10', result='6-4 6-4'), game('14', '12', day='2024-03-23')]

    def first(self):
        return built(self.GAMES, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)], b365=(None, None))])

    def again(self, previous, games=None, rows=(), sheets=(), **extra):
        found = results(games or self.GAMES)
        closing, _ = m.join_archive(list(rows), found)
        book, _ = m.join_workbook(list(sheets), found)
        return m.build_index('main', found, closing, book, PLAYERS, '2024-12-31', published=flat(previous), **extra)

    def test_match_id_does_not_change_when_the_results_file_moves_the_date(self):
        moved = [game('11', '10', result='6-4 6-4', day='2024-03-23'), self.GAMES[1]]
        index = self.again(self.first(), games=moved, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)], day='2024-03-23')])
        self.assertEqual(index['matches'][0][0], self.first()['matches'][0][0])
        self.assertEqual(index['matches'][0][1], '2024-03-23')

    def test_a_public_price_is_kept_when_the_source_later_differs(self):
        later = self.again(self.first(), rows=[archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek', close=('1.40', '3.10'))])
        row = later['matches'][0]
        self.assertEqual(row[8:10], [2.7, 1.52])
        self.assertEqual(later['sources'][row[14]], 'Pinnacle archived price (Tennis-Data, no clock time)')
        self.assertEqual(later['run']['heldForReview'], 1)

    def test_a_public_price_the_source_file_cannot_match_today_is_not_a_changed_price(self):
        # The PC keeps older copies of past seasons where some final scores were still unfinished ("6-3 5-4").
        closing = [archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek')]
        first = built(self.GAMES, rows=closing, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])])
        unfinished = [archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek', score='6-4 5-4')]
        for sheets in ([], [sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])]):
            later = self.again(first, rows=unfinished, sheets=sheets)
            self.assertEqual(later['matches'], first['matches'])
            self.assertEqual((later['run']['heldForReview'], later['run']['notFoundAtSource']), (0, 1))

    def test_an_unchanged_price_is_neither_held_nor_missing(self):
        sheets = [sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])]
        first = built(self.GAMES, sheets=sheets)
        self.assertEqual([self.again(first, sheets=sheets)['run'][k] for k in ('heldForReview', 'notFoundAtSource')], [0, 0])

    def test_a_changed_bet365_price_is_held(self):
        first = built(self.GAMES, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])])
        later = self.again(first, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)], b365=(3.0, 1.4))])
        self.assertEqual(later['matches'], first['matches'])
        self.assertEqual(later['run']['heldForReview'], 1)

    RECORDED = {'11': 1.44, '10': 2.75}

    def key(self):
        return next(k for k, f in results(self.GAMES).fixtures.items() if f['winner'] == '11')

    def test_a_recorded_price_says_so_and_the_older_rows_do_not_change(self):
        plain = built(self.GAMES, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])])
        self.assertEqual(self.again(plain, recorded={})['matches'], plain['matches'])
        self.assertEqual(len(plain['matches'][0]), 15)
        index = self.again(self.first(), recorded={self.key(): self.RECORDED})
        self.assertEqual(index['matches'][0][12:], [2.75, 1.44, 1, 1])
        note = index['metadata']['books']['bet365']
        self.assertIn('last odds we recorded before the match', note['kind'])
        self.assertIn('our own recordings', note['source'])

    def test_both_kinds_of_bet365_price_are_dated_in_the_note(self):
        games = [*self.GAMES[:1], game('14', '12', day='2024-04-02')]
        key = next(k for k, f in results(games).fixtures.items() if f['winner'] == '14')
        index = self.again(self.first(), games=games, sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])], recorded={key: {'14': 1.3, '12': 3.5}})
        kind = index['metadata']['books']['bet365']['kind']
        self.assertIn('To 22 March 2024', kind)
        self.assertIn('From 2 April 2024', kind)

    def test_a_saved_file_price_comes_before_a_recorded_one(self):
        index = self.again(self.first(), sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])], recorded={self.key(): self.RECORDED})
        self.assertEqual(index['matches'][0][12:], [2.6, 1.5, 1])

    def test_a_published_recorded_price_is_kept(self):
        first = self.again(self.first(), recorded={self.key(): self.RECORDED})
        same = self.again(first, recorded={self.key(): self.RECORDED})
        gone = self.again(first)
        other = self.again(first, recorded={self.key(): {'11': 1.5, '10': 2.6}})
        for later in (same, gone, other):
            self.assertEqual(later['matches'], first['matches'])
        self.assertEqual([x['run']['heldForReview'] for x in (same, gone, other)], [0, 0, 1])

    def test_a_price_that_was_missing_can_be_added(self):
        later = self.again(self.first(), sheets=[sheet('Swiatek I.', 'Sabalenka A.', [(6, 4), (6, 4)])])
        self.assertEqual(later['matches'][0][12:14], [2.6, 1.5])
        self.assertEqual(later['run']['heldForReview'], 0)

    def test_new_match_is_added_and_counted(self):
        later = self.again(self.first(), rows=[archive('a2', 'Coco Gauff', 'Karolina Pliskova', 'Coco Gauff', day='2024-03-23 12:00:00')])
        self.assertEqual(len(later['matches']), 2)
        self.assertEqual(later['run']['newMatches'], 1)

    def test_a_public_match_that_left_the_results_file_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, 'no longer'):
            self.again(self.first(), games=[self.GAMES[1]])

    def test_a_changed_winner_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, 'winner'):
            self.again(self.first(), games=[game('10', '11', result='6-4 6-4'), self.GAMES[1]])

    def test_a_large_backfill_stops_the_run_until_reviewed(self):
        rows = [archive('a2', 'Coco Gauff', 'Karolina Pliskova', 'Coco Gauff', day='2024-03-23 12:00:00')]
        with self.assertRaisesRegex(ValueError, 'review'):
            self.again(self.first(), rows=rows, new_limit=0)

    def test_the_check_day_is_not_inside_the_data_file(self):
        self.assertNotIn('checkedAt', self.first()['metadata'])


class ReleaseTest(unittest.TestCase):
    """The whole build on small files: what the daily run writes, and what it refuses."""

    def setUp(self):
        import csv, hashlib, json, tempfile
        self.root = Path(tempfile.mkdtemp())
        self.oncourt, self.archive, self.site = self.root / 'oncourt', self.root / 'archive', self.root / 'site'
        for folder in (self.oncourt, self.archive, self.site):
            folder.mkdir()
        self.games = [game('11', '10', result='6-4 6-4')]
        self.rows = [archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek')]
        self.write()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root)

    def table(self, path, rows, delimiter=','):
        import csv
        with path.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]), delimiter=delimiter)
            writer.writeheader()
            writer.writerows(rows)

    def write(self, verified=True):
        import hashlib, json
        self.table(self.oncourt / 'games_wta.csv', self.games)
        self.table(self.oncourt / 'tours_wta.csv', TOURS)
        self.table(self.oncourt / 'players_wta.csv', PLAYERS)
        self.table(self.archive / '2024.csv', self.rows, ';')
        names = ('games_wta.csv', 'tours_wta.csv', 'players_wta.csv')
        receipt = {'state': 'VERIFIED' if verified else 'EXTRACTING', 'completed_at': '2024-12-30T10:07:00+00:00',
                   'exports': {name: {'sha256': hashlib.sha256((self.oncourt / name).read_bytes()).hexdigest()} for name in names}}
        (self.oncourt / 'extraction-status.json').write_text(json.dumps(receipt), encoding='utf-8')

    def run_build(self, as_of='2024-12-30', **extra):
        return m.build_release(self.oncourt, [self.archive / '2024.csv'], [], self.site, as_of, **extra)

    def pointer(self):
        import json
        return json.loads((self.site / 'src/data/wta-atlas-release.json').read_text(encoding='utf-8'))

    def test_first_run_writes_the_pointer_and_one_file_per_tour(self):
        report = self.run_build()
        pointer = self.pointer()
        self.assertEqual(pointer['checkedAt'], '2024-12-30')
        self.assertRegex(pointer['version'], r'^\d{8}-[a-f0-9]{12}$')
        for kind in ('main', '125'):
            self.assertTrue((self.site / 'public' / pointer['tours'][kind]['indexUrl'].lstrip('/')).is_file())
        self.assertTrue(report['changed'])

    def test_next_day_with_nothing_new_keeps_the_version_and_moves_only_the_check_day(self):
        first = self.run_build()
        second = self.run_build(as_of='2024-12-31')
        self.assertEqual(first['version'], second['version'])
        self.assertFalse(second['changed'])
        self.assertEqual(self.pointer()['checkedAt'], '2024-12-31')
        self.assertEqual(len(list((self.site / 'public/return-atlas/wta/data').iterdir())), 1)

    def test_new_match_gives_a_new_version_and_leaves_the_old_folder_for_the_publisher(self):
        first = self.run_build()
        self.games.append(game('14', '12', day='2024-03-23'))
        self.rows.append(archive('a2', 'Coco Gauff', 'Karolina Pliskova', 'Coco Gauff', day='2024-03-23 12:00:00'))
        self.write()
        second = self.run_build(as_of='2024-12-31')
        self.assertNotEqual(first['version'], second['version'])
        self.assertEqual((second['previousVersion'], second['newMatches']), (first['version'], 1))
        self.assertEqual(len(list((self.site / 'public/return-atlas/wta/data').iterdir())), 2)

    def test_published_price_survives_a_later_change_at_the_source(self):
        self.run_build()
        self.rows[0] = archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek', close=('1.40', '3.10'))
        self.write()
        report = self.run_build(as_of='2024-12-31')
        self.assertEqual(report['heldForReview'], 1)
        self.assertFalse(report['changed'])

    def test_rebuild_is_the_reviewed_way_to_take_the_new_price(self):
        self.run_build()
        self.rows[0] = archive('a1', 'Iga Swiatek', 'Aryna Sabalenka', 'Iga Swiatek', close=('1.40', '3.10'))
        self.write()
        self.assertTrue(self.run_build(as_of='2024-12-31', rebuild=True)['changed'])

    def test_unverified_or_altered_results_stop_the_run(self):
        self.write(verified=False)
        with self.assertRaisesRegex(ValueError, 'not verified'):
            self.run_build()
        self.write()
        (self.oncourt / 'games_wta.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            self.run_build()

    def test_mens_file_is_refused(self):
        mens = self.archive / 'atp-2024.csv'
        mens.write_text((self.archive / '2024.csv').read_text(encoding='utf-8'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'refused'):
            m.build_release(self.oncourt, [mens], [], self.site, '2024-12-30')


class SeasonTest(unittest.TestCase):
    def test_event_that_starts_in_late_december_belongs_to_the_season_it_ends_in(self):
        tours = TOURS + [{'id': '9', 'name': 'Brisbane International - Brisbane', 'court_id': '1', 'date': '2024-12-29', 'rank': '2', 'country': 'AUS'}]
        games = [game('10', '11', tour='9', day='2024-12-30'), game('10', '14', tour='9', round_id='12', day='2025-01-05')]
        found = m.read_results(games, tours, PLAYERS, first_day='2022-01-01', as_of='2025-12-31')
        index = m.build_index('main', found, {}, {}, PLAYERS, '2025-12-31')
        self.assertEqual(index['editions'][0]['year'], 2025)

    def test_reviewed_name_group_gives_two_names_one_family(self):
        tours = TOURS + [{'id': '9', 'name': 'Cincinnati Open - Cincinnati', 'court_id': '1', 'date': '2025-08-07', 'rank': '3', 'country': 'USA'},
                         {'id': '10', 'name': 'Western & Southern Open - Cincinnati', 'court_id': '1', 'date': '2024-08-13', 'rank': '3', 'country': 'USA'}]
        games = [game('10', '11', tour='9', day='2025-08-09'), game('10', '11', tour='10', day='2024-08-15')]
        found = m.read_results(games, tours, PLAYERS, first_day='2022-01-01', as_of='2025-12-31')
        families = {name: ('cincinnati', 'Cincinnati') for name in ('Cincinnati Open - Cincinnati', 'Western & Southern Open - Cincinnati')}
        index = m.build_index('main', found, {}, {}, PLAYERS, '2025-12-31', families)
        self.assertEqual({e['family'] for e in index['editions']}, {'cincinnati--outdoor-hard'})
        self.assertEqual({e['name'] for e in index['editions']}, {'Cincinnati'})


class PublicTextTest(unittest.TestCase):
    def test_banned_names_fail_the_build(self):
        import hashlib
        banned = {hashlib.sha256(b'hiddenname').hexdigest()}
        with self.assertRaises(ValueError):
            m.check_public_text('results checked with HiddenName.', banned)
        m.check_public_text('Pinnacle closing price', banned)
        self.assertTrue(m.BANNED)
        m.check_public_text('Pinnacle closing price')


if __name__ == '__main__':
    unittest.main()
