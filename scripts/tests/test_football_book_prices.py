"""Regression tests for full pre-match snapshots. No credentials or network."""
import gzip
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_book_prices as fb

NOW = datetime(2026, 12, 12, 15, 0, 5, tzinfo=timezone.utc)


def fixture(event=1, hours=3, status="upcoming"):
    return dict(id=event, status=status, event_date=(NOW + timedelta(hours=hours)).isoformat())


def quote(event=1, **fields):
    return dict({"event_id": event, "market": "1x2", "outcome": "HOME", "bookmaker_slug": "pinnacle",
                 "decimal_odds": "2.00", "is_live": False, "updated_at": "2026-12-11T15:00:00Z"}, **fields)


class Feed:
    def __init__(self):
        self.events = [fixture()]
        self.prices = {1: [quote()]}
        self.calls = []
        self.pages = {}

    def __call__(self, path, params):
        self.calls.append((path, params.copy()))
        event = params.get("event_id")
        token = params.get("cursor") or str(params.get("offset", ""))
        if (event, token) in self.pages:
            return self.pages[event, token]
        return 200, {"results": self.events if event is None else self.prices[event], "next": None}


class Capture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.state = self.folder / "state.json"
        self.feed = Feed()

    def capture(self, minutes=0, **kwargs):
        now = NOW + timedelta(minutes=minutes)
        receipt = fb.run(self.feed, self.folder, now, **kwargs)
        path = self.folder / now.strftime("%Y-%m-%d/%H%M%S.jsonl.gz")
        rows = list(map(json.loads, gzip.decompress(path.read_bytes()).splitlines())) if path.exists() else []
        self.assertEqual(receipt["rows"], len(rows))
        return rows, receipt

    def test_team_names_are_kept_without_extra_reads(self):
        self.feed.events = [dict(fixture(), home_team="North", away_team={"name": "South"}, league={"name": "Cup"})]
        self.capture()
        self.assertEqual(len(self.feed.calls), 2)
        names = self.folder / "matches.json"
        self.assertEqual(json.loads(names.read_text())["1"],
                         dict(home="North", away="South", league="Cup", kickoff="2026-12-12T18:00:05Z"))
        self.feed.events = [dict(fixture(2, hours=30), league_id=4)]
        self.feed.prices[2] = [quote(2)]
        self.capture(15)
        self.assertEqual(set(json.loads(names.read_text())), {"1", "2"})
        self.assertEqual(json.loads(names.read_text())["2"]["league"], "Italy - Serie A")
        self.capture(60 * 48)
        self.assertNotIn("1", json.loads(names.read_text()))

    def test_legacy_state_first_sight_then_only_price_changes(self):
        self.state.write_text(json.dumps(dict(last_start="2026-12-11T00:00:00Z")))
        rows, receipt = self.capture(clock=lambda: NOW + timedelta(seconds=7))
        self.assertEqual(receipt["requests"], 2)
        self.assertEqual(rows, [dict(quote(), observed_at="2026-12-12T15:00:12Z", capture_method="overlap_diff",
                                    feed_delay_minutes=15)])
        self.assertEqual(self.feed.calls[-1][1]["updated_after"], "2026-12-10T23:30:00Z")
        self.feed.prices[1] = [quote(decimal_odds=2, updated_at="later", movement="SHORTENING")]
        self.assertEqual(self.capture(15)[0], [])
        self.assertFalse((self.folder / "2026-12-12/151505.jsonl.gz").exists())
        self.feed.prices[1] = [quote(decimal_odds=1.95), quote(outcome="DRAW")]
        self.assertEqual(len(self.capture(30)[0]), 2)
        self.assertEqual(self.capture(45)[0], [])
        for path, p in self.feed.calls:
            self.assertNotIn("league_id", p)
            if path == "/api/v2/odds/":
                self.assertIn("updated_after", p)
                self.assertEqual(p["is_live"], "false")
                self.assertEqual(p["event_id"], 1)
            else:
                self.assertNotIn("updated_after", p)

    def test_overlap_is_relative_to_actual_previous_start_even_after_gaps(self):
        self.capture()
        self.assertEqual(self.feed.calls[-1][1]["updated_after"], "2026-12-12T14:15:05Z")
        self.assertEqual(self.feed.calls[0][0], "/api/v2/events/")
        self.feed.prices[1] = [quote(decimal_odds="2.20")]
        self.assertEqual(len(self.capture(52)[0]), 1)
        self.assertEqual(self.feed.calls[-1][1]["updated_after"], "2026-12-12T14:30:05Z")
        self.assertEqual(self.capture(61)[0], [])
        self.assertEqual(self.feed.calls[-1][1]["updated_after"], "2026-12-12T15:22:05Z")

    def test_offset_then_cursor_keep_scope_and_ignore_unrelated_url_parameters(self):
        self.state.write_text(json.dumps(dict(last_start="2026-12-12T14:45:00Z")))
        self.feed.pages = {
            (None, ""): (200, dict(results=[fixture()], next="?limit=200&offset=200")),
            (None, "200"): (200, dict(results=[fixture(2)], next=None)),
            (1, ""): (200, dict(results=[quote()], next="https://invalid.example/?offset=200&event_id=9")),
            (1, "200"): (200, dict(results=[quote(outcome="AWAY")], next="?cursor=a%2Bb")),
            (1, "a+b"): (200, dict(results=[quote(outcome="DRAW")], next=None)),
        }
        self.feed.prices[2] = [quote(2)]
        rows, receipt = self.capture()
        self.assertEqual((len(rows), receipt["requests"]), (4, 6))
        self.assertTrue(all(path in ("/api/v2/events/", "/api/v2/odds/") for path,_ in self.feed.calls))
        self.assertTrue(all(not ("cursor" in p and "offset" in p) for _, p in self.feed.calls))
        self.assertEqual({p["updated_after"] for _,p in self.feed.calls if "event_id" in p}, {"2026-12-12T14:15:00Z"})

    def test_scope_and_identity(self):
        self.feed.events = [fixture(1), fixture(2, 48), fixture(3, 48.001), fixture(4, 0),
                            fixture(5, -1), fixture(6, 2, "postponed"), fixture(7, 2, "live")]
        self.feed.prices[1] = [quote(), quote(), quote(bookmaker={"slug": "sisal"}), quote(is_live=True),
                               quote(market="btts"), quote(bookmaker_slug="other"), quote(decimal_odds=None),
                               quote(market="asian_handicap", line=0.25), quote(market="asian_handicap", line=-0.25)]
        self.feed.prices[2] = [quote(2)]
        rows, receipt = self.capture()
        self.assertEqual((len(rows), receipt["requests"]), (5, 3))
        self.assertEqual(len(fb.MARKETS), 6)
        self.assertEqual(len(fb.BOOKS), 25)
        self.feed.prices[1][-1]["line"] = "-0.250"
        self.feed.prices[3] = [quote(3)]  # Enters the rolling window on the next run.
        self.assertEqual([r["event_id"] for r in self.capture(15)[0]], [3])

    def test_partial_failure_keeps_baseline_and_other_matches_continue(self):
        self.capture()
        self.feed.events.append(fixture(2))
        self.feed.prices[2] = [quote(2)]
        self.feed.pages[1, ""] = (200, dict(results=[quote(decimal_odds=3)], next="?offset=200"))
        self.feed.pages[1, "200"] = (500, {})
        rows, receipt = self.capture(15)
        self.assertEqual([r["event_id"] for r in rows], [2])
        self.assertTrue(receipt["failed"])
        self.feed.pages.clear()
        self.assertEqual(self.capture(30)[0], [])
        cutoffs = {p["event_id"]: p["updated_after"] for _, p in self.feed.calls[-2:]}
        self.assertEqual(cutoffs, {1: "2026-12-12T14:30:05Z", 2: "2026-12-12T14:45:05Z"})

    def test_all_failed_repeated_paging_or_incomplete_discovery_preserves_state(self):
        self.capture()
        prior = self.state.read_bytes()
        for scope in (None, 1):
            for response in ((500, {}), (200, dict(results=[], next="?offset=200")),
                             (200, dict(results=[], next="https://invalid.example/?unknown=1"))):
                self.feed.pages = {(scope, ""): response, (scope, "200"): response}
                with self.assertRaises(fb.SourceError):
                    self.capture(15)
                self.assertEqual(self.state.read_bytes(), prior)

    def test_kickoff_during_fetch_is_excluded(self):
        self.assertEqual(self.capture(clock=lambda: NOW + timedelta(hours=3))[0], [])

    def test_incomplete_discovery_does_not_prune_current_prices(self):
        self.capture()
        prior = self.state.read_bytes()
        self.feed.pages[None, ""] = (200, dict(results=[fixture(2)], next="?offset=200"))
        self.feed.pages[None, "200"] = (500, {})
        with self.assertRaises(fb.SourceError):
            self.capture(15)
        self.assertEqual(self.state.read_bytes(), prior)

    def test_second_page_observation_time_and_unknown_league(self):
        self.feed.events = [dict(fixture(), league_id=9999)]
        self.feed.pages[1, ""] = (200, dict(results=[quote()], next="?offset=200"))
        self.feed.pages[1, "200"] = (200, dict(results=[quote(outcome="DRAW")], next=None))
        times = iter([NOW, NOW + timedelta(seconds=1), NOW + timedelta(seconds=4)])
        rows, _ = self.capture(clock=lambda: next(times))
        self.assertEqual([r["observed_at"] for r in rows], ["2026-12-12T15:00:06Z", "2026-12-12T15:00:09Z"])

    def test_silent_deltas_preserve_prices_until_fixture_leaves_window(self):
        self.capture()
        self.feed.prices[1] = []
        self.assertEqual(self.capture(15)[0], [])
        self.feed.prices[1] = [quote()]
        self.assertEqual(self.capture(30)[0], [])
        self.feed.events = []
        self.capture(45)
        self.assertEqual(json.loads(self.state.read_text())["prices"], {})

    def test_partial_market_update_does_not_forget_other_outcomes(self):
        self.feed.prices[1] = [quote(), quote(outcome="AWAY", decimal_odds=3)]
        self.capture()
        self.feed.prices[1] = [quote(decimal_odds=1.9), quote(decimal_odds=1.9)]
        self.assertEqual(len(self.capture(15)[0]), 1)
        self.feed.prices[1] = [quote(outcome="AWAY", decimal_odds=3)]
        self.assertEqual(self.capture(30)[0], [])


