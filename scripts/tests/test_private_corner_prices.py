"""Synthetic fixtures only. No network or saved prices needed."""
import copy
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import private_corner_prices as c

T = datetime(2030, 1, 2, 14, tzinfo=timezone.utc)


def board():
    match = dict(sport_id=1, event_type="prematch", event_id=101, starts="2030-01-02T15:00:00Z",
                 home="North", away="South", league_name="Example", league_id=7, status="pending")
    odds = {"9.5": dict(points=9.5, over=1.91, under=1.99, max=125)}
    match["periods"] = {"num_0": dict(number=0, status="open", totals=odds)}
    child = copy.deepcopy(match)
    child.update(home="North (Corners)", away="South (Corners)", league_name="Example Corners",
                 event_id=202, parent_id=101, is_have_odds=True)
    return dict(sport_id=1, events=[match, child])


class PrivateCorners(unittest.TestCase):
    def test_exact_pair(self):
        result = c.extract(board(), T)
        self.assertEqual(len(result["lines"]), 1)
        row = result["lines"][0]
        self.assertEqual((row["parent_id"], row["event_id"], row["line"], row["over"], row["under"],
                          row["max"]), ("101", "202", 9.5, 1.91, 1.99, 125))
        self.assertEqual(result["observed_at"], "2030-01-02T14:00:00Z")

    def test_ignore_unrelated_data(self):
        data = board()
        data["events"][1]["private_field"] = "do not persist"
        data["events"][1]["periods"]["num_1"] = data["events"][1]["periods"]["num_0"]
        data["events"][1]["periods"]["num_0"]["team_total"] = {"away": {"points": 4.5}}
        result = c.extract(data, T)
        self.assertEqual(len(result["lines"]), 1)
        self.assertNotIn("do not persist", json.dumps(result))
        self.assertNotIn("team_total", json.dumps(result))

    def test_reject(self):
        for changes in [dict(home="North"), dict(away="Other (Corners)"), dict(event_type="live"),
                        dict(starts=T.isoformat()), dict(starts="2030-01-02T15:01:00Z"),
                        dict(parent_id=999), dict(status="cancelled"), dict(is_have_odds=False),
                        dict(sport_id=2), dict(periods={}), dict(event_id=101), dict(is_suspended=True)]:
            data = board()
            data["events"][1].update(changes)
            self.assertFalse(c.extract(data, T)["lines"], changes)

    def test_bad_price_or_period(self):
        for changes in [dict(over=None), dict(under=1), dict(under=float("nan")),
                        dict(points=10), dict(suspended=True), dict(status="closed")]:
            data = board()
            data["events"][1]["periods"]["num_0"]["totals"]["9.5"].update(changes)
            self.assertFalse(c.extract(data, T)["lines"])
        for change in [dict(status="closed"), dict(number=1), dict(is_suspended=True)]:
            data = board()
            data["events"][1]["periods"]["num_0"].update(change)
            self.assertFalse(c.extract(data, T)["lines"])

    def test_unique_link(self):
        data = board()
        data["events"][1].pop("parent_id")
        self.assertTrue(c.extract(data, T)["lines"])
        data["events"].append(dict(data["events"][0], event_id=303))
        self.assertFalse(c.extract(data, T)["lines"])
        data = board()
        data["events"].append(dict(data["events"][1], event_id=404))
        self.assertFalse(c.extract(data, T)["lines"])

    def test_store_each_observation(self):
        with tempfile.TemporaryDirectory() as folder:
            a = c.store(Path(folder), c.extract(board(), T))
            b = c.store(Path(folder), c.extract(board(), T.replace(minute=15)))
            self.assertNotEqual(a, b)
            self.assertEqual(json.loads(gzip.decompress(a.read_bytes()))["lines"],
                             json.loads(gzip.decompress(b.read_bytes()))["lines"])
            with self.assertRaises(FileExistsError):
                c.store(Path(folder), c.extract(board(), T))
            for p in (a, b):
                self.assertTrue(c.verified(p))
            a.write_bytes(b"bad")
            self.assertFalse(c.verified(a))

    def test_cards_are_read_beside_corners(self):
        data = board()
        corners = c.extract(data, T)["lines"]
        cards = copy.deepcopy(data["events"][1])
        cards.update(home="North (Bookings)", away="South (Bookings)", league_name="Example Bookings", event_id=303)
        cards["periods"]["num_0"]["totals"] = {"4.5": dict(points=4.5, over=2.0, under=1.8, max=500)}
        data["events"].append(cards)
        result = c.extract(data, T)
        self.assertEqual(result["lines"], corners)
        self.assertEqual((result["corner_events"], result["card_events"]), (1, 1))
        row = result["cards"][0]
        self.assertEqual((row["market"], row["home"], row["league"], row["line"], row["over"], row["max"]),
                         ("total_cards", "North", "Example", 4.5, 2.0, 500))
        cards["away"] = "South (Corners)"
        self.assertFalse(c.extract(data, T)["cards"])

    def test_max_bet_comes_from_the_period_when_the_line_has_none(self):
        data = board()
        cards = copy.deepcopy(data["events"][1])
        cards.update(home="North (Bookings)", away="South (Bookings)", league_name="Example Bookings", event_id=303)
        period = cards["periods"]["num_0"]
        period["totals"] = {"4.5": dict(points=4.5, over=2.0, under=1.8)}
        period["meta"] = {"max_total": 250, "max_spread": 900, "note": "do not persist"}
        data["events"].append(cards)
        result = c.extract(data, T)
        self.assertEqual(result["cards"][0]["max"], 250)
        self.assertEqual(result["lines"][0]["max"], 125)
        self.assertEqual(result["card_fields"], ["max_spread", "max_total", "note", "over", "points", "under"])
        self.assertNotIn("do not persist", json.dumps(result))
        period["totals"]["4.5"]["max"] = 100
        self.assertEqual(c.extract(data, T)["cards"][0]["max"], 100, "the line's own figure comes first")
        del period["totals"]["4.5"]["max"]
        for value in (None, 0, "x", -5):
            period["meta"]["max_total"] = value
            self.assertNotIn("max", c.extract(data, T)["cards"][0], value)

    def test_wrong_sport(self):
        with self.assertRaises(ValueError):
            c.extract(dict(sport_id=2, events=[]), T)

    def request_board(self, status, body, info, content="application/json"):
        response = requests.Response()
        response.status_code = status
        response.headers.update({"Content-Type": content, "X-RateLimit-Remaining": "877"})
        response._content = body
        with patch.dict(c.os.environ, {"FEED_URL":"https://example.invalid/", "FEED_ACCESS":"test-only"}), \
             patch("requests.adapters.HTTPAdapter.send", return_value=response) as send, \
             patch("urllib.request.build_opener", side_effect=AssertionError):
            try:
                return c.read_sharp(info)
            finally:
                send.assert_called_once()
                request = send.call_args.args[0]
                self.assertEqual(request.method, "GET")
                self.assertEqual(request.url, "https://example.invalid/kit/v1/prematch/fixtures?sport_id=1")
                self.assertTrue(request.headers.get("x-portal-apikey") == "test-only")
                self.assertEqual(send.call_args.kwargs["timeout"], 25)
                for name in ("Accept", "Accept-Encoding", "User-Agent"):
                    self.assertEqual(request.headers[name], requests.utils.default_headers()[name])

    def test_single_read_and_no_dump(self):
        with tempfile.TemporaryDirectory() as folder:
            data = board()
            for event in data["events"]:
                event["starts"] = "2099-01-01T00:00:00Z"
            data["events"][0]["unrelated"] = "ignored"
            info = {}
            snap = self.request_board(200, json.dumps(data).encode(), info)
            self.assertEqual(info["remaining"], 877)
            self.assertTrue(snap["lines"])
            c.store(Path(folder), snap)
            path, = list(Path(folder).rglob("*.gz"))
            raw = gzip.decompress(path.read_bytes())
            self.assertNotIn(b"test-only", raw)
            self.assertNotIn(b"ignored", raw)

    def test_refusal_types_and_redaction(self):
        for body, content, kind, reason in (
            (b"<html>private text</html>", "text/html; charset=utf-8", "html", "unclassified"),
            (b'{"error":{"code":"rate_limited"},"message":"private text"}',
             "application/problem+json", "json", "rate_limited"),
            (b'{"code":"private text","remaining":703}', "application/json", "json", "unclassified"),
            (b"private text", "text/plain", "other", "unclassified"),
        ):
            info = {}
            with self.assertRaises(ValueError):
                self.request_board(403, body, info, content)
            self.assertEqual(info["status"], "http_403")
            self.assertEqual(info["response_type"], kind)
            self.assertEqual(info["reason"], reason)
            self.assertEqual(info["remaining"], 703 if b"703" in body else 877)
            self.assertNotIn("private", json.dumps(info))
            self.assertNotIn("test-only", json.dumps(info))

    def test_one_failure_no_retry_or_redirect(self):
        with patch.dict(c.os.environ, {"FEED_URL":"https://example.invalid", "FEED_ACCESS":"test-only"}), \
             patch("requests.get", side_effect=requests.Timeout()) as get, \
             patch("urllib.request.build_opener", side_effect=AssertionError):
            with self.assertRaises(requests.Timeout):
                c.read_sharp()
            get.assert_called_once()
            self.assertFalse(get.call_args.kwargs["allow_redirects"])



