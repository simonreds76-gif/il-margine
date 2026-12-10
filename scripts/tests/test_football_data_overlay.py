"""goaloo blocks GitHub (10 Dec 2026). Its saved calendar stays the master list of fixture and team IDs; football-data.org
brings it up to date (kickoff moves, postponements, status and scores), so the PC copy no longer has to be fresh."""
import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_atlas_update as A
import football_data_overlay as O

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
URL = "https://football.goaloo.com/jsData/matchResult/json/2026-2027/s36_en.json"
TEAMS = {1: "Arsenal", 2: "Chelsea", 3: "Everton", 4: "Fulham"}
FD = {1: ("Arsenal FC", 57), 2: ("Chelsea FC", 61), 3: ("Everton FC", 62), 4: ("Fulham FC", 63)}


def goaloo_time(utc):
    return (utc + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")


def season():
    """A double round robin of four teams: 12 games, one a week from 1 Sep, each at its own hour."""
    pairs = [(1, 2), (3, 4), (1, 3), (2, 4), (1, 4), (2, 3), (2, 1), (4, 3), (3, 1), (4, 2), (4, 1), (3, 2)]
    return [(100 + i, h, a, datetime(2026, 9, 1, 12 + i % 8, 0, tzinfo=UTC) + timedelta(weeks=i)) for i, (h, a) in enumerate(pairs)]


def payload():
    rows = [[gid, 36, -1 if ko < NOW else 0, goaloo_time(ko), h, a, "1-0" if ko < NOW else ""] + [""] * 4
            for gid, h, a, ko in season()]
    return {"LeagueInfo": [36, "England Premier League"], "TeamInfo": [[k, v, "", "", 0] for k, v in TEAMS.items()],
            "ScheduleList": {"R1": rows[:6], "R2": rows[6:]}}


def fd_match(home, away, kickoff, status="FINISHED", score=(1, 0)):
    full = {"home": score[0], "away": score[1]} if status == "FINISHED" else {"home": None, "away": None}
    return {"id": 9000 + home * 10 + away, "utcDate": kickoff.strftime("%Y-%m-%dT%H:%M:%SZ"), "status": status,
            "homeTeam": {"id": FD[home][1], "name": FD[home][0]}, "awayTeam": {"id": FD[away][1], "name": FD[away][0]},
            "score": {"fullTime": full}}


def fd_season(changes=None):
    out = []
    for gid, h, a, ko in season():
        out.append(fd_match(h, a, ko, "FINISHED" if ko < NOW else "TIMED"))
    for index, match in (changes or {}).items():
        out[index] = match
    return {"matches": out}


def rows(data):
    return {r[0]: r for r in A.walk(data["ScheduleList"])}


class Overlay(unittest.TestCase):
    def test_unchanged_fixtures_keep_goaloo_ids_and_values(self):
        data = payload()
        before = json.dumps(data)
        report = O.overlay(data, fd_season(), "PL")
        self.assertEqual(json.dumps(data), before)
        self.assertEqual(report["matched"], 12)

    def test_moved_kickoff_new_score_and_postponement_are_applied_in_place(self):
        data = payload()
        games = season()
        moved = games[11][3] + timedelta(days=2, hours=3)
        changes = {
            11: fd_match(games[11][1], games[11][2], moved, "TIMED"),          # TV pick moved this game
            10: fd_match(games[10][1], games[10][2], games[10][3], "POSTPONED"),
            9: fd_match(games[9][1], games[9][2], games[9][3], "FINISHED", (2, 2)),
        }
        O.overlay(data, fd_season(changes), "PL")
        by_id = rows(data)
        self.assertEqual(by_id[111][3], goaloo_time(moved))
        self.assertEqual(by_id[111][2], 0)
        self.assertEqual(by_id[110][2], -14)
        self.assertEqual(by_id[109][2], -1)
        self.assertEqual(by_id[109][6], "2-2")
        self.assertEqual(sorted(by_id), [100 + i for i in range(12)])

    def test_placeholder_times_on_unconfirmed_games_are_ignored(self):
        """football-data.org gives SCHEDULED (time not yet confirmed) games placeholder times. They must not move
        goaloo's kickoff, and must not stop the team matching early in a season."""
        data = payload()
        future = {}
        for index, (gid, h, a, ko) in enumerate(season()):
            if index >= 5:  # most of the season still to play, at placeholder times
                future[index] = fd_match(h, a, ko.replace(hour=0) + timedelta(days=1), "SCHEDULED")
        before = {r[0]: r[3] for r in A.walk(data["ScheduleList"])}
        report = O.overlay(data, fd_season(future), "PL")
        self.assertEqual({r[0]: r[3] for r in A.walk(data["ScheduleList"])}, before)
        self.assertEqual(report["matched"], 12)

    def test_teams_are_matched_on_finished_games_only(self):
        data = payload()
        future = {i: fd_match(h, a, ko + timedelta(days=3), "SCHEDULED") for i, (gid, h, a, ko) in enumerate(season()) if i >= 5}
        self.assertEqual(O.overlay(data, fd_season(future), "PL")["changed"], 7)


    def test_live_and_cancelled_codes(self):
        data = payload()
        games = season()
        O.overlay(data, fd_season({6: fd_match(games[6][1], games[6][2], games[6][3], "IN_PLAY"),
                                   7: fd_match(games[7][1], games[7][2], games[7][3], "CANCELLED")}), "PL")
        self.assertEqual(rows(data)[106][2], 1)
        self.assertEqual(rows(data)[107][2], -12)

    def test_team_names_are_never_trusted_only_the_fixture_pattern(self):
        data = payload()
        swapped = fd_season()
        for m in swapped["matches"]:  # A different provider name for every club must still map.
            for side in ("homeTeam", "awayTeam"):
                m[side]["name"] = "Club " + str(m[side]["id"])
        self.assertEqual(O.overlay(data, swapped, "PL")["matched"], 12)

    def test_an_unclear_team_mapping_stops_the_run(self):
        data = payload()
        nonsense = fd_season()
        for m in nonsense["matches"]:
            m["utcDate"] = "2026-01-01T00:00:00Z"
        with self.assertRaisesRegex(ValueError, "football-data.org team mapping"):
            O.overlay(data, nonsense, "PL")

    def test_missing_fixtures_stop_the_run(self):
        data = payload()
        short = fd_season()
        short["matches"] = short["matches"][:6]
        with self.assertRaisesRegex(ValueError, "football-data.org"):
            O.overlay(data, short, "PL")

    def test_competition_codes_cover_every_atlas_league(self):
        self.assertEqual(O.COMPETITIONS, {36: "PL", 34: "SA", 31: "PD", 8: "BL1", 11: "FL1", 37: "ELC"})


class Fetcher(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.calls = []

    def save(self, hours_old):
        path = self.folder / "2026-2027" / "s36_en.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"savedAt": (NOW - timedelta(hours=hours_old)).isoformat(), "url": URL,
                                    "payload": payload()}))

    def refused(self, url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

    def football_data(self, changes=None):
        def get(code, year):
            self.calls.append((code, year))
            return fd_season(changes)
        return get

    def test_an_old_pc_copy_is_fine_once_football_data_updates_it(self):
        self.save(hours_old=24 * 20)
        games = season()
        moved = games[11][3] + timedelta(hours=26)
        fetch = A.calendar_fetcher(primary=self.refused, folder=self.folder, now=NOW,
                                   football_data=self.football_data({11: fd_match(games[11][1], games[11][2], moved, "TIMED")}))
        data = fetch(URL)
        self.assertEqual(self.calls, [("PL", 2026)])
        self.assertEqual(rows(data)[111][3], goaloo_time(moved))

    def test_without_football_data_the_36_hour_rule_still_applies(self):
        self.save(hours_old=40)
        fetch = A.calendar_fetcher(primary=self.refused, folder=self.folder, now=NOW, football_data=None)
        with self.assertRaisesRegex(RuntimeError, "PC copy"):
            fetch(URL)

    def test_if_football_data_fails_the_36_hour_rule_still_applies(self):
        def down(code, year):
            raise urllib.error.HTTPError("x", 503, "down", {}, None)
        self.save(hours_old=40)
        with self.assertRaisesRegex(RuntimeError, "PC copy"):
            A.calendar_fetcher(primary=self.refused, folder=self.folder, now=NOW, football_data=down)(URL)
        fresh = Path(tempfile.mkdtemp())
        self.folder = fresh
        self.save(hours_old=5)
        data = A.calendar_fetcher(primary=self.refused, folder=self.folder, now=NOW, football_data=down)(URL)
        self.assertEqual(len(rows(data)), 12)

    def test_goaloo_answering_skips_football_data(self):
        fetch = A.calendar_fetcher(primary=lambda url: {"live": True}, folder=self.folder, now=NOW,
                                   football_data=self.football_data())
        self.assertEqual(fetch(URL), {"live": True})
        self.assertEqual(self.calls, [])

    def test_the_token_comes_from_the_environment_only(self):
        self.assertIsNone(O.client_from_env({}))
        self.assertIsNotNone(O.client_from_env({"FOOTBALL_DATA_TOKEN": "x"}))


if __name__ == "__main__":
    unittest.main()