class RunSummary(unittest.TestCase):
    def test_cli_logs_elapsed_seconds_with_counts(self):
        with (patch.object(fb, "client"), patch.object(fb, "run", return_value={"requests": 254, "rows": 1043}),
              patch.object(sys, "argv", ["collector", "archive"]),
              patch.object(fb.time, "monotonic", side_effect=[25.0, 529.5]),
              patch("sys.stdout", new=io.StringIO()) as log):
            fb.main()
        self.assertEqual(json.loads(log.getvalue().removeprefix("Football book prices: ")),
                         {"requests": 254, "rows": 1043, "duration_seconds": 504.5})

    def test_cli_reports_only_counts_when_connection_setup_fails(self):
        with (patch.object(fb, "client", side_effect=RuntimeError("private-address")),
              patch("sys.stdout", new=io.StringIO()) as log):
            with self.assertRaises(SystemExit) as error:
                fb.main()
            self.assertEqual(error.exception.code, 1)
            self.assertNotIn("private-address", log.getvalue())
            self.assertIn('"aborted": 1', log.getvalue())
            self.assertIn('"duration_seconds":', log.getvalue())


class RateLimit(unittest.TestCase):
    def test_rate_limited_run_stops_without_overwriting_any_prices(self):
        def refuse(path, params):
            if path.endswith("events/"):
                return 200, dict(results=[fixture(), fixture(2)]), 0
            if params["event_id"] == 1:
                return 200, dict(results=[quote()]), 0
            return 429, {}, 5

        get = fb.PacedClient(refuse, sleep=lambda _: None)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(fb.SourceError):
                fb.run(get, tmp, NOW)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertEqual(get.requests, 5)

    def test_requests_include_retries_respect_pacing_and_retry_after(self):
        ticks = [0.]
        starts = []
        def request(path, params):
            starts.append(ticks[0])
            if len(starts) == 1:
                return 429, {}, 2
            return 200, dict(results=[fixture()] if path.endswith("events/") else [quote()]), 0

        get = fb.PacedClient(request, timer=lambda: ticks[0], sleep=lambda seconds: ticks.__setitem__(0, ticks[0]+seconds))
        with tempfile.TemporaryDirectory() as tmp:
            receipt = fb.run(get, tmp, NOW)
        self.assertEqual(receipt["requests"], 3)
        self.assertGreaterEqual(starts[1]-starts[0], 2)
        self.assertGreaterEqual(starts[2]-starts[1], 0.25)

    def test_quota_failure_stops_without_retrying_early(self):
        get = fb.PacedClient(lambda *_: (429, {}, 6000))
        with self.assertRaises(fb.SourceError):
            get("/api/v2/events/", {})
        self.assertEqual(get.requests, 1)


if __name__ == "__main__":
    unittest.main()
