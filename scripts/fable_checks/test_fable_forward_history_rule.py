"""Start history rule: a past match counts from the evidence the warehouse held at the capture, read from the
download log. A later download can add to what later captures see. It can never change an earlier capture."""
import hashlib
import json
import random
import sqlite3
import tempfile
import unittest
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import fable_forward as ff
from fable_dataset import collect_match, setup

FEED = "bsd"
FAMILIES = ("lineups", "stats", "player-stats")
LIST_ROUTE = "/api/v2/events/?league_id=1&status=finished"


class Warehouse:
    """A small warehouse with the real table shapes. Every download is kept; the match tables hold pointers."""

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
          create table observation(id integer primary key, provider text not null, route text not null,
            started text not null, ended text, status int, quota text, sha text);
          create table body(sha text primary key, size int not null, raw blob not null);
          create table fixture(provider text not null, match_id text not null, competition text, league_id text,
            season text, when_utc text not null, home_id text, away_id text, home text, away text,
            home_score int, away_score int, source_observation integer not null, primary key(provider,match_id));
          create table player_match(provider text not null, match_id text not null, player_id text not null,
            team_id text, name text, minutes int, source_observation integer not null,
            primary key(provider,match_id,player_id));
          create table lineup(provider text, match_id text, team_id text, player_id text, confirmed int,
            source_observation integer not null, primary key(provider,match_id,team_id,player_id));
          create table resource(provider text, match_id text, family text, count int, status text not null,
            source_observation integer, primary key(provider,match_id,family));
          create table team_stats_version(provider text, match_id text, side text, team_id text, total_shots int,
            shots_on_target int, source_observation integer not null,
            primary key(provider,match_id,side,source_observation));
          create index observed_route on observation(provider,route,started);
        """)

    def download(self, route, at, doc, status=200):
        raw = json.dumps(doc, sort_keys=True).encode()
        sha = hashlib.sha256(raw).hexdigest()
        self.db.execute("insert or ignore into body values(?,?,?)", (sha, len(raw), zlib.compress(raw)))
        return self.db.execute("insert into observation(provider,route,started,ended,status,sha) values(?,?,?,?,?,?)",
                               (FEED, route, at, at, status, sha)).lastrowid

    def listing(self, at, games):
        """One download of the finished-fixture list. The fixture rows are rewritten to point at it."""
        obs = self.download(LIST_ROUTE, at, dict(results=[
            dict(id=int(eid), status=g.get("status", "finished"), replaced_by=None, home_team_id=g["home"],
                 away_team_id=g["away"], event_date=g["kickoff"]) for eid, g in games.items()]))
        for eid, g in games.items():
            self.db.execute("insert or replace into fixture(provider,match_id,when_utc,home_id,away_id,"
                            "source_observation) values(?,?,?,?,?,?)",
                            (FEED, str(eid), g["kickoff"], str(g["home"]), str(g["away"]), obs))
        return obs

    def family(self, eid, family, at, doc, status=200):
        """One download of a match resource. Pointers move to it, as the real writer does on a new download."""
        obs = self.download(f"/api/v2/events/{eid}/{family}/", at, doc, status)
        if status != 200:
            return obs
        self.db.execute("insert or replace into resource values(?,?,?,?,?,?)", (FEED, str(eid), family, 1, "available", obs))
        if family == "stats":
            for side, team in (("home", 1), ("away", 2)):
                shots = (doc.get("shots") or {}).get(side, (0, 0))
                self.db.execute("insert into team_stats_version values(?,?,?,?,?,?,?)",
                                (FEED, str(eid), side, str(team), shots[0], shots[1], obs))
        return obs

    def played(self, eid, player, team, obs_stats, obs_lineup):
        self.db.execute("insert or replace into player_match values(?,?,?,?,?,?,?)",
                        (FEED, str(eid), str(player), str(team), "P", 90, obs_stats))
        self.db.execute("insert or replace into lineup values(?,?,?,?,?,?)",
                        (FEED, str(eid), str(team), str(player), 1, obs_lineup))


def fake_native(warehouse):
    """Stands in for native_result: the player's stat is read from the picked player-stats download only."""
    calls = []

    def native(db, working, feed, eid, home, away, people, pick=None):
        calls.append((eid, dict(pick)))
        body = ff.observation(db, pick["player-stats"], feed, f"/api/v2/events/{eid}/player-stats/")
        facts = {int(pid): dict(native_club=1, started=True, minutes=90, shots=value)
                 for pid, value in body["values"].items()}
        return ("sheet", facts, {}), "ok"
    native.calls = calls
    return native


