"""Coach of each team per match from the private football feed's stored match data.

Replaces the retired coach source. A feed coach number is linked to a Manager Atlas
identity only when independent evidence agrees; anything else is held for review.
"""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import manager_feed_coaches as feed  # noqa: E402
import manager_atlas_weekly as weekly  # noqa: E402

spec = importlib.util.spec_from_file_location('feed_refresh', ROOT / 'scripts/refresh-manager-atlas.py')
collector = importlib.util.module_from_spec(spec); spec.loader.exec_module(collector)

CLUBS = {'3': {'feedName': 'Aston Villa', 'club': 'Aston Villa'}, '7': {'feedName': 'Sunderland', 'club': 'Sunderland'},
         '18': {'feedName': 'Arsenal', 'club': 'Arsenal'}, '20': {'feedName': 'Everton', 'club': 'Everton'}}


def stored(fid, date, home, away, hg, ag, hc, ac, league=1, status='finished', replaced=None):
    return {'id': fid, 'league_id': league, 'event_date': date + 'T15:00:00+00:00', 'home_team_id': home,
            'away_team_id': away, 'home_team': CLUBS[str(home)]['feedName'], 'away_team': CLUBS[str(away)]['feedName'],
            'status': status, 'home_score': hg, 'away_score': ag, 'home_coach_id': hc, 'away_coach_id': ac,
            'replaced_by': replaced}


def atlas_row(date, home, away, hm, am):
    return {'id': f'a-{date}-{home}', 'date': date, 'league': 'premier-league', 'home': home, 'away': away,
            'hg': 1, 'ag': 0, 'homeManager': hm, 'awayManager': am}


def board(*sides):
    return {'fixtures': [{'home': {'name': club, 'manager': {'id': manager}}, 'away': {'name': 'Elsewhere', 'manager': None}}
                         for club, manager in sides]}


