"""Calendar-aware props history freshness (ATP/WTA off-season).

The 14-day limit is unchanged. A gap longer than 14 days is accepted only
when the OnCourt calendar shows no qualifying main-tour matches in it.
"""
import csv
from datetime import date
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import tennis_props_calendar as C
import tennis_props_current_history as H

AS_OF = date(2026, 12, 8)
LATEST = '2026-11-22'  # last ATP Finals result, 16 days before AS_OF


def write(path, rows, fields):
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader();writer.writerows(rows)


TOUR_FIELDS = ['id', 'name', 'court_id', 'date', 'rank', 'country']
GAME_FIELDS = ['winner_id', 'loser_id', 'tour_id', 'round_id', 'date', 'result']
TODAY_FIELDS = ['tour_id', 'date', 'player1_id', 'player2_id', 'round_id', 'draw', 'result', 'complete', 'live', 'time']


def offseason_source(root, extra_tours=(), extra_games=(), extra_today=()):
    """December 2026 as OnCourt exported it: Finals done, only Challengers,
    team events and a short-set exhibition-format event before January."""
    source = root / 'data/oncourt';source.mkdir(parents=True)
    tours = [
        dict(id='1', name='Nitto ATP Finals - Turin', court_id='1', date='2026-11-16', rank='3', country='ITA'),
        dict(id='2', name='Davis Cup, World Group, F, ITA-ESP 2-1', court_id='1', date='2026-11-23', rank='5', country=''),
        dict(id='3', name='Rio De Janeiro Challenger', court_id='2', date='2026-12-07', rank='1', country='BRA'),
        dict(id='4', name='Next Gen ATP Finals - Reggio Calabria', court_id='1', date='2026-12-07', rank='2', country='ITA'),
        dict(id='5', name='Brisbane International - Brisbane', court_id='1', date='2027-01-04', rank='2', country='AUS'),
        *extra_tours]
    games = [
        dict(winner_id='a', loser_id='b', tour_id='1', round_id='12', date='2026-11-22', result='6-3 6-4'),
        dict(winner_id='a', loser_id='b', tour_id='2', round_id='4', date='2026-11-26', result='6-3 6-4'),
        dict(winner_id='a', loser_id='b', tour_id='3', round_id='4', date='2026-12-05', result='6-3 6-4'),
        *extra_games]
    today = [
        dict(tour_id='3', date='2026-12-09', player1_id='a', player2_id='b', round_id='4', draw='1'),
        dict(tour_id='4', date='2026-12-09', player1_id='c', player2_id='d', round_id='4', draw='1'),
        dict(tour_id='4', date='', player1_id='e', player2_id='f', round_id='4', draw='2'),
        *extra_today]
    for tour in ('atp', 'wta'):
        write(source / f'tours_{tour}.csv', tours, TOUR_FIELDS)
        write(source / f'games_{tour}.csv', games, GAME_FIELDS)
        write(source / f'today_{tour}.csv', today, TODAY_FIELDS)
    return source


def audit(latest=LATEST):
    return {tour: dict(overlap_matches=150, latest_appended=latest,
        parity={f: dict(n=150, exact=150) for f in ('w_ace', 'l_ace', 'w_df', 'l_df')})
        for tour in ('atp', 'wta')}


class OffSeasonGapTests(unittest.TestCase):
    def test_offseason_gap_passes_without_alert(self):
        with tempfile.TemporaryDirectory() as temp:
            source = offseason_source(Path(temp))
            evidence = audit()
            C.attach_calendar(source, evidence, AS_OF)
            calendar = evidence['atp']['calendar']
            self.assertEqual(calendar['state'], 'OFF_SEASON')
            self.assertEqual(calendar['as_of'], AS_OF.isoformat())
            self.assertEqual(calendar['next_tournament']['date'], '2027-01-04')
            H.validate_source_audit(evidence, AS_OF)  # no exception: not stale

    def test_offseason_survives_history_health_readback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp);source = offseason_source(root)
            evidence = audit();C.attach_calendar(source, evidence, AS_OF)
            props = root / 'props';props.mkdir()
            H.write(props / 'player-props-baseline.csv', [dict(player='A', matches=1)])
            status = dict(state='CURRENT', version=H.VERSION, as_of=AS_OF.isoformat(), sources=evidence,
                output_hashes={'player-props-baseline.csv': H.sha(props / 'player-props-baseline.csv')})
            (props / 'player-history-status.json').write_text(json.dumps(status), encoding='utf-8')
            self.assertEqual(H.history_health(props, AS_OF.isoformat())['state'], 'CURRENT')

    def test_props_step_reports_offseason_success_when_nothing_to_price(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp);offseason_source(root)
            day = date(2026, 12, 15)  # after the short-set event, before January
            # Short-set (first to 4) results can never enter the props history.
            for tour in ('atp', 'wta'):
                path = root / f'data/oncourt/games_{tour}.csv'
                with path.open('a', encoding='utf-8', newline='') as handle:
                    csv.DictWriter(handle, fieldnames=GAME_FIELDS).writerow(
                        dict(winner_id='c', loser_id='d', tour_id='4', round_id='4', date='2026-12-09', result='4-2 4-1 4-3(5)'))
                write(root / f'data/oncourt/today_{tour}.csv', [], TODAY_FIELDS)
            state = C.props_season(root, day, days_ahead=3)
            self.assertEqual(state['state'], 'OFF_SEASON')
            self.assertEqual(state['message'], 'off-season: nothing to refresh')
            out = io.StringIO()
            with redirect_stdout(out):
                code = C.main(['--root', str(root), '--as-of', day.isoformat(), '--days-ahead', '3'])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())['state'], 'OFF_SEASON')

    def test_season_gate_cli_runs_without_scripts_on_import_path(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            offseason_source(root, extra_games=[dict(winner_id='c', loser_id='d', tour_id='4', round_id='4',
                                                     date='2026-12-09', result='4-2 4-1 4-3(5)')])
            for tour in ('atp', 'wta'):
                write(root / f'data/oncourt/today_{tour}.csv', [], TODAY_FIELDS)
            code = ("import runpy,sys;sys.argv=['gate','--root',sys.argv[1],'--as-of','2026-12-15'];"
                    "runpy.run_path(%r, run_name='__main__')" % str(SCRIPTS / 'tennis_props_calendar.py'))
            done = subprocess.run([sys.executable, '-I', '-c', code, str(root)], cwd=temp, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])
            self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1])['state'], 'OFF_SEASON')

    def test_props_step_runs_normally_when_matches_are_upcoming(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            offseason_source(root,
                extra_tours=[dict(id='9', name='Some Open - City', court_id='1', date='2026-12-07', rank='2', country='X')],
                extra_today=[dict(tour_id='9', date='2026-12-09', player1_id='a', player2_id='b', round_id='4', draw='1')])
            # 8 Dec: the 9 Dec main-tour fixtures are inside the 3-day window.
            self.assertEqual(C.props_season(root, AS_OF, days_ahead=3)['state'], 'IN_SEASON')

    def test_next_gen_finals_are_not_a_props_event(self):
        board = C._helpers()['is_main']
        self.assertFalse(board(dict(name='Next Gen ATP Finals - Reggio Calabria', rank='2')))
        self.assertFalse(board(dict(name='NEXT GEN ATP FINALS - Jeddah', rank='2')))
        self.assertTrue(board(dict(name='Brisbane International - Brisbane', rank='2')))
        self.assertTrue(board(dict(name='Nitto ATP Finals - Turin', rank='3')))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp);offseason_source(root)
            # 8 Dec 2026: only Next Gen fixtures ahead, so nothing for props to price.
            self.assertEqual(C.props_season(root, AS_OF, days_ahead=3)['state'], 'OFF_SEASON')