def one_match(w, eid=101, at="2026-12-01T23:00:00Z", kickoff="2026-12-01T19:00:00Z", shots=2, player=11):
    w.listing(at, {eid: dict(home=1, away=2, kickoff=kickoff)})
    lineup = w.family(eid, "lineups", at, dict(v=1))
    w.family(eid, "stats", at, dict(v=1))
    stats = w.family(eid, "player-stats", at, dict(values={str(player): shots}))
    w.played(eid, player, 1, stats, lineup)
    return dict(home=1, away=2, kickoff=kickoff)


def history(w, player=11, capture="2026-12-05T19:10:00Z", market="shots"):
    working = sqlite3.connect(":memory:")
    as_of = None
    try:
        with patch.object(ff, "native_result", fake_native(w)):
            as_of = ff.dated_start_history(w.db, working, FEED, {})
            return as_of(player, market, capture)
    finally:
        working.close()
        if as_of:
            as_of.evidence.close()


def read_timeline(db, *match):
    log = ff.EvidenceLog(db, FEED)
    try:
        return log.timeline(*match)
    finally:
        log.close()


class WarehouseCase(unittest.TestCase):
    def warehouse(self):
        made = Warehouse()
        self.addCleanup(made.db.close)
        return made

    def started(self, w, working):
        as_of = ff.dated_start_history(w.db, working, FEED, {})
        self.addCleanup(as_of.evidence.close)
        return as_of


