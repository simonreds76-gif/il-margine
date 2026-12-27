import datetime as dt, json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import club_free_kicks as fk

NOW = dt.datetime(2026, 12, 27, 6, 20, tzinfo=dt.timezone.utc)


def match(i, day, home=10, away=20, league=1):
    return dict(id=i, league_id=league, event_date=f'{day}T15:00:00+00:00', home_team_id=home, away_team_id=away)


def shot(player, home=True, sit='free-kick', kind='miss'):
    return dict(player_id=player, home=home, sit=sit, type=kind)


class Stop(Exception):
    pass


class Feed:
    def __init__(self, docs, stop_after=None):
        self.docs, self.asked, self.stop_after = docs, [], stop_after

    def get(self, path, **q):
        if self.stop_after is not None and len(self.asked) >= self.stop_after:
            raise Stop('allowance')
        self.asked.append(path)
        return self.docs.get(int(path.split('/')[4]))


def stats(i, *shots):
    return dict(event_id=i, shotmap=[shot(99, sit='assisted'), *shots])


CLUBS = {'/penalty-takers/epl/home': 'IMC-1', '/penalty-takers/epl/away': 'IMC-2'}
IDS = {'IMC-1': 10, 'IMC-2': 20}
PEOPLE = {1: ('IMP-1', 'Ann One'), 2: ('IMP-2', 'Bob Two'), 3: ('IMP-3', 'Cat Three')}
SQUADS = {10: {1, 2}, 20: {3}}


def board(saved, lists=None, squads=SQUADS):
    lists = lists if lists is not None else saved
    return fk.board(saved, {k: v for k, v in lists.items()}, CLUBS, IDS, PEOPLE, squads)


class Reading(unittest.TestCase):
    def test_only_direct_free_kicks_are_kept_with_side_and_goal(self):
        got = fk.kicks(stats(5, shot(1), shot(3, home=False, kind='goal'), shot(2, sit='corner'), shot(2, sit='set-piece')), 5)
        self.assertEqual(got, [[1, 'home', 0], [3, 'away', 1]])

    def test_an_answer_for_another_match_or_without_shots_is_not_a_match_with_no_free_kicks(self):
        self.assertIsNone(fk.kicks(stats(6, shot(1)), 5))
        self.assertIsNone(fk.kicks(dict(event_id=5, shotmap=[]), 5))
        self.assertIsNone(fk.kicks(None, 5))

    def test_a_shot_without_a_player_or_side_makes_the_match_wait(self):
        self.assertIsNone(fk.kicks(stats(5, shot(None)), 5))
        self.assertIsNone(fk.kicks(stats(5, dict(player_id=1, sit='free-kick', type='miss')), 5))

    def test_each_match_is_read_once_and_a_fresh_one_waits(self):
        listed = [match(1, '2026-12-20'), match(2, '2026-12-21'), match(3, '2026-12-27')]
        feed, saved = Feed({1: stats(1, shot(1)), 2: stats(2), 3: stats(3)}), {}
        self.assertEqual(fk.read(feed, listed, saved, NOW, Stop), 2)
        self.assertEqual(sorted(saved), ['1', '2'])
        self.assertEqual(saved['1']['kicks'], [[1, 'home', 0]])
        fk.read(feed, listed, saved, NOW, Stop)
        self.assertEqual(len(feed.asked), 2)

    def test_what_was_read_is_kept_when_the_allowance_ends(self):
        saved = {}
        fk.read(Feed({1: stats(1), 2: stats(2)}, stop_after=1), [match(1, '2026-12-20'), match(2, '2026-12-21')], saved, NOW, Stop)
        self.assertEqual(list(saved), ['2'])  # the newest

    def test_a_match_with_no_answer_is_asked_again_next_time(self):
        saved = {}
        fk.read(Feed({}), [match(1, '2026-12-20')], saved, NOW, Stop)
        self.assertEqual(saved, {})


    def test_one_silent_match_is_skipped_and_the_rest_is_read(self):
        class Flaky(Feed):
            def get(self, path, **q):
                if path.split('/')[4] == '2':
                    raise OSError('feed did not answer')
                return super().get(path, **q)
        saved = {}
        listed = [match(1, '2026-12-20'), match(2, '2026-12-21')]
        self.assertEqual(fk.read(Flaky({2: stats(2), 1: stats(1)}), listed, saved, NOW, Stop), 1)
        self.assertEqual(list(saved), ['1'])

    def test_a_feed_that_is_down_is_left_alone_after_six_tries(self):
        class Down(Feed):
            def get(self, path, **q):
                self.asked.append(path)
                raise OSError('feed did not answer')
        feed = Down({})
        fk.read(feed, [match(i, '2026-12-20') for i in range(1, 12)], {}, NOW, Stop)
        self.assertEqual(len(feed.asked), 6)

    def test_a_refused_key_is_a_fault_not_a_silent_match(self):
        class Refused(OSError):
            code = 403

        class Closed(Feed):
            def get(self, path, **q):
                raise Refused()
        with self.assertRaises(Refused):
            fk.read(Closed({}), [match(1, '2026-12-20')], {}, NOW, Stop)