class ResultDaysTests(unittest.TestCase):
    def test_days_with_a_completed_main_tour_result_before_today(self):
        with tempfile.TemporaryDirectory() as temp:
            game = dict(winner_id='c', loser_id='d', tour_id='1', round_id='9')
            source = offseason_source(Path(temp), extra_games=[
                dict(game, date='2026-11-20', result='6-3 6-4'), dict(game, date='2026-11-20', result='7-5 6-4'),
                dict(game, date='2026-08-01', result='6-3 6-4'), dict(game, date='2026-11-21', result=''),
                dict(game, date='2026-12-08', result='6-3 6-4')])
            self.assertEqual(C.result_days(source, 'atp', AS_OF), ['2026-11-20', '2026-11-22'])


class InSeasonStaleStillFailsTests(unittest.TestCase):
    def assert_stale(self, source):
        evidence = audit();C.attach_calendar(source, evidence, AS_OF)
        self.assertNotEqual(evidence['atp']['calendar']['state'], 'OFF_SEASON')
        with self.assertRaisesRegex(ValueError, 'stale'):
            H.validate_source_audit(evidence, AS_OF)

    def test_16_day_gap_with_completed_main_tour_result_still_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assert_stale(offseason_source(Path(temp),
                extra_tours=[dict(id='9', name='Some Open - City', court_id='1', date='2026-11-30', rank='2', country='X')],
                extra_games=[dict(winner_id='a', loser_id='b', tour_id='9', round_id='4', date='2026-12-01', result='7-6(4) 6-4')]))

    def test_16_day_gap_with_scheduled_main_tour_match_still_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assert_stale(offseason_source(Path(temp),
                extra_tours=[dict(id='9', name='Some Open - City', court_id='1', date='2026-11-30', rank='2', country='X')],
                extra_today=[dict(tour_id='9', date='2026-12-02', player1_id='a', player2_id='b', round_id='5', draw='1')]))

    def test_16_day_gap_with_unexplained_main_tour_event_still_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assert_stale(offseason_source(Path(temp),
                extra_tours=[dict(id='9', name='Some Open - City', court_id='1', date='2026-11-30', rank='2', country='X')]))

    def test_gap_without_next_season_on_calendar_still_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            source = offseason_source(Path(temp))
            for tour in ('atp', 'wta'):
                path = source / f'tours_{tour}.csv'
                with path.open(encoding='utf-8') as handle:
                    rows = [r for r in csv.DictReader(handle) if r['date'] < '2027-01-01']
                write(path, rows, TOUR_FIELDS)
            self.assert_stale(source)

    def test_calendar_evidence_for_another_day_is_not_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            evidence = audit();C.attach_calendar(offseason_source(Path(temp)), evidence, AS_OF)
            with self.assertRaisesRegex(ValueError, 'stale'):
                H.validate_source_audit(evidence, date(2026, 12, 9))


class InSeasonUnchangedTests(unittest.TestCase):
    def test_fourteen_day_limit_unchanged_without_calendar_evidence(self):
        H.validate_source_audit(audit('2026-11-24'), AS_OF)  # 14 days: passes as before
        with self.assertRaisesRegex(ValueError, 'stale'):
            H.validate_source_audit(audit('2026-11-23'), AS_OF)  # 15 days: fails as before
        self.assertEqual(H.MAX_RESULT_AGE_DAYS, 14)

    def test_fresh_history_gets_no_calendar_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            evidence = audit('2026-12-01')
            C.attach_calendar(offseason_source(Path(temp)), evidence, AS_OF)
            self.assertNotIn('calendar', evidence['atp'])


if __name__ == '__main__':
    unittest.main()