class RuleTests(WarehouseCase):
    def test_an_identical_later_download_does_not_hide_a_past_match(self):
        w = self.warehouse()
        game = one_match(w)
        before = history(w)
        self.assertEqual(before, [dict(fixture="101", date="2026-12-01", kickoff="2026-12-01T19:00:00Z",
                                       available_at="2026-12-01T23:00:00Z", stat_value=2, minutes=90, started=True)])
        # 8 December: everything is downloaded again, byte for byte the same, and every pointer moves forward.
        later = "2026-12-08T04:00:00Z"
        w.listing(later, {101: game, 202: dict(home=3, away=4, kickoff="2026-12-07T19:00:00Z")})
        lineup = w.family(101, "lineups", later, dict(v=1))
        w.family(101, "stats", later, dict(v=1))
        stats = w.family(101, "player-stats", later, dict(values={"11": 2}))
        w.played(101, 11, 1, stats, lineup)
        self.assertEqual(history(w), before)                                     # the 5 December capture is unchanged
        self.assertEqual(history(w, capture="2026-12-09T19:10:00Z"), before)     # and so is the evidence date later on

    def test_a_corrected_stat_reaches_later_captures_only(self):
        w = self.warehouse()
        one_match(w)
        lineup = w.db.execute("select source_observation from lineup").fetchone()[0]
        fixed = w.family(101, "player-stats", "2026-12-08T04:00:00Z", dict(values={"11": 3}))
        w.played(101, 11, 1, fixed, lineup)
        early, late = history(w), history(w, capture="2026-12-09T19:10:00Z")
        self.assertEqual((early[0]["stat_value"], early[0]["available_at"]), (2, "2026-12-01T23:00:00Z"))
        self.assertEqual((late[0]["stat_value"], late[0]["available_at"]), (3, "2026-12-01T23:00:00Z"))  # known since

    def test_a_body_that_changes_and_changes_back_is_followed_download_by_download(self):
        w = self.warehouse()
        one_match(w)
        w.family(101, "player-stats", "2026-12-03T04:00:00Z", dict(values={"11": 3}))
        w.family(101, "player-stats", "2026-12-04T04:00:00Z", dict(values={"11": 2}))
        got = history(w)
        self.assertEqual((got[0]["stat_value"], got[0]["available_at"]), (2, "2026-12-01T23:00:00Z"))
        between = history(w, capture="2026-12-03T19:10:00Z")
        self.assertEqual((between[0]["stat_value"], between[0]["available_at"]), (3, "2026-12-01T23:00:00Z"))

    def test_evidence_that_arrived_after_the_capture_is_never_used(self):
        for missing in ("list", *FAMILIES):
            w = self.warehouse()
            at, late = "2026-12-01T23:00:00Z", "2026-12-06T04:00:00Z"
            when = lambda part: late if part == missing else at
            w.listing(when("list"), {101: dict(home=1, away=2, kickoff="2026-12-01T19:00:00Z")})
            lineup = w.family(101, "lineups", when("lineups"), dict(v=1))
            w.family(101, "stats", when("stats"), dict(v=1))
            stats = w.family(101, "player-stats", when("player-stats"), dict(values={"11": 2}))
            w.played(101, 11, 1, stats, lineup)
            self.assertEqual(history(w), [], missing)
            self.assertEqual(history(w, capture="2026-12-06T19:10:00Z")[0]["available_at"], late, missing)

    def test_a_match_needs_three_hours_before_the_capture_and_failed_downloads_do_not_count(self):
        w = self.warehouse()
        one_match(w, at="2026-12-05T18:00:00Z", kickoff="2026-12-05T16:30:00Z")
        self.assertEqual(history(w), [])                                         # kicked off 2 h 40 min before
        self.assertEqual(len(history(w, capture="2026-12-05T19:30:00Z")), 1)
        w2 = self.warehouse()
        one_match(w2)
        w2.family(101, "player-stats", "2026-12-03T04:00:00Z", dict(values={"11": 9}), status=500)
        self.assertEqual(history(w2)[0]["stat_value"], 2)

    def test_a_listing_with_other_teams_or_kickoff_holds_the_match_back(self):
        w = self.warehouse()
        one_match(w)
        w.listing("2026-12-03T04:00:00Z", {101: dict(home=1, away=2, kickoff="2026-12-02T19:00:00Z")})
        w.listing("2026-12-07T04:00:00Z", {101: dict(home=1, away=2, kickoff="2026-12-01T19:00:00Z")})
        self.assertEqual(history(w, capture="2026-12-02T19:10:00Z")[0]["available_at"], "2026-12-01T23:00:00Z")
        self.assertEqual(history(w), [])       # on 5 December the list disagreed with the fixture as it stands now
        self.assertEqual(history(w, capture="2026-12-08T19:10:00Z")[0]["available_at"], "2026-12-01T23:00:00Z")

    def test_each_version_of_a_match_is_built_once(self):
        w = self.warehouse()
        one_match(w)
        for day in range(3, 9):
            w.family(101, "player-stats", f"2026-12-{day:02d}T04:00:00Z", dict(values={"11": 2}))
        working = sqlite3.connect(":memory:")
        self.addCleanup(working.close)
        native = fake_native(w)
        with patch.object(ff, "native_result", native):
            as_of = self.started(w, working)
            for day in range(2, 12):
                for market in ("shots", "tackles"):
                    as_of(11, market, f"2026-12-{day:02d}T19:10:00Z")
        self.assertEqual(len(native.calls), 1)

    def test_random_download_logs_match_a_plain_reading_of_the_rule(self):
        rng = random.Random(5)
        w = self.warehouse()
        start = datetime.fromisoformat("2026-11-01T00:00:00+00:00")
        stamp = lambda hours: (start + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        games, log = {}, []                          # log: (hour, eid, part, content) in download order
        for eid in range(1, 31):
            kickoff = rng.randrange(0, 500)
            games[eid] = dict(home=1, away=2, kickoff=stamp(kickoff), hour=kickoff)
            for part in ("list", *FAMILIES):
                for _ in range(rng.choice([1, 1, 2, 4])):
                    log.append((kickoff + rng.randrange(2, 400), eid, part, rng.choice([1, 1, 2])))
        log.sort()
        for hour, eid, part, content in log:
            g = games[eid]
            if part == "list":
                moved = dict(g, kickoff=stamp(g["hour"] + 24)) if content == 2 else g
                w.listing(stamp(hour), {eid: moved})
                w.db.execute("update fixture set when_utc=? where match_id=?", (g["kickoff"], str(eid)))
            else:
                doc = dict(values={"11": content}) if part == "player-stats" else dict(v=content)
                obs = w.family(eid, part, stamp(hour), doc)
                w.played(eid, 11, 1, obs, obs)

        def state(eid, hour):
            """Plain reading: the newest download of each part up to the hour; the list must agree with the fixture."""
            picked = {}
            for part in ("list", *FAMILIES):
                seen = [(h, c) for h, e, p, c in log if e == eid and p == part and h <= hour]
                if not seen:
                    return None
                picked[part] = (seen[-1][1], min(h for h, c in seen if c == seen[-1][1]))
            if picked["list"][0] != 1:
                return None
            return picked["player-stats"][0], max(h for _, h in picked.values())

        def plain(capture_hour):
            out = []
            for eid, g in games.items():
                now = state(eid, capture_hour)
                if g["hour"] > capture_hour - 3 or not now:
                    continue
                first = next(s for s in (state(eid, h) for h, e, _, _ in log if e == eid) if s)
                out.append((str(eid), now[0], stamp(first[1])))
            return sorted(out)

        working = sqlite3.connect(":memory:")
        self.addCleanup(working.close)
        with patch.object(ff, "native_result", fake_native(w)), patch.object(ff, "HISTORY_FIXTURES_CACHED", 5):
            as_of = self.started(w, working)
            seen = 0
            for capture_hour in range(0, 950, 7):
                got = sorted((h["fixture"], h["stat_value"], h["available_at"]) for h in as_of(11, "shots", stamp(capture_hour)))
                self.assertEqual(got, plain(capture_hour), capture_hour)
                seen += len(got)
        self.assertGreater(seen, 500)


class EvidenceIndexTests(WarehouseCase):
    def test_the_fixture_list_index_is_kept_between_runs_and_only_reads_new_lists(self):
        w = self.warehouse()
        game = one_match(w)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out" / ff.HISTORY_EVIDENCE_FILE
            first = ff.EvidenceLog(w.db, FEED, path)
            self.assertTrue(first.timeline("101", 1, 2, game["kickoff"]))
            self.assertEqual(first.lists_read, 1)
            first.close()
            w.listing("2026-12-08T04:00:00Z", {101: game, 202: dict(home=3, away=4, kickoff="2026-12-07T19:00:00Z")})
            second = ff.EvidenceLog(w.db, FEED, path)
            again = second.timeline("101", 1, 2, game["kickoff"])
            self.assertEqual(second.lists_read, 1)                   # only the new list
            self.assertEqual(again, read_timeline(w.db, "101", 1, 2, game["kickoff"]))
            second.close()
            # A different warehouse (restored, rebuilt): the saved index is not trusted and is read again in full.
            other = self.warehouse()
            one_match(other, at="2026-12-02T23:00:00Z")
            third = ff.EvidenceLog(other.db, FEED, path)
            self.assertEqual(third.timeline("101", 1, 2, game["kickoff"]),
                             read_timeline(other.db, "101", 1, 2, game["kickoff"]))
            self.assertEqual(third.lists_read, 1)
            third.close()

    def test_an_unreadable_or_duplicated_listing_does_not_verify_a_match(self):
        w = self.warehouse()
        game = one_match(w)
        obs = w.download(LIST_ROUTE, "2026-12-03T04:00:00Z", dict(results=[
            dict(id=101, status="finished", replaced_by=None, home_team_id=1, away_team_id=2, event_date=game["kickoff"])] * 2))
        states = dict((at.strftime("%d"), state) for at, state in read_timeline(w.db, "101", 1, 2, game["kickoff"]))
        self.assertIsNotNone(states["01"])
        self.assertIsNone(states["03"])                      # listed twice in one download: not verified
        w.db.execute("update body set raw=x'00' where sha=(select sha from observation where id=?)", (obs,))
        self.assertIsNotNone(read_timeline(w.db, "101", 1, 2, game["kickoff"])[-1][1])  # skipped whole


class PickedDownloadTests(WarehouseCase):
    """The shared match reader builds from the downloads it is given, and is unchanged when given none."""

    def match(self):
        w = self.warehouse()
        kickoff = "2026-12-01T19:00:00Z"
        rows = lambda shots: [dict(event_id=7, team_id=1, player_id=11, minutes_played=90, total_shots=shots,
                                   shots_on_target=1, fouls=1, was_fouled=0),
                              dict(event_id=7, team_id=2, player_id=22, minutes_played=90, total_shots=1,
                                   shots_on_target=0, fouls=0, was_fouled=1)]
        stats = lambda shots: dict(event_id=7, stats=dict(home=dict(fouls=1), away=dict(fouls=0)),
                                   shots=dict(home=(shots, 1), away=(1, 0)))
        picks = {}
        for version, at, shots in (("old", "2026-12-01T23:00:00Z", 2), ("new", "2026-12-08T04:00:00Z", 3)):
            picks[version] = {"fixture": w.listing(at, {7: dict(home=1, away=2, kickoff=kickoff)}),
                              "lineups": w.family(7, "lineups", at, dict(v=1)),
                              "stats": w.family(7, "stats", at, stats(shots)),
                              "player-stats": w.family(7, "player-stats", at, dict(event_id=7, player_stats=rows(shots)))}
        return w, picks

    def shots(self, w, pick):
        working = sqlite3.connect(":memory:")
        self.addCleanup(working.close)
        setup(working)
        result = collect_match(w.db, working, FEED, "7", 1, 2, {}) if pick is None else \
            collect_match(w.db, working, FEED, "7", 1, 2, {}, pick=pick)
        return result[0], result[3], working.execute("select shots,observation from player_match where native_player=11").fetchone()

    def test_collect_match_reads_the_picked_downloads(self):
        w, picks = self.match()
        self.assertEqual(self.shots(w, None), ("ok", "agree", (3, picks["new"]["player-stats"])))   # as before
        self.assertEqual(self.shots(w, picks["new"]), ("ok", "agree", (3, picks["new"]["player-stats"])))
        self.assertEqual(self.shots(w, picks["old"]), ("ok", "agree", (2, picks["old"]["player-stats"])))
        mixed = dict(picks["old"], stats=picks["new"]["stats"])       # team totals come from the picked stats body
        self.assertEqual(self.shots(w, mixed)[1], "differ")

    def test_collect_match_checks_the_picked_fixture_list(self):
        w, picks = self.match()
        open_list = w.listing("2026-12-01T20:00:00Z", {7: dict(home=1, away=2, kickoff="2026-12-01T19:00:00Z", status="inprogress")})
        w.db.execute("update fixture set source_observation=? where match_id='7'", (picks["new"]["fixture"],))
        self.assertEqual(self.shots(w, dict(picks["old"], fixture=open_list))[0], "unverified-result")

    def test_native_result_reads_bodies_through_the_pick(self):
        asked = []

        def body(db, obs, feed, route):
            asked.append((route.rsplit("/", 2)[1], obs))
            raise ValueError("stop here")

        with patch.object(ff, "collect_match", lambda *a, pick=None: ("ok", 1, 0, "agree")), patch.object(ff, "observation", body):
            pick = {"fixture": 1, "lineups": 2, "stats": 3, "player-stats": 4}
            with self.assertRaises(ValueError):
                ff.native_result(None, None, FEED, "7", 1, 2, {}, pick=pick)
        self.assertEqual(asked, [("lineups", 2)])


if __name__ == "__main__":
    unittest.main()
