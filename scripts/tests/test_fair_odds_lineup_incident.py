"""Replay the Bundesliga line-up incident from the 13:56 golden snapshot."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as board


SNAPSHOT = Path(__file__).with_name("fixtures") / "lineup-incident-20261212.json"
NOW = datetime(2026, 12, 12, 14, 5, tzinfo=timezone.utc)


def corroborating_sheet(fixture, pitch):
    # An independent provider response is simulated from the recorded official XI.
    return dict(pitch, **{
        side: dict(confirmed=True, type="confirmed",
                   starters=[dict(name=name) for name in reversed(fixture[side + "_players"])])
        for side in ("home", "away")
    })


class LineupIncident(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data/goalscorer"
        self.data.mkdir(parents=True)
        self.official = self.sample["board"]
        self.pitch = self.sample["pitch"]
        self.feed = [corroborating_sheet(f, p) for f, p in zip(self.official, self.pitch)]

    def build(self, feed=None):
        files = {"bundesliga-confirmed-lineups.json": self.official,
                 "pitchapi-upcoming-lineups.json": self.pitch,
                 "feed-event-lineups.json": feed or []}
        for filename, fixtures in files.items():
            (self.data / filename).write_text(json.dumps({"fixtures": fixtures}), encoding="utf-8")
        log = io.StringIO()
        with redirect_stdout(log):
            fixtures = board.build_board(self.root, NOW)["fixtures"]
        return {f["teams"][0]["name"]: f for f in fixtures}, log.getvalue()

    def test_predicted_pitch_cannot_veto_two_confirmed_xis(self):
        self.assertEqual(self.official[0]["home_players"][0], "Ron-Robert Zieler")
        self.assertEqual(self.pitch[0]["home"]["starters"][0]["name"], "Marvin Schwäbe")
        self.assertTrue(all(p["home"]["type"] == p["away"]["type"] == "predicted" for p in self.pitch))
        fixtures, _ = self.build(self.feed)
        self.assertEqual([f["lineupStatus"] for f in fixtures.values()], ["confirmed", "confirmed"])
        self.assertEqual(fixtures["1. FC Köln"]["teams"][0]["players"][0]["name"], "Ron-Robert Zieler")

    def test_predicted_pitch_does_not_count_as_a_vote(self):
        fixtures, _ = self.build()
        self.assertEqual([f["lineupStatus"] for f in fixtures.values()], ["expected", "expected"])

    def test_any_confirmed_disagreement_is_logged_even_with_a_matching_pair(self):
        for side in ("home", "away"):
            self.pitch[0][side].update(confirmed=True, type="confirmed")
        fixtures, log = self.build(self.feed)
        self.assertEqual(fixtures["1. FC Köln"]["lineupStatus"], "expected")
        self.assertEqual(fixtures["Borussia Dortmund"]["lineupStatus"], "confirmed")
        self.assertIn("1. FC Köln v RB Leipzig", log)
        self.assertIn("PitchAPI", log)
        self.assertNotIn("Marvin Schwäbe", log)

    def test_two_external_sources_confirm_the_xi_displayed_on_the_board(self):
        fixture, pitch = self.official[0], self.pitch[0]
        self.pitch[0] = corroborating_sheet(fixture, pitch)
        fixture["lineup_type"] = "predicted"
        fixture["home_players"][0] = "Marvin Schwäbe"
        fixtures, _ = self.build(self.feed)
        koln = fixtures["1. FC Köln"]
        self.assertEqual(koln["lineupStatus"], "confirmed")
        names = {row["name"] for row in koln["teams"][0]["players"]}
        self.assertIn("Ron-Robert Zieler", names)
        self.assertNotIn("Marvin Schwäbe", names)

    def test_other_match_date_does_not_corroborate_a_fixture(self):
        self.feed[0]["time_utc"] = "2026-12-19T14:30:00Z"
        fixtures, _ = self.build(self.feed)
        self.assertEqual(fixtures["1. FC Köln"]["lineupStatus"], "expected")
        self.assertEqual(fixtures["Borussia Dortmund"]["lineupStatus"], "confirmed")

    def test_feed_corroborates_only_the_matching_confirmed_event(self):
        from feed_upcoming_lineups import collect

        pairs = [("bundesliga", fixture) for fixture in self.official]
        events = [dict(id=i, event_date=f["kickoff_utc"], home_team=f["home_team"],
                       away_team=f["away_team"], home_team_id=i * 10, away_team_id=i * 10 + 1)
                  for i, f in enumerate(self.official, 1)]
        calls = []

        def read(path, **params):
            calls.append(path)
            if path == "/api/v2/events/":
                # The same home club and time are insufficient to match the event.
                return {"results": [dict(events[0], id=99, away_team="Unrelated Club"), *events], "next": None}
            event_id = int(path.split("/")[-3])
            fixture = self.official[event_id - 1]
            event = events[event_id - 1]
            return dict(event_id=event_id, lineup_status="confirmed" if event_id == 1 else "predicted",
                        beta=event_id != 1, lineups={
                            side: dict(team_id=event[side + "_team_id"],
                                       players=[dict(name=name) for name in fixture[side + "_players"]],
                                       substitutes=[dict(name="Different bench")])
                            for side in ("home", "away")
                        })

        collected = collect(pairs, [], read, NOW)
        self.assertEqual(calls, ["/api/v2/events/", "/api/v2/events/1/lineups/", "/api/v2/events/2/lineups/"])
        fixtures, _ = self.build(collected)
        self.assertEqual(fixtures["1. FC Köln"]["lineupStatus"], "confirmed")
        self.assertEqual(fixtures["Borussia Dortmund"]["lineupStatus"], "expected")

    def test_pitchapi_scoped_tick_refreshes_confirmed_sheets_and_keeps_other_rows(self):
        from pitchapi_upcoming_lineups import collect

        fixtures = [("bundesliga", f) for f in self.official]
        self.pitch[0] = corroborating_sheet(self.official[0], self.pitch[0])
        calls = []

        def read(path, **params):
            calls.append(path)
            return [dict(id=self.pitch[0]["match_id"], time_utc=self.pitch[0]["time_utc"],
                         home_team={"name": self.pitch[0]["home_team"]},
                         away_team={"name": self.pitch[0]["away_team"]})]

        out = collect(fixtures, read, NOW, self.pitch, scope={self.official[0]["fixture_id"]})
        self.assertEqual(calls, ["/leagues/l_1Isor4/matches", "/matches/m_39cjIA/lineups"])
        self.assertEqual(out, self.pitch)

    def test_empty_window_skips_refresh_and_marks_both_entry_points_inactive(self):
        import goalscorer_prematch as prematch

        output = self.root / "actions-output"
        with patch.object(prematch, "due_fixtures", return_value=[]), \
                patch.object(prematch, "refresh") as refresh, \
                patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}), redirect_stdout(io.StringIO()):
            for argv in (["prematch", "--check"], ["prematch"]):
                with patch.object(sys, "argv", argv):
                    prematch.main()
        refresh.assert_not_called()
        self.assertEqual(output.read_text(encoding="utf-8").splitlines(), ["due=false", "rebuilt=false"])

    def test_private_connection_validates_origin_and_reuses_the_existing_key(self):
        import feed_upcoming_lineups as feed

        origin = "test-origin"
        checksum = lambda data: hashlib.sha256(data).hexdigest()
        store = Mock()
        store.get.return_value = {"origin": origin + "/"}
        modules = {
            "hosted_match_store": SimpleNamespace(checksum=checksum),
            "published_team_context_job": SimpleNamespace(ORIGIN_HASH=checksum(origin.encode())),
            "soccer_data_feed": SimpleNamespace(PrivateStore=Mock(return_value=store)),
        }
        context = MagicMock()
        http = context.__enter__.return_value
        http.headers = {}
        http.get.return_value = Mock(status_code=200)
        http.get.return_value.json.return_value = {"results": []}
        with patch.dict(sys.modules, modules), \
                patch.dict(os.environ, {"FOOTBALL_CONTEXT_KEY": "test-key"}), \
                patch.object(feed.requests, "Session", return_value=context) as transport:
            with feed.client() as get:
                self.assertEqual(get("/api/v2/events/", limit=1), {"results": []})
            store.get.assert_called_once_with("published-team-xg-v1/connection.json")
            http.get.assert_called_once_with(origin + "/api/v2/events/", params={"limit": 1},
                                             timeout=8, allow_redirects=False)
            self.assertEqual(http.headers["Authorization"], "Token test-key")
            store.get.return_value = {"origin": "unrecognized"}
            transport.reset_mock()
            with self.assertRaisesRegex(feed.FeedConnectionError, "Unexpected private football connection"):
                with feed.client():
                    self.fail("Unrecognized private connection was accepted")
            transport.assert_not_called()

    def test_window_includes_both_fixtures_at_75_minutes_and_kickoff(self):
        from goalscorer_prematch import fixtures_in_window

        pairs = [("bundesliga", fixture) for fixture in self.official]
        kickoff = board.instant(self.official[0]["kickoff_utc"])
        for minutes, seconds, expected in [(75, 1, []), (75, 0, pairs), (25, 0, pairs),
                                           (0, 0, pairs), (0, -1, [])]:
            with self.subTest(minutes=minutes, seconds=seconds):
                now = kickoff - timedelta(minutes=minutes, seconds=seconds)
                self.assertEqual(fixtures_in_window(pairs, now), expected)
