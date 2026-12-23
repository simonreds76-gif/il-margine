"""Opening odds sit beside the published archive and never alter it."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_opening_odds as opening


def index(matches, players=('vbt-1', 'vbt-2', 'oc-9')):
    return {'players': [{'id': p} for p in players], 'matches': matches}


def source(**changes):
    row = {'match_id': '50', 'date': '2025-03-04 10:00:00', 'joueur1_id': '1', 'joueur2_id': '2',
           'cote1_ouverture': '2.10', 'cote2_ouverture': '1.80',
           'cote1_cloture': '1.95', 'cote2_cloture': '1.95'}
    return {**row, **changes}


def match(day='2025-03-04', a=0, b=1, o1=1.95, o2=1.95):
    return ['vbt-50', day, a, b, o1, o2, 0, 0, 0]


class OpeningOdds(unittest.TestCase):
    def test_pairs_the_opening_price_with_the_published_match(self):
        self.assertEqual(opening.join(index([match()]), [source()]), [['vbt-50', 2.1, 1.8]])

    def test_follows_the_published_player_order(self):
        row = source(cote1_cloture='2.4', cote2_cloture='1.6', cote1_ouverture='2.2', cote2_ouverture='1.7')
        self.assertEqual(opening.join(index([match(a=1, b=0, o1=1.6, o2=2.4)]), [row]), [['vbt-50', 1.7, 2.2]])

    def test_skips_a_match_whose_published_price_is_not_the_source_closing_price(self):
        self.assertEqual(opening.join(index([match(o1=1.96)]), [source()]), [])

    def test_skips_the_2021_season_because_its_published_price_is_already_the_opening_one(self):
        row = source(date='2021-03-04 10:00:00')
        self.assertEqual(opening.join(index([match('2021-03-04')]), [row]), [])

    def test_accepts_a_one_day_date_difference_only(self):
        self.assertEqual(len(opening.join(index([match('2025-03-05')]), [source()])), 1)
        self.assertEqual(opening.join(index([match('2025-03-06')]), [source()]), [])

    def test_skips_two_equally_good_source_rows(self):
        self.assertEqual(opening.join(index([match()]), [source(), source(match_id='51')]), [])

    def test_a_player_without_a_source_id_needs_the_other_player_to_match(self):
        self.assertEqual(len(opening.join(index([match(b=2)]), [source()])), 1)
        self.assertEqual(opening.join(index([match(b=2)]), [source(joueur1_id='7')]), [])

    def test_skips_missing_opening_odds_and_flagged_closing_odds(self):
        self.assertEqual(opening.join(index([match()]), [source(cote1_ouverture='')]), [])
        flagged = source(cote1_cloture='1.05', cote2_cloture='11', cote1_ouverture='2', cote2_ouverture='1.9')
        self.assertEqual(opening.join(index([match(o1=1.05, o2=11)]), [flagged]), [])

    def test_a_changed_or_missing_saved_opening_price_stops_the_release(self):
        old = [['a', 2.1, 1.8], ['b', 3, 1.4]]
        opening.validate(old, old + [['c', 2, 1.9]])
        for new in ([['a', 2.1, 1.8]], [['a', 2.2, 1.8], ['b', 3, 1.4]]):
            with self.assertRaises(ValueError):
                opening.validate(old, new)

    def test_reads_only_the_draws_the_atlas_publishes(self):
        keep = {'genre': 'atp', 'categorie': 'Challenger', 'tour': '4', 'id': 'keep'}
        rows = [keep, {**keep, 'genre': 'wta'}, {**keep, 'categorie': 'ITF'}, {**keep, 'tour': '3'}]
        self.assertEqual([r['id'] for r in rows if opening.published_draw(r)], ['keep'])

    def test_writes_versioned_files_and_removes_only_its_own_older_copies(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = opening.write(root, {'atp': [['a', 2.1, 1.8]], 'challenger': [['c', 2, 1.9]]}, '2026-12-23')
            again = opening.write(root, {'atp': [['a', 2.1, 1.8]], 'challenger': [['c', 2, 1.9]]}, '2026-12-24')
            self.assertEqual(first, again)  # nothing new: no new release
            second = opening.write(root, {'atp': [['a', 2.1, 1.8], ['b', 3, 1.4]], 'challenger': [['c', 2, 1.9]]}, '2026-12-24')
            self.assertNotEqual(first['atp']['url'], second['atp']['url'])
            self.assertEqual(first['challenger'], second['challenger'])
            saved = json.loads((root / 'public' / second['atp']['url'][1:]).read_text())
            self.assertEqual(saved, {'schema': 1, 'tour': 'atp', 'matches': [['a', 2.1, 1.8], ['b', 3, 1.4]]})
            self.assertEqual(json.loads((root / opening.POINTER).read_text()), second)
            files = {p.name for p in (root / 'public/return-atlas/opening').iterdir()}
            self.assertEqual(files, {Path(r['url']).name for r in (first['atp'], second['atp'], second['challenger'])})

    def test_saves_tournaments_and_rounds_beside_the_odds(self):
        context = {'atp': {'matches': [['a', 0, 4, 0]]}, 'challenger': {'matches': [['c', 0, 9, 0]]}}
        with tempfile.TemporaryDirectory() as folder:
            tours = {'atp': [['a', 2.1, 1.8]], 'challenger': [['c', 2, 1.9]]}
            root = Path(folder)
            plain = opening.write(root, tours, '2026-12-23')
            first = opening.write(root, tours, '2026-12-23', context)
            self.assertEqual(first['atp'], plain['atp'])
            self.assertEqual(first, opening.write(root, tours, '2026-12-24', context))
            # A PC without the results export keeps the saved tournaments and rounds.
            self.assertEqual(first, opening.write(root, tours, '2026-12-24'))
            saved = json.loads((root / 'public' / first['context']['atp']['url'][1:]).read_text())
            self.assertEqual(saved['matches'], [['a', 0, 4, 0]])


if __name__ == '__main__':
    unittest.main()
