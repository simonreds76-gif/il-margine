"""Hull 2-0 Tottenham, 14 Dec 2026: PitchAPI names the penalty taker "Oli McBurnie"; the saved review, the private
feed and the match report say "Oliver McBurnie". Same side, minute and result, so it is the same penalty, but the
weekly check stopped with "Penalty reports disagree"."""
import unittest

from test_penalty_weekly import SavedMatches


class ShortFirstName(SavedMatches):
    def setUp(self):
        super().setUp()
        self.match['shots'][1]['add'] = 4

    def test_a_shortened_first_name_is_the_same_taker(self):
        self.match['players'][0]['name'] = 'A. Taker'
        self.assertEqual(self.audit(), (1, 1, 0, [], []))
        self.match['players'][0]['name'] = 'Al Taker'
        self.row['event_evidence'][0]['taker'] = self.row['actual_taker'] = 'Alan Taker'
        self.save([self.row])
        self.assertEqual(self.audit(), (1, 1, 0, [], []))
        self.assertEqual(self.sources, {'pitchapi': 1})

    def test_another_first_name_is_still_a_different_taker(self):
        self.match['players'][0]['name'] = 'Bob Taker'
        with self.assertRaisesRegex(ValueError, 'reports disagree'):
            self.audit()

    def test_another_minute_is_still_a_different_penalty(self):
        self.match['players'][0]['name'] = 'Al Taker'
        self.row['event_evidence'][0]['taker'] = self.row['actual_taker'] = 'Alan Taker'
        self.save([self.row])
        self.match['shots'][1]['add'] = 2
        with self.assertRaisesRegex(ValueError, 'reports disagree'):
            self.audit()


del SavedMatches

if __name__ == '__main__':
    unittest.main()
