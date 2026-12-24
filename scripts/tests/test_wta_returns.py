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
