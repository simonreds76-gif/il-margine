"""The odds source can re-stamp a match one day away; the published date must hold."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from published_dates import PublishedDates

INDEX = {'players': [{'id': 'vbt-1'}, {'id': 'vbt-2'}], 'surfaces': ['outdoor-hard', 'clay'],
         'matches': [['vbt-50', '2026-01-12', 0, 1, 2.5, 1.588, 1, 0, 0]]}
SAME = dict(p1='vbt-1', p2='vbt-2', o1=2.5, o2=1.588, winner='vbt-2', surface='outdoor-hard')


class PublishedDate(unittest.TestCase):
    def setUp(self):
        self.dates = PublishedDates(INDEX)

    def test_a_one_day_shift_keeps_the_published_date(self):
        for day in ('2026-01-11', '2026-01-13'):
            self.assertEqual(self.dates.keep('vbt-50', day, **SAME), '2026-01-12')
        self.assertEqual(self.dates.kept, ['vbt-50', 'vbt-50'])

    def test_an_unchanged_date_is_not_counted(self):
        self.assertEqual(self.dates.keep('vbt-50', '2026-01-12', **SAME), '2026-01-12')
        self.assertEqual(self.dates.kept, [])

    def test_a_bigger_shift_still_reaches_the_safety_check(self):
        self.assertEqual(self.dates.keep('vbt-50', '2026-01-10', **SAME), '2026-01-10')

    def test_any_other_difference_still_reaches_the_safety_check(self):
        for change in ({'o1': 2.6}, {'winner': 'vbt-1'}, {'surface': 'clay'}, {'p1': 'vbt-9'}):
            self.assertEqual(self.dates.keep('vbt-50', '2026-01-11', **{**SAME, **change}), '2026-01-11')

    def test_a_new_match_uses_the_source_date(self):
        self.assertEqual(self.dates.keep('vbt-51', '2026-01-11', **SAME), '2026-01-11')

    def test_no_published_archive_changes_nothing(self):
        self.assertEqual(PublishedDates(None).keep('vbt-50', '2026-01-11', **SAME), '2026-01-11')


CAPTURED = {'players': [{'id': 'vbt-1'}, {'id': 'oc-12'}], 'surfaces': ['outdoor-hard', 'clay'],
            'matches': [['capture-2026-01-12|7|11|12', '2026-01-12', 0, 1, 2.45, 1.6, 1, 0, 0]]}


class PublishedPrice(unittest.TestCase):
    """The source can add odds months later for a match we already published at another recorded price."""
    def setUp(self):
        self.published = PublishedDates(CAPTURED)

    def test_a_player_keeps_the_published_id(self):
        self.assertEqual(self.published.player('vbt-2', '12'), 'oc-12')
        self.assertEqual(self.published.player('vbt-1', '11'), 'vbt-1')
        self.assertEqual(PublishedDates(None).player('vbt-2', '12'), 'vbt-2')

    def test_a_match_published_at_our_own_price_is_held_whichever_player_comes_first(self):
        self.assertTrue(self.published.held('vbt-50', '2026-01-12', 'vbt-1', 'oc-12'))
        self.assertTrue(self.published.held('vbt-50', '2026-01-12', 'oc-12', 'vbt-1'))
        self.assertEqual(len(self.published.prices_kept), 2)

    def test_another_day_or_the_same_source_id_is_not_held(self):
        self.assertFalse(self.published.held('vbt-50', '2026-03-12', 'vbt-1', 'oc-12'))
        self.assertFalse(PublishedDates(INDEX).held('vbt-50', '2026-01-12', 'vbt-1', 'vbt-2'))
        self.assertFalse(PublishedDates(None).held('vbt-50', '2026-01-12', 'vbt-1', 'vbt-2'))


def write(path, rows, delimiter=','):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, rows[0], delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


class HistoryBuild(unittest.TestCase):
    """Runs the real builder on a published archive and a changed source."""
    def build(self, published, day, captures, as_of='2026-12-23', new_season=False):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            oncourt = root / 'candidate/oncourt'
            write(oncourt / 'players_atp.csv', [{'id': '11', 'name': 'Adrian Mannarino', 'country': 'FRA'},
                                               {'id': '12', 'name': 'Eliot Spizzirri', 'country': 'USA'}])
            write(oncourt / 'tours_atp.csv', [{'id': '7', 'name': 'ASB Classic - Auckland', 'date': '2026-01-12', 'rank': '2', 'court_id': '1'}])
            write(oncourt / 'games_atp.csv', [{'date': '2026-01-12', 'tour_id': '7', 'winner_id': '12', 'loser_id': '11', 'round_id': '4', 'result': '6-4 6-3'}])
            row = {'match_id': '50', 'date': day, 'tournoi': 'ASB Classic - Auckland', 'categorie': 'Main tour', 'genre': 'atp',
                   'surface': 'dur', 'tour': '4', 'joueur1': 'Adrian Mannarino', 'joueur1_id': '1', 'joueur2': 'Eliot Spizzirri', 'joueur2_id': '2',
                   'cote1_ouverture': '2.3', 'cote2_ouverture': '1.671', 'cote1_cloture': '2.500', 'cote2_cloture': '1.588',
                   'vainqueur_id': '2', 'score': '6-4 6-3'}
            unused = {**row, 'genre': 'wta', 'match_id': '1'}
            for year in (2021, 2025):
                write(root / f'state/source-cache/valuebetennis-{year}.csv', [unused], ';')
            write(root / 'state/source-cache/valuebetennis-2026.csv', [row], ';')
            if new_season:       # the source has not published this season yet: the publisher leaves a header and no rows
                (root / 'state/source-cache/valuebetennis-2027.csv').write_text(';'.join(row) + '\n', encoding='utf-8')
            for year in (2022, 2023, 2024):
                write(root / f'archives/outputs/atp-returns-design-20260919/data/valuebetennis-atp-{year}.csv', [unused])
            write(root / 'archives/outputs/tennis-rebuild-20260909/prices/ml-real-scored-atp.csv', captures)
            (root / 'config.json').write_text(json.dumps({'archives': str(root / 'archives'), 'stateDirectory': str(root / 'state'), 'oncourt': str(root / 'data/oncourt')}))
            (root / 'published.json').write_text(json.dumps(published))
            env = dict(os.environ, RETURN_ATLAS_CONFIG=str(root / 'config.json'), RETURN_ATLAS_CANDIDATE=str(root / 'candidate'),
                       RETURN_ATLAS_AS_OF=as_of, RETURN_ATLAS_PUBLISHED=str(root / 'published.json'))
            done = subprocess.run([sys.executable, str(SCRIPTS / 'return_atlas_history.py')], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])
            return ((root / 'candidate/preview/real-data.mjs').read_text(encoding='utf-8'),
                    json.loads((root / 'candidate/data/audit.json').read_text(encoding='utf-8')))

    def test_the_builder_keeps_the_published_date(self):
        data, audit = self.build(INDEX, '2026-01-11 22:35:00', [{'publication_timing_quality': 'none'}])
        self.assertIn('"id":"vbt-50","date":"2026-01-12"', data)
        self.assertNotIn('"id":"vbt-50","date":"2026-01-11"', data)
        self.assertEqual(audit['publishedDatesKept'], ['vbt-50'])
        self.assertEqual(audit['through'], '2026-01-12')

    CAPTURE = {'publication_timing_quality': 'verified_prestart', 'publication_at': '2026-01-12T08:00:00Z', 'kickoff_iso': '2026-01-12T10:00:00Z',
               'match_date': '2026-01-12', 'match_key': '2026-01-12|7|11|12', 'ml_odds1': '2.45', 'ml_odds2': '1.6', 'tour_id': '7', 'round_id': '4',
               'player1_id': '11', 'player2_id': '12', 'actual_winner_id': '12', 'result': '6-4 6-3'}

    def test_a_match_published_at_our_captured_price_stays_when_the_source_adds_it_later(self):
        published = {**CAPTURED, 'players': [{'id': 'oc-11'}, {'id': 'oc-12'}]}
        data, audit = self.build(published, '2026-01-12 10:00:00', [self.CAPTURE])
        self.assertIn('"id":"capture-2026-01-12|7|11|12","date":"2026-01-12","p1":"oc-11","p2":"oc-12","o1":2.45,"o2":1.6,"winner":"oc-12"', data)
        self.assertNotIn('"id":"vbt-50"', data)
        self.assertEqual((audit['matches'], audit['publishedPricesKept']), (1, ['vbt-50']))

    def test_a_captured_match_that_was_never_published_still_prefers_the_source(self):
        data, audit = self.build({**CAPTURED, 'matches': []}, '2026-01-12 10:00:00', [self.CAPTURE])
        self.assertIn('"id":"vbt-50"', data)
        self.assertNotIn('"id":"capture-', data)
        self.assertEqual((audit['matches'], audit['publishedPricesKept']), (1, []))

    def test_a_season_the_source_has_not_published_is_left_out(self):
        data, audit = self.build(INDEX, '2026-01-12 10:00:00', [{'publication_timing_quality': 'none'}], as_of='2027-01-01', new_season=True)
        self.assertEqual((audit['years'], audit['matches']), ([2021, 2022, 2023, 2024, 2025, 2026], 1))
        self.assertNotIn('2027', audit['coverage'])
        self.assertIn('"id":"vbt-50"', data)


class Refresh(unittest.TestCase):
    def test_the_publisher_hands_the_published_archive_to_the_builder(self):
        source = (SCRIPTS / 'refresh-return-atlas.py').read_text(encoding='utf-8')
        self.assertIn('RETURN_ATLAS_PUBLISHED=', source)


if __name__ == '__main__':
    unittest.main()
