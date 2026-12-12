import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import book_coverage_probe as probe


class Comparison(unittest.TestCase):
    def test_same_window_and_markets_with_no_private_values(self):
        calls = []

        def get(path, params):
            calls.append(dict(params))
            league = params.get("league_id", 1)
            return 200, {"results": [
                {"event_id": league, "bookmaker": "pinnacle", "market": params["market"],
                 "private": "secret-address", "updated_at": "2026-12-12T15:02:00Z"},
                {"event_id": 99, "bookmaker": "other"},
                {"event_id": 100, "bookmaker": "sisal", "updated_at": "2026-12-12T15:18:00Z"}]}

        result = probe.compare(get, "2026-12-12T15:00:00Z", "2026-12-12T15:15:00Z")
        self.assertEqual(len(calls), 36)
        self.assertEqual({c["updated_after"] for c in calls}, {"2026-12-12T15:00:00Z"})
        self.assertEqual({c.get("league_id") for c in calls}, {None, 1, 3, 4, 5, 6})
        self.assertEqual(result["unfiltered"]["rows"], 6)
        self.assertEqual(result["five"]["rows"], 30)
        self.assertEqual(result["five"]["events"], 5)
        self.assertEqual(result["missing_events"], 4)
        self.assertNotIn("secret-address", json.dumps(result))
        self.assertNotIn("pinnacle", json.dumps(result))
        self.assertEqual(result["missing_selections"], 24)
        self.assertEqual(result["missing_raw_events"], 4)
        self.assertEqual(result["epl"]["excluded_late"], 6)
        self.assertEqual(result["epl"]["excluded_books"], 6)