class Board(unittest.TestCase):
    def rows(self, *games):
        out = {}
        for i, (day, *kicks) in enumerate(games, 1):
            out[str(i)] = dict(match(i, day), kicks=list(kicks))
        return out

    def test_players_are_counted_by_id_most_first_with_goals_and_last_date(self):
        saved = self.rows(('2026-12-01', [2, 'home', 0], [1, 'home', 0], [3, 'away', 0]), ('2026-12-08', [1, 'home', 1]))
        club = board(saved)['clubs']['/penalty-takers/epl/home']
        self.assertEqual(club, dict(matches=2, through='2026-12-08', shots=3, takers=[
            dict(id='IMP-1', name='Ann One', shots=2, goals=1, last='2026-12-08'),
            dict(id='IMP-2', name='Bob Two', shots=1, goals=0, last='2026-12-01')]))

    def test_a_player_who_left_is_not_shown_but_his_kicks_stay_in_the_total(self):
        saved = self.rows(('2026-12-01', [2, 'home', 0], [1, 'home', 0]))
        club = board(saved, squads={10: {1}, 20: {3}})['clubs']['/penalty-takers/epl/home']
        self.assertEqual((club['shots'], [t['id'] for t in club['takers']]), (2, ['IMP-1']))

    def test_a_tie_goes_to_the_most_recent_kick(self):
        saved = self.rows(('2026-12-01', [1, 'home', 0]), ('2026-12-08', [2, 'home', 0]))
        self.assertEqual([t['id'] for t in board(saved)['clubs']['/penalty-takers/epl/home']['takers']], ['IMP-2', 'IMP-1'])

    def test_a_club_with_matches_still_missing_is_left_out(self):
        saved = self.rows(('2026-12-01', [1, 'home', 0]))
        lists = dict(saved, **{'8': match(8, '2026-12-05'), '9': match(9, '2026-12-08', away=77)})
        clubs = board(saved, lists)['clubs']
        self.assertNotIn('/penalty-takers/epl/home', clubs)
        self.assertIn('/penalty-takers/epl/away', clubs)

    def test_no_squad_list_or_unknown_player_leaves_the_club_out(self):
        saved = self.rows(('2026-12-01', [1, 'home', 0]))
        self.assertNotIn('/penalty-takers/epl/home', board(saved, squads={20: {3}})['clubs'])
        with self.assertRaises(ValueError):
            fk.board(saved, saved, CLUBS, {'IMC-1': 10}, PEOPLE, SQUADS)

    def test_an_empty_squad_list_falls_back_on_the_player_map(self):
        spells = [dict(ids=dict(feed=1), clubs=[dict(club='IMC-1', to=None)]), dict(ids=dict(feed=2), clubs=[dict(club='IMC-1', to='2026-12-01')])]
        self.assertEqual(fk.squad_of([], spells, 'IMC-1'), {1})
        self.assertEqual(fk.squad_of([dict(id=7)], spells, 'IMC-1'), {7})

    def test_the_file_names_no_source_and_has_no_run_time(self):
        text = json.dumps(board(self.rows(('2026-12-01', [1, 'home', 0]))))
        self.assertEqual(set(json.loads(text)), {'season', 'clubs'})

    def test_a_much_smaller_board_never_replaces_a_full_one(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'x.json'
            full = dict(season='2026/27', clubs={str(i): {} for i in range(96)})
            self.assertTrue(fk.publish(out, full))
            self.assertFalse(fk.publish(out, full))
            with self.assertRaises(ValueError):
                fk.publish(out, dict(season='2026/27', clubs={str(i): {} for i in range(40)}))
            self.assertEqual(len(json.loads(out.read_text())['clubs']), 96)


class Links(unittest.TestCase):
    def test_every_club_page_has_its_own_id(self):
        clubs = json.loads((Path(__file__).resolve().parents[2] / 'config/free-kick-clubs.json').read_text())
        self.assertEqual((len(clubs), len(set(clubs.values()))), (96, 96))
        self.assertTrue(all(k.startswith('/penalty-takers/') and v.startswith('IMC-') for k, v in clubs.items()))


if __name__ == '__main__':
    unittest.main()
