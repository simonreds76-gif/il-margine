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


def write(path, rows, delimiter=','):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, rows[0], delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


class HistoryBuild(unittest.TestCase):
    """Runs the real builder: a shifted source row must leave with its published date."""
    def test_the_builder_keeps_the_published_date(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            oncourt = root / 'candidate/oncourt'
            write(oncourt / 'players_atp.csv', [{'id': '11', 'name': 'Adrian Mannarino', 'country': 'FRA'},
                                               {'id': '12', 'name': 'Eliot Spizzirri', 'country': 'USA'}])
            write(oncourt / 'tours_atp.csv', [{'id': '7', 'name': 'ASB Classic - Auckland', 'date': '2026-01-12', 'rank': '2', 'court_id': '1'}])
            write(oncourt / 'games_atp.csv', [{'date': '2026-01-12', 'tour_id': '7', 'winner_id': '12', 'loser_id': '11', 'round_id': '4', 'result': '6-4 6-3'}])
            row = {'match_id': '50', 'date': '2026-01-11 22:35:00', 'tournoi': 'ASB Classic - Auckland', 'categorie': 'Main tour', 'genre': 'atp',
                   'surface': 'dur', 'tour': '4', 'joueur1': 'Adrian Mannarino', 'joueur1_id': '1', 'joueur2': 'Eliot Spizzirri', 'joueur2_id': '2',
                   'cote1_ouverture': '2.3', 'cote2_ouverture': '1.671', 'cote1_cloture': '2.500', 'cote2_cloture': '1.588',
                   'vainqueur_id': '2', 'score': '6-4 6-3'}
            unused = {**row, 'genre': 'wta', 'match_id': '1'}
            for year in (2021, 2025):
                write(root / f'state/source-cache/valuebetennis-{year}.csv', [unused], ';')
            write(root / 'state/source-cache/valuebetennis-2026.csv', [row], ';')
            for year in (2022, 2023, 2024):
                write(root / f'archives/outputs/atp-returns-design-20260919/data/valuebetennis-atp-{year}.csv', [unused])
            write(root / 'archives/outputs/tennis-rebuild-20260909/prices/ml-real-scored-atp.csv', [{'publication_timing_quality': 'none'}])
            (root / 'config.json').write_text(json.dumps({'archives': str(root / 'archives'), 'stateDirectory': str(root / 'state'), 'oncourt': str(root / 'data/oncourt')}))
            (root / 'published.json').write_text(json.dumps(INDEX))
            env = dict(os.environ, RETURN_ATLAS_CONFIG=str(root / 'config.json'), RETURN_ATLAS_CANDIDATE=str(root / 'candidate'),
                       RETURN_ATLAS_AS_OF='2026-12-23', RETURN_ATLAS_PUBLISHED=str(root / 'published.json'))
            done = subprocess.run([sys.executable, str(SCRIPTS / 'return_atlas_history.py')], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])
            data = (root / 'candidate/preview/real-data.mjs').read_text(encoding='utf-8')
            self.assertIn('"id":"vbt-50","date":"2026-01-12"', data)
            self.assertNotIn('"id":"vbt-50","date":"2026-01-11"', data)
            audit = json.loads((root / 'candidate/data/audit.json').read_text(encoding='utf-8'))
            self.assertEqual(audit['publishedDatesKept'], ['vbt-50'])
            self.assertEqual(audit['through'], '2026-01-12')


class Refresh(unittest.TestCase):
    def test_the_publisher_hands_the_published_archive_to_the_builder(self):
        source = (SCRIPTS / 'refresh-return-atlas.py').read_text(encoding='utf-8')
        self.assertIn('RETURN_ATLAS_PUBLISHED=', source)


if __name__ == '__main__':
    unittest.main()