class EmptyWindows(unittest.TestCase):
    def empty(self, minute):
        return {"observed_at": c.stamp(T.replace(minute=minute)), "lines": [], "private_status": "no_recent_pair",
                "direct": [{"league": "epl", "stage": "list", "status": "http_403"}, {"calls": 1, "status": "no_pairs"}],
                "sharp": {"attempted": False, "budget": {"reason": "blocked_today", "spare": 0}}}

    def test_first_empty_window_of_the_day_gets_one_note_and_later_ones_stay_quiet(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            c.store(folder, c.extract(board(), T.replace(hour=10)))      # a window with prices earlier today
            first = self.empty(5)
            c.store(folder, first)
            self.assertEqual(c.empty_note(folder, first),
                             "direct http_403, no_pairs; private feed no_recent_pair; sharp feed blocked_today")
            second = self.empty(20)
            c.store(folder, second)
            self.assertIsNone(c.empty_note(folder, second))

    def test_a_window_with_prices_needs_no_note(self):
        with tempfile.TemporaryDirectory() as folder:
            snap = c.extract(board(), T)
            c.store(Path(folder), snap)
            self.assertIsNone(c.empty_note(Path(folder), snap))

    def test_note_text_has_codes_only(self):
        text = c.note_text("direct http_403; private feed no_recent_pair; sharp feed blocked_today", "2030-01-02T14:05:00Z")
        self.assertEqual(text, "Corners: no prices in the 14:05 UK window (direct http_403; private feed no_recent_pair; "
                               "sharp feed blocked_today). Later empty windows today stay quiet; reasons are saved privately.")
        with self.assertRaises(ValueError):
            c.note_text("https://x?key=abc", "2030-01-02T14:05:00Z")

    def test_workflow_no_longer_fails_on_an_empty_window(self):
        flow = (Path(__file__).resolve().parents[2] / ".github/workflows/private-football-corners.yml").read_text()
        self.assertNotIn("No paired lines", flow)
        self.assertIn("empty_note", flow)

if __name__ == "__main__":
    unittest.main()
