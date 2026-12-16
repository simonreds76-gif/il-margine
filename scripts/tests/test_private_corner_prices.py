"""Synthetic fixtures only. No network or saved prices needed."""
import copy
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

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

    def test_wrong_sport(self):
        with self.assertRaises(ValueError):
            c.extract(dict(sport_id=2, events=[]), T)

    def test_single_read_and_no_dump(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(c.os.environ, {
                "FEED_URL": "https://example.invalid", "FEED_ACCESS": "fake-test-value"
        }), patch.object(c.urllib.request, "build_opener") as opener:
            response = MagicMock(status=200, headers={"Content-Encoding": "gzip", "X-RateLimit-Remaining":"877"})
            data = board()
            for event in data["events"]:
                event["starts"] = "2099-01-01T00:00:00Z"
            data["events"][0]["unrelated"] = "ignored"
            response.read.return_value = gzip.compress(json.dumps(data).encode())
            client = opener.return_value
            client.open.return_value = response
            info = {}
            snap = c.read_sharp(info)
            self.assertEqual(info["remaining"],877)
            self.assertTrue(snap["lines"])
            c.store(Path(folder), snap)
            client.open.assert_called_once()
            request = client.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://example.invalid/kit/v1/prematch/fixtures?sport_id=1")
            path, = list(Path(folder).rglob("*.gz"))
            raw = gzip.decompress(path.read_bytes())
            self.assertNotIn(b"fake-test-value", raw)
            self.assertNotIn(b"ignored", raw)
            self.assertIsNone(c.NoRedirect().redirect_request(None))

    def test_one_failure_no_retry(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(c.os.environ, {
                "FEED_URL": "https://example.invalid", "FEED_ACCESS": "fake-test-value"
        }), patch.object(c.urllib.request, "build_opener") as opener:
            client = opener.return_value
            client.open.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                c.read_sharp()
            client.open.assert_called_once()
            self.assertFalse(list(Path(folder).iterdir()))


if __name__ == "__main__":
    unittest.main()