class Evidence(unittest.TestCase):
    def build(self, matches, rows, current, reviewed=None):
        return feed.CoachEvidence(matches, CLUBS, rows, current, reviewed or {})

    def test_overlap_links_a_coach_number_seen_on_a_match_already_in_manager_atlas(self):
        ev = self.build([stored(1, '2026-11-21', 3, 7, 1, 0, 529, 564)],
                        [atlas_row('2026-11-21', 'Aston Villa', 'Sunderland', 'mgr-a', 'mgr-s')], board())
        self.assertEqual(ev.crosswalk, {529: 'mgr-a', 564: 'mgr-s'})

    def test_continuity_links_only_when_both_ends_agree_and_one_coach_number_was_seen(self):
        matches = [stored(2, '2026-11-28', 3, 18, 2, 1, 529, 77), stored(3, '2026-12-05', 20, 3, 0, 0, 88, 529)]
        rows = [atlas_row('2026-11-21', 'Aston Villa', 'Sunderland', 'mgr-a', 'mgr-s')]
        ev = self.build(matches, rows, board(('Aston Villa', 'mgr-a')))
        self.assertEqual(ev.crosswalk.get(529), 'mgr-a')
        self.assertEqual(ev.basis[529], 'club-continuity')
        # Arsenal and Everton have no Manager Atlas history here, so they stay unlinked.
        self.assertNotIn(77, ev.crosswalk); self.assertNotIn(88, ev.crosswalk)

    def test_manager_change_is_not_guessed(self):
        matches = [stored(2, '2026-11-28', 3, 18, 2, 1, 529, 77)]
        rows = [atlas_row('2026-11-21', 'Aston Villa', 'Sunderland', 'mgr-a', 'mgr-s')]
        ev = self.build(matches, rows, board(('Aston Villa', 'mgr-new')))
        self.assertNotIn(529, ev.crosswalk)
        ev = self.build(matches, rows, board(('Aston Villa', 'mgr-a'), ('Aston Villa', 'mgr-interim')))
        self.assertNotIn(529, ev.crosswalk)

    def test_two_coach_numbers_for_one_club_are_not_guessed(self):
        matches = [stored(2, '2026-11-28', 3, 18, 2, 1, 529, 77), stored(3, '2026-12-05', 20, 3, 0, 0, 88, 530)]
        rows = [atlas_row('2026-11-21', 'Aston Villa', 'Sunderland', 'mgr-a', 'mgr-s')]
        ev = self.build(matches, rows, board(('Aston Villa', 'mgr-a')))
        self.assertNotIn(529, ev.crosswalk); self.assertNotIn(530, ev.crosswalk)

    def test_conflicting_evidence_holds_the_coach_number(self):
        matches = [stored(1, '2026-11-21', 3, 7, 1, 0, 529, 564)]
        rows = [atlas_row('2026-11-21', 'Aston Villa', 'Sunderland', 'mgr-a', 'mgr-s')]
        ev = self.build(matches, rows, board(), reviewed={'529': {'managerId': 'mgr-other', 'evidence': 'x', 'reviewedAt': '2026-12-16'}})
        self.assertNotIn(529, ev.crosswalk)
        self.assertIn(529, ev.conflicts)

    def test_one_manager_never_takes_two_coach_numbers(self):
        rows = [atlas_row('2026-11-21', 'Aston Villa', 'Sunderland', 'mgr-a', 'mgr-s'),
                atlas_row('2026-11-22', 'Arsenal', 'Everton', 'mgr-a', 'mgr-e')]
        matches = [stored(1, '2026-11-21', 3, 7, 1, 0, 529, 564), stored(2, '2026-11-22', 18, 20, 1, 0, 777, 88)]
        ev = self.build(matches, rows, board())
        self.assertNotIn(529, ev.crosswalk); self.assertNotIn(777, ev.crosswalk)
        self.assertEqual(ev.crosswalk[564], 'mgr-s')

    def test_reviewed_link_needs_evidence(self):
        with self.assertRaises(ValueError):
            self.build([], [], board(), reviewed={'529': {'managerId': 'mgr-a'}})
        ev = self.build([], [], board(), reviewed={'529': {'managerId': 'mgr-a', 'evidence': 'club report', 'reviewedAt': '2026-12-16'}})
        self.assertEqual(ev.crosswalk, {529: 'mgr-a'})

    def test_managers_for_a_match_are_oriented_home_then_away(self):
        matches = [stored(9, '2026-11-28', 7, 3, 0, 2, 564, 529)]
        ev = self.build(matches, [], board(), reviewed={
            '529': {'managerId': 'mgr-a', 'evidence': 'r', 'reviewedAt': 'd'}, '564': {'managerId': 'mgr-s', 'evidence': 'r', 'reviewedAt': 'd'}})
        ids, match = ev.managers('2026-11-28', 'premier-league', 'Sunderland', 'Aston Villa', 0, 2)
        self.assertEqual(ids, ['mgr-s', 'mgr-a'])
        self.assertEqual(match['id'], 9)

    def test_unknown_coach_number_is_an_identity_hold(self):
        ev = self.build([stored(9, '2026-11-28', 7, 3, 0, 2, 564, 529)], [], board())
        with self.assertRaises(feed.Hold) as held:
            ev.managers('2026-11-28', 'premier-league', 'Sunderland', 'Aston Villa', 0, 2)
        self.assertEqual(held.exception.code, 'identity_review')
        self.assertEqual(held.exception.extra['providerMatchId'], 'feed:9')

    def test_missing_or_conflicting_match_is_held(self):
        ev = self.build([stored(9, '2026-11-28', 7, 3, 0, 2, 564, 529)], [], board())
        with self.assertRaises(feed.Hold) as held:
            ev.managers('2026-11-29', 'premier-league', 'Sunderland', 'Aston Villa', 0, 2)
        self.assertEqual(held.exception.code, 'fixture_not_unique')
        with self.assertRaises(feed.Hold) as held:
            ev.managers('2026-11-28', 'premier-league', 'Sunderland', 'Aston Villa', 1, 2)
        self.assertEqual(held.exception.code, 'fixture_conflict')

    def test_unfinished_replaced_other_leagues_and_unknown_clubs_are_ignored(self):
        matches = [stored(1, '2026-11-28', 7, 3, 0, 2, 564, 529, status='notstarted'),
                   stored(2, '2026-11-28', 7, 3, 0, 2, 564, 529, replaced=5),
                   stored(3, '2026-11-28', 7, 3, 0, 2, 564, 529, league=8),
                   {**stored(4, '2026-11-28', 7, 3, 0, 2, 564, 529), 'home_team_id': 999}]
        self.assertEqual(self.build(matches, [], board()).matches, [])


