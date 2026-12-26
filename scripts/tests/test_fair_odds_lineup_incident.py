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

    def build(self, feed=None, formations=None, *, hub=None):
        files = {"bundesliga-confirmed-lineups.json": self.official,
                 "pitchapi-upcoming-lineups.json": self.pitch,
                 "feed-event-lineups.json": feed or [],
                 "statshub-upcoming-lineups.json": hub or [],
                 "fotmob-formations.json": formations or []}
        for filename, fixtures in files.items():
            (self.data / filename).write_text(json.dumps({"fixtures": fixtures}), encoding="utf-8")
        log = io.StringIO()
        with redirect_stdout(log):
            fixtures = board.build_board(self.root, NOW)["fixtures"]
        return {f["teams"][0]["name"]: f for f in fixtures}, log.getvalue()

    def forecast_rows(self, fixture, **changes):
        return [dict(match_date=fixture["match_date"], home_team=fixture["home_team"], away_team=fixture["away_team"],
                     player_team=fixture[side + "_team"], player_name=name, probability=0.2, method="model",
                     allocation_status="confirmed_roster", trust_tier="T1", generated_at="2026-12-12T14:04:00Z",
                     lineup_fingerprint=board.fingerprint(fixture), **changes)
                for side in ("home", "away") for name in fixture[side + "_players"]]

    def priced(self, rows):
        out = self.data / "bundesliga"
        out.mkdir(exist_ok=True)
        for name in (board.NEW_MODEL_FILE, "fair-odds-player-forecasts.json"):
            (out / name).write_text(json.dumps({"players": rows}), encoding="utf-8")
        for i, fixture in enumerate(self.official):
            codes = [11, 32, 34, 36, 38, 64, 66, 83, 85, 87, 105]
            for side in ("home", "away"):
                names = fixture[side + "_players"]
                fixture[side + "_formation"] = ""
                fixture[side + "_starters"] = [dict(name=n, role_group="GK" if j == 0 else "MID") for j, n in enumerate(names)]
                self.pitch[i][side].update(confirmed=True, type="standard", formation="4-2-3-1",
                                           starters=[dict(name=n, pos=c) for n, c in zip(names, codes)])
        return self.build(self.feed, hub=self.feed)[0]

    def test_pitch_positions_do_not_hide_the_price_of_the_same_eleven(self):
        # 26 Dec 2026: six of seven Premier League matches lost every fair price once PitchAPI's positions arrived.
        for fixture in self.official:
            fixture["home_formation"] = fixture["away_formation"] = ""
        fixture = self.official[0]
        shown = self.priced(self.forecast_rows(fixture))[fixture["home_team"]]
        self.assertEqual([t["formationSource"] for t in shown["teams"]], ["pitchapi", "pitchapi"])
        self.assertEqual([sum(p["modelProbability"] is not None for p in t["players"]) for t in shown["teams"]], [11, 11])

    def test_a_price_for_another_eleven_stays_hidden(self):
        for fixture in self.official:
            fixture["home_formation"] = fixture["away_formation"] = ""
        fixture = self.official[0]
        other = dict(fixture, home_players=["Someone Else"] + fixture["home_players"][1:])
        rows = [dict(r, lineup_fingerprint=board.fingerprint(other)) for r in self.forecast_rows(fixture)]
        shown = self.priced(rows)[fixture["home_team"]]
        self.assertFalse(any(p["modelProbability"] for t in shown["teams"] for p in t["players"]))

    def test_the_price_for_the_shown_eleven_wins_over_an_older_one_saved_after_it(self):
        for fixture in self.official:
            fixture["home_formation"] = fixture["away_formation"] = ""
        fixture = self.official[0]
        rows = self.forecast_rows(fixture)
        old = [dict(r, probability=0.1, lineup_fingerprint="older", allocation_status="expected_roster") for r in rows]
        shown = self.priced(rows + old)[fixture["home_team"]]
        self.assertEqual({p["modelProbability"] for t in shown["teams"] for p in t["players"]}, {0.2})

    def test_predicted_pitch_cannot_veto_two_confirmed_xis(self):
        self.assertEqual(self.official[0]["home_players"][0], "Ron-Robert Zieler")
        self.assertEqual(self.pitch[0]["home"]["starters"][0]["name"], "Marvin Schwäbe")
        self.assertTrue(all(p["home"]["type"] == p["away"]["type"] == "predicted" for p in self.pitch))
        fixtures, _ = self.build(self.feed, hub=self.feed)
        self.assertEqual([f["lineupStatus"] for f in fixtures.values()], ["confirmed", "confirmed"])
        self.assertEqual(fixtures["1. FC Köln"]["teams"][0]["players"][0]["name"], "Ron-Robert Zieler")

    def formation_capture(self, fixture, home="3-5-2", away="4-3-3", **changes):
        capture = dict(league="bundesliga", fixture_id=fixture["fixture_id"],
                       kickoff_utc=fixture["kickoff_utc"], match_id=77,
                       home_team=fixture["home_team"], away_team=fixture["away_team"],
                       home_team_id=100, away_team_id=200,
                       home_formation=home, away_formation=away)
        return dict(capture, **changes)

    def test_confirmed_formation_uses_saved_capture_then_private_feed_then_pitch(self):
        fixture = self.official[0]
        self.pitch[0] = corroborating_sheet(fixture, self.pitch[0])
        self.feed[0]["home"].update(formation="5-4-1", team_id=301)
        self.pitch[0]["home"].update(formation="4-4-2", team_id="t_home")
        self.pitch[0]["away"].update(formation="4-2-3-1", team_id="t_away")

        for saved, expected in (([self.formation_capture(fixture)], ["3-5-2", "4-3-3"]),
                                ([self.formation_capture(fixture, away="")], ["3-5-2", "4-2-3-1"]),
                                ([], ["5-4-1", "4-2-3-1"])):
            with self.subTest(expected=expected):
                results, _ = self.build(self.feed, saved)
                match = results["1. FC Köln"]
                self.assertEqual(match["lineupStatus"], "confirmed")
                self.assertEqual([team["formation"] for team in match["teams"]], expected)
                for side, team in zip(("home", "away"), match["teams"]):
                    self.assertEqual([row["name"] for row in team["players"]], fixture[side + "_players"])

    def test_formation_does_not_come_from_a_partial_or_mismatched_pitch_sheet(self):
        fixture = self.official[0]
        self.pitch[0]["home"].update(confirmed=True, type="confirmed", formation="3-5-2")
        fixtures, _ = self.build(self.feed, hub=self.feed)
        self.assertEqual(fixtures["1. FC Köln"]["lineupStatus"], "confirmed")
        self.assertEqual(fixtures["1. FC Köln"]["teams"][0]["formation"], "")

        self.pitch[0] = corroborating_sheet(fixture, self.pitch[0])
        self.pitch[0]["home"].update(formation="3-5-2", team_id="t_home")
        self.pitch[0]["fixture_id"] = "m_another_fixture"
        fixtures, _ = self.build(self.feed, hub=self.feed)
        self.assertEqual(fixtures["1. FC Köln"]["teams"][0]["formation"], "")

    def test_capture_needs_matching_fixture_and_team_ids_and_cannot_confirm_an_xi(self):
        fixture = self.official[0]
        fixture.update(home_fotmob_team_id=100, away_fotmob_team_id=200)
        for change in ({"fixture_id": "different"}, {"home_team_id": 200},
                       {"away_team": "Other team"}, {"kickoff_utc": "2026-12-12T15:30:00Z"}):
            with self.subTest(change=change):
                results, _ = self.build(self.feed, [self.formation_capture(fixture, **change)], hub=self.feed)
                match = results["1. FC Köln"]
                self.assertEqual(match["lineupStatus"], "confirmed")
                self.assertEqual([team["formation"] for team in match["teams"]], ["", ""])

        # Two matching confirmed XIs are still required. A confirmed capture
        # used exclusively for display metadata cannot provide a vote.
        results, _ = self.build(formations=[self.formation_capture(fixture)])
        self.assertEqual(results["1. FC Köln"]["lineupStatus"], "expected")
        self.assertEqual([team["formation"] for team in results["1. FC Köln"]["teams"]], ["", ""])

    def test_predicted_pitch_does_not_count_as_a_vote(self):
        fixtures, _ = self.build()
        self.assertEqual([f["lineupStatus"] for f in fixtures.values()], ["expected", "expected"])

    def test_any_confirmed_disagreement_is_logged_even_with_a_matching_pair(self):
        for side in ("home", "away"):
            self.pitch[0][side].update(confirmed=True, type="confirmed")
        fixtures, log = self.build(self.feed, hub=self.feed)
        self.assertEqual(fixtures["1. FC Köln"]["lineupStatus"], "confirmed")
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
        fixtures, _ = self.build(self.feed, hub=self.feed)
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
                            side: dict(team_id=event[side + "_team_id"], formation="3-4-2-1",
                                       players=[dict(name=name) for name in fixture[side + "_players"]],
                                       substitutes=[dict(name="Different bench")])
                            for side in ("home", "away")
                        })

        collected = collect(pairs, [], read, NOW)
        self.assertEqual(calls, ["/api/v2/events/", "/api/v2/events/1/lineups/", "/api/v2/events/2/lineups/"])
        self.assertEqual(collected[0]["fixture_id"], self.official[0]["fixture_id"])
        self.assertEqual(collected[0]["home"]["team_id"], events[0]["home_team_id"])
        fixtures, _ = self.build(collected, hub=self.feed)
        self.assertEqual(fixtures["1. FC Köln"]["teams"][0]["formation"], "3-4-2-1")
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
