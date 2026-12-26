"""Level, round and tournament for each published match, from the results archive."""
import csv
import json
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas_match_context as context

TOURS = [dict(id='7', name='ASB Classic - Auckland', court_id='1', date='2026-01-12', rank='2'),
         dict(id='8', name='Wimbledon - London', court_id='5', date='2026-06-29', rank='4'),
         dict(id='9', name='Nitto ATP Finals - Turin', court_id='3', date='2026-11-15', rank='3'),
         dict(id='5', name='Biella 2 Challenger', court_id='3', date='2026-02-02', rank='1')]
PLAYERS = [dict(id='11', name='Adrián Mannarino'), dict(id='12', name='Eliot Spizzirri')]


def game(tour, round_id, day, result='6-4 6-3', winner='12', loser='11'):
    return dict(winner_id=winner, loser_id=loser, tour_id=tour, round_id=round_id, result=result, date=day)


def challenger_id(g):
    key = json.dumps([g['tour_id'], g['round_id'], g['winner_id'], g['loser_id'], g['date']], ensure_ascii=False, separators=(',', ':'))
    return 'ch-' + sha256(key.encode()).hexdigest()[:20]


def write(path, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, rows[0])
        writer.writeheader()
        writer.writerows(rows)


class MatchContext(unittest.TestCase):
    def build(self, games, atp=(), challenger=()):
        with tempfile.TemporaryDirectory() as folder:
            native = Path(folder)
            for name, rows in (('tours', TOURS), ('players', PLAYERS), ('games', games)):
                write(native / f'{name}_atp.csv', rows)
            names = {'a': 'Adrian Mannarino', 'b': 'Eliot Spizzirri'}
            families = [dict(familyId='wimbledon', name='Wimbledon - London', aliases=['Wimbledon - London'])]
            return context.build(native, [dict(id=i, date=d, winner=names['b'], loser=names['a'], event=e, score=s) for i, d, e, s in atp],
                                 list(challenger), families)

    def test_an_atp_match_gets_its_level_round_and_tournament(self):
        result = self.build([game('8', '9', '2026-07-07', '6-4 6-4 6-4')], [('vbt-1', '2026-07-07', 'Wimbledon - London', '6-4 6-4 6-4')])['atp']
        self.assertEqual(result['matches'], [['vbt-1', 0, 9, 0]])
        self.assertEqual(result['levels'][0], 'slam')
        self.assertEqual(result['events'], [['wimbledon', 'Wimbledon']])

    def test_a_published_date_one_day_away_still_matches(self):
        atp = [('vbt-1', '2026-01-13', 'ASB Classic - Auckland', '6-4 6-3')]
        self.assertEqual(self.build([game('7', '4', '2026-01-12')], atp)['atp']['matches'][0][2], 4)

    def test_the_atp_finals_are_their_own_level_and_new_tournaments_use_their_own_name(self):
        result = self.build([game('9', '8', '2026-11-16'), game('7', '4', '2026-01-12')],
                            [('vbt-1', '2026-11-16', 'Nitto ATP Finals - Turin', '6-4 6-3'), ('vbt-2', '2026-01-12', 'ASB Classic - Auckland', '6-4 6-3')])['atp']
        self.assertEqual([result['levels'][m[1]] for m in result['matches']], ['finals', 'tour'])
        self.assertEqual(result['events'][1], ['asbclassicauckland', 'Auckland · ASB Classic'])

    def test_a_challenger_match_is_found_by_its_own_fingerprint(self):
        g = game('5', '10', '2026-02-07')
        result = self.build([g], challenger=[challenger_id(g)])['challenger']
        self.assertEqual(result['matches'], [[challenger_id(g)[:13], 0, 10, 0]])
        self.assertEqual((result['levels'], result['events'], result['idLength']), (['challenger'], [['biella', 'Biella']], 13))

    def test_unmatched_or_ambiguous_matches_stop_the_build(self):
        with self.assertRaises(ValueError):
            self.build([game('7', '4', '2026-01-12')], [('vbt-1', '2026-01-20', 'ASB Classic - Auckland', '6-4 6-3')])
        with self.assertRaises(ValueError):
            self.build([game('9', '8', '2026-11-16'), game('9', '9', '2026-11-17')], [('vbt-1', '2026-11-16', 'Nitto ATP Finals - Turin', '6-4 6-3')])
        with self.assertRaises(ValueError):
            self.build([game('7', '4', '2026-01-12')], challenger=['ch-00000000000000000000'])


if __name__ == '__main__':
    unittest.main()