class StoredFiles(unittest.TestCase):
    def test_reads_current_fixture_records_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '209635/history').mkdir(parents=True)
            (root / '209635/current.json').write_text(json.dumps({'fixture': stored(209635, '2026-11-21', 3, 7, 0, 0, 529, 564)}))
            (root / '209635/history/old.json').write_text(json.dumps({'fixture': {'id': 'old'}}))
            self.assertEqual([f['id'] for f in feed.load_fixtures(root)], [209635])

    def test_empty_folder_is_an_error_not_an_empty_success(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                feed.load_fixtures(Path(folder))


class ClubMap(unittest.TestCase):
    def test_reviewed_feed_clubs_map_one_to_one_onto_atlas_clubs(self):
        clubs = json.loads((ROOT / 'scripts/config/manager-feed-clubs.json').read_text(encoding='utf-8'))
        release = json.loads((ROOT / 'src/data/football-atlas-release.json').read_text(encoding='utf-8'))
        atlas = json.loads((ROOT / 'public' / release['indexUrl'].lstrip('/')).read_text(encoding='utf-8'))
        names = [row['club'] for row in clubs.values()]
        self.assertEqual(len(names), 96)
        self.assertEqual(len(set(names)), len(names))
        self.assertTrue(set(names) <= set(atlas['teams']))


def read(path): return json.loads(path.read_text(encoding='utf-8'))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


class WeeklyRefresh(unittest.TestCase):
    """The real weekly manager step, offline, with stored feed matches instead of the retired source."""

    def tree(self, root):
        manifest = read(ROOT / 'src/data/manager-atlas-release.json')
        write(root / 'src/data/manager-atlas-release.json', manifest)
        write(root / 'public' / manifest['indexUrl'].lstrip('/'), read(ROOT / 'public' / manifest['indexUrl'].lstrip('/')))
        for name in ['manager-atlas-identities.json', 'manager-fotmob-identities.json', 'manager-fixture-reviews.json']:
            write(root / 'scripts/config' / name, read(ROOT / 'scripts/config' / name))
        write(root / 'scripts/config/manager-feed-clubs.json', CLUBS)
        for name in ['config/manager-atlas-activity.json', 'public/manager-atlas/activity.json']:
            write(root / name, read(ROOT / name))
        write(root / 'src/data/football-atlas-release.json', {'indexUrl': '/football-test.json', 'version': 'offline-test'})
        # Deliberately unpriced test-only results; no invented prices.
        write(root / 'public/football-test.json', {'teams': ['Aston Villa', 'Sunderland', 'Arsenal'], 'leagues': ['premier-league'],
              'seasons': ['2026-2027'], 'fixtures': [
                  ['t-overlap', '2027-01-02', 0, 0, 0, 1, 0, 0, None, None, None, None],
                  ['t-new', '2027-01-09', 0, 0, 2, 0, 1, 1, None, None, None, None],
                  ['t-unknown', '2027-01-10', 0, 0, 1, 2, 3, 0, None, None, None, None]]})
        data = weekly.package.unpack(read(root / 'public' / manifest['indexUrl'].lstrip('/')))
        villa, sunderland = 'mgr-0001', 'mgr-0002'
        # The overlap match is already published with its managers.
        data['fixtures'].append({'id': 't-overlap', 'date': '2027-01-02', 'league': 'premier-league', 'season': '2026-2027',
                                 'home': 'Aston Villa', 'away': 'Sunderland', 'hg': 0, 'ag': 0, 'odds': None, 'basis': None,
                                 'homeManager': villa, 'awayManager': sunderland})
        stored_dir = root / 'feed/fixtures'
        for match in [stored(1, '2027-01-02', 3, 7, 0, 0, 529, 564), stored(2, '2027-01-09', 18, 3, 1, 1, 77, 529),
                      stored(3, '2027-01-10', 7, 18, 3, 0, 564, 77)]:
            write(stored_dir / str(match['id']) / 'current.json', {'fixture': match})
        write(root / 'src/data/atlas-fixtures.json', board())
        return data, stored_dir

    def run_weekly(self, root, data, stored_dir):
        real = weekly.package
        package = SimpleNamespace(unpack=lambda payload: data, package=lambda payload: real.package(payload, root))

        def execute(command, **kwargs):
            with patch.object(collector, 'ROOT', root), patch.object(sys, 'argv', command[1:]):
                try:
                    collector.main()
                except SystemExit as exc:
                    if exc.code:
                        raise subprocess.CalledProcessError(exc.code, command)

        def no_network(*args, **kwargs):
            raise AssertionError('the retired coach source must never be called')

        with patch.object(weekly, 'ROOT', root), patch.object(weekly, 'package', package), \
                patch.object(weekly.subprocess, 'run', side_effect=execute), \
                patch.object(collector.requests.Session, 'get', no_network), \
                patch.dict('os.environ', {'MANAGER_FEED_FIXTURES': str(stored_dir)}):
            return weekly.refresh(root / 'state', offline=True)

    def test_feed_coaches_verify_matches_and_hold_unknown_coaches(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data, stored_dir = self.tree(root)
            result = self.run_weekly(root, data, stored_dir)
            report = read(root / 'state/managers/refresh-report.json')
            self.assertEqual(report['failures'], [])
            self.assertTrue(report['fullyAccounted'])
            # Villa (529) linked through the overlap match; Arsenal's 77 has no evidence.
            self.assertEqual(report['verifiedIds'], [])
            self.assertEqual(sorted(p['id'] for p in report['pending']), ['t-new', 't-unknown'])
            self.assertTrue(all(p['code'] == 'identity_review' for p in report['pending']))
            self.assertEqual(report['requests'], 0)
            self.assertFalse(result['changed'])

    def test_reviewed_link_lets_the_weekly_step_add_matches_and_move_through(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data, stored_dir = self.tree(root)
            write(root / 'scripts/config/manager-feed-coaches.json',
                  {'77': {'managerId': 'mgr-0003', 'evidence': 'club report', 'reviewedAt': '2026-12-16'}})
            result = self.run_weekly(root, data, stored_dir)
            report = read(root / 'state/managers/refresh-report.json')
            self.assertEqual(report['failures'], [])
            self.assertEqual(sorted(report['verifiedIds']), ['t-new', 't-unknown'])
            self.assertEqual(report['through'], '2027-01-10')
            self.assertEqual(report['requests'], 0)
            self.assertTrue(result['changed'])
            current = read(root / 'public' / result['manifest']['indexUrl'].lstrip('/'))
            rows = {r[0]: dict(zip(current['columns'], r)) for r in current['rows']}
            self.assertEqual((rows['t-new']['homeManager'], rows['t-new']['awayManager']), ('mgr-0003', 'mgr-0001'))
            self.assertEqual((rows['t-unknown']['homeManager'], rows['t-unknown']['awayManager']), ('mgr-0002', 'mgr-0003'))


if __name__ == '__main__':
    unittest.main()
