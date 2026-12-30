"""Recent women's results for the private desk. Made-up players only, no network."""
import csv
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oncourt_women_results as w

DAY = date(2027, 1, 7)
GAME = ('winner_id', 'loser_id', 'tour_id', 'round_id', 'result', 'date')


def table(folder, name, fields, rows):
    with (folder / name).open('w', newline='', encoding='utf-8') as f:
        out = csv.writer(f)
        out.writerow(fields)
        out.writerows(rows)


class WomenResults(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        table(self.dir, 'tours_wta.csv', ('id', 'name', 'court_id', 'date', 'rank', 'country'),
              [(5, 'Brisbane International - Brisbane', 1, '2027-01-04', 2, 'AUS'), (6, 'LP Open - Colina', 1, '2027-01-04', 1, 'CHI'),
               (7, 'W35 Pune', 1, '2027-01-04', 1, 'IND'), (8, 'United Cup - Australia', 1, '2027-01-01', 2, 'AUS'), (9, 'Junior Cup', 1, '2027-01-04', 0, 'AUS')])
        table(self.dir, 'players_wta.csv', ('id', 'name'), [(1, 'Ann One'), (2, 'Bea Two'), (3, 'Cat Three'), (4, 'Unused Four'), (50, 'One A./Two B.'), (51, 'Three C./Four D.')])
        table(self.dir, 'games_wta.csv', GAME,
              [(1, 2, 5, 4, '6-4 7-5', '2027-01-05'), (2, 1, 6, 4, '6-1 6-1', '2027-01-06'), (3, 1, 8, 8, '6-0 6-0', '2027-01-02'),
               (1, 2, 7, 4, '6-4 6-4', '2027-01-05'), (1, 3, 9, 4, '6-4 6-4', '2027-01-05'), (1, 3, 5, 5, '6-4 6-4', '2026-11-01'),
               (50, 51, 5, 4, '6-4 2-6 10-7', '2027-01-05'), (1, 1, 5, 5, '6-4 6-4', '2027-01-05'), (1, 99, 5, 5, '6-4 6-4', '2027-01-05'), (1, 3, 5, 5, '6-4 6-4', '')])
        table(self.dir, 'nonplayed-results_wta.csv', (*GAME, 'date_source', 'status'),
              [(1, 3, 5, 9, 'w/o', '2027-01-07', 'match', 'walkover'), (2, 3, 5, 9, 'bye', '2027-01-07', 'match', 'unresolved')])

    def test_only_recent_tour_matches_of_known_players(self):
        packet = w.build(self.dir, DAY, '2027-01-07T10:05:00+00:00')
        self.assertEqual([(g['tour_id'], g['winner_id'], g['loser_id'], g['round_id'], g['result'], g['date']) for g in packet['games']],
                         [(8, 3, 1, 8, '6-0 6-0', '2027-01-02'), (5, 1, 2, 4, '6-4 7-5', '2027-01-05'), (6, 2, 1, 4, '6-1 6-1', '2027-01-06')])
        self.assertEqual(packet['voids'], [dict(tour_id=5, round_id=9, player1_id=1, player2_id=3, result='w/o', date='2027-01-07')])
        self.assertEqual({t['id'] for t in packet['tours']}, {5, 6, 8})
        self.assertEqual(packet['players'], {'1': 'Ann One', '2': 'Bea Two', '3': 'Cat Three'})
        self.assertEqual((packet['schema'], packet['completed_at']), (1, '2027-01-07T10:05:00+00:00'))

    def test_itf_women_go_to_their_own_file(self):
        packet = w.build(self.dir, DAY, 'x', w.itf)
        self.assertEqual([(t['id'], t['name']) for t in packet['tours']], [(7, 'W35 Pune')])
        self.assertEqual([(g['tour_id'], g['winner_id']) for g in packet['games']], [(7, 1)])

    def test_host_countries_of_the_tournaments_around_today(self):
        table(self.dir, 'tours_atp.csv', ('id', 'name', 'court_id', 'date', 'rank', 'country'),
              [(1, 'M15 Bali 5', 1, '2027-01-04', 0, 'INA'), (2, 'Oeiras Challenger', 1, '2027-01-11', 1, 'POR'), (3, 'Hong Kong Open - Hong Kong', 1, '2027-01-04', 2, 'HKG'),
               (4, 'M25 Later', 1, '2027-02-20', 0, 'ESP'), (5, 'M15 Nowhere', 1, '2027-01-04', 0, ''), (6, 'Junior Event', 1, '2027-01-04', 0, 'ITA')])
        found = w.host_countries(self.dir, DAY, 'x')['tournaments']
        self.assertEqual({(t['tour'], t['name'], t['country']) for t in found},
                         {('ITF Men', 'M15 Bali 5', 'INA'), ('Challenger', 'Oeiras Challenger', 'POR'), ('ATP', 'Hong Kong Open - Hong Kong', 'HKG'),
                          ('WTA', 'Brisbane International - Brisbane', 'AUS'), ('WTA 125', 'LP Open - Colina', 'CHI'), ('ITF Women', 'W35 Pune', 'IND'),
                          ('WTA', 'United Cup - Australia', 'AUS')})

    def test_one_file_that_fails_does_not_hold_back_the_others(self):
        kept = []
        with patch.object(w, 'verified_at', return_value='x'), patch('builtins.print') as said, \
                patch.object(w, 'save', side_effect=lambda packet, base, headers, path: kept.append(path)):
            self.assertFalse(w.publish(self.dir, 'https://example.supabase.co', {}, DAY))  # no men's tournament file here
        self.assertEqual(kept, [w.PATH, w.ITF_PATH])
        self.assertIn('Tournament countries for the desk: not saved', str(said.call_args_list))

    def test_two_different_scores_for_one_match_are_left_out(self):
        with (self.dir / 'games_wta.csv').open('a', encoding='utf-8') as f:
            f.write('2,1,5,4,6-0 6-0,2027-01-05\n')
        self.assertNotIn(5, {g['tour_id'] for g in w.build(self.dir, DAY, 'x')['games']})

    def test_saved_only_in_the_private_store_and_read_back(self):
        packet = w.build(self.dir, DAY, 'x')
        private, public = Mock(status_code=200), Mock(status_code=200)
        private.json.return_value = {'id': w.BUCKET, 'public': False}
        public.json.return_value = {'id': w.BUCKET, 'public': True}
        back = Mock(status_code=200)
        back.json.return_value = packet
        with patch.object(w.requests, 'get', side_effect=[private, back]), patch.object(w.requests, 'post', return_value=Mock(status_code=200)) as post:
            w.save(packet, 'https://example.supabase.co', {'apikey': 'dummy'})
            self.assertTrue(post.call_args.args[0].endswith('/storage/v1/object/' + w.BUCKET + '/' + w.PATH))
            self.assertEqual(post.call_args.kwargs['headers']['x-upsert'], 'true')
        with patch.object(w.requests, 'get', return_value=public), patch.object(w.requests, 'post') as post:
            with self.assertRaises(RuntimeError):
                w.save(packet, 'https://example.supabase.co', {'apikey': 'dummy'})
            post.assert_not_called()

    def test_a_failure_never_stops_the_daily_run_and_prints_no_key(self):
        with patch.object(w, 'verified_at', side_effect=ValueError('extraction_not_verified')), patch('builtins.print') as said:
            self.assertFalse(w.publish(self.dir, 'https://example.supabase.co', {'apikey': 'secret'}))
        self.assertNotIn('secret', str(said.call_args_list))

    def test_the_daily_loader_calls_it_after_the_mens_results(self):
        text = (Path(w.__file__).parent / 'oncourt-load-supabase.py').read_text(encoding='utf-8')
        self.assertLess(text.index('sync_recent_history(DATA_DIR'), text.index('publish_women_results(DATA_DIR'))


if __name__ == '__main__':
    unittest.main()
