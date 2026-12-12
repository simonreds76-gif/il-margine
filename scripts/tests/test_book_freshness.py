import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import book_freshness as f


class Reads(unittest.TestCase):
    def test_pages_keep_filters_and_ignore_foreign_urls(self):
        calls = []
        def get(path, params):
            calls.append((path, dict(params)))
            if len(calls) == 1:
                return 200, {"results": [1], "next": "https://invalid/other?page=2&event_id=888"}
            return 200, {"results": [2], "next": None}
        self.assertEqual(f.read(get, "/odds/", {"event_id": 1}), [1, 2])
        self.assertEqual(calls[1], ("/odds/", {"event_id": 1, "page": "2"}))

    def test_repeated_continuation_rejected(self):
        with self.assertRaises(f.Incomplete):
            f.read(lambda *_: (200, {"results": [1], "next": "?offset=100"}), "/odds/", {})

    def test_pick_one_per_league_then_fill_by_time(self):
        games = [(1, 3, 11), (2, 3, 22), (3, 4, 33), (4, 6, 44), (5, 4, 55), (6, 5, 66)]
        self.assertEqual(f.pick(games)[:5], [11, 33, 44, 66, 22])
