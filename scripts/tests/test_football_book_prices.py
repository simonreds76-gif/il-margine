"""Private 15-minute snapshot of per-bookmaker football prices (11 Dec 2026)."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_book_prices as fb

NOW = datetime(2026, 12, 11, 22, 0, 5, tzinfo=timezone.utc)


def row(book, event=1, market="1x2"):
    return {"event_id": event, "bookmaker": book, "market": market, "outcome": "HOME", "decimal_odds": 2.0}


class FakeGet:
    def __init__(self, pages, status=200):
        self.pages, self.status, self.calls = pages, status, []

    def __call__(self, path, params):
        self.calls.append(dict(params))
        key = (params["league_id"], params["market"], params.get("cursor") or "")
        body = self.pages.get(key, {"results": [], "next": None})
        return self.status, body


class Sweep(unittest.TestCase):
    def test_keeps_chosen_books_follows_pages_and_asks_only_for_changes(self):
        get = FakeGet({(1, "1x2", ""): {"results": [row("pinnacle"), row("somebook")], "next": "https://x/?cursor=abc&limit=200"},
                       (1, "1x2", "abc"): {"results": [row({"slug": "sisal"})], "next": None}})
        rows, calls = fb.sweep(get, leagues=(1,), markets=("1x2",), since="2026-12-11T21:45:00Z")
        self.assertEqual([fb.book(r) for r in rows], ["pinnacle", "sisal"])
        self.assertEqual(calls, 2)
        self.assertTrue(all(c["updated_after"] == "2026-12-11T21:45:00Z" and c["is_live"] == "false" for c in get.calls))

    def test_every_read_refused_stops_the_run(self):
        with self.assertRaises(fb.SourceError):
            fb.sweep(FakeGet({}, status=403), leagues=(1,), markets=("1x2",), since=None)

    def test_one_refused_league_and_market_is_skipped_and_named(self):
        class Mixed(FakeGet):
            def __call__(self, path, params):
                self.calls.append(dict(params))
                if params["market"] == "total_corners":
                    return 500, {}
                return 200, {"results": [row("pinnacle")], "next": None}
        failed = []
        rows, calls = fb.sweep(Mixed({}), leagues=(1,), markets=("1x2", "total_corners"), since=None, failed=failed)
        self.assertEqual(len(rows), 1)
        self.assertEqual(failed, ["1/total_corners:500"])


class Run(unittest.TestCase):
    def test_saves_changed_prices_and_the_next_run_starts_from_this_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            get = FakeGet({(1, "1x2", ""): {"results": [row("pinnacle"), row("bet365", event=2)], "next": None}})
            receipt = fb.run(get, folder, NOW, leagues=(1,), markets=("1x2",))
            self.assertEqual(receipt["rows"], 2)
            saved = folder / "2026-12-11" / "220005.jsonl.gz"
            self.assertEqual(len(gzip.decompress(saved.read_bytes()).decode().splitlines()), 2)
            self.assertEqual(json.loads((folder / "state.json").read_text())["last_start"], "2026-12-11T22:00:05Z")
            later = FakeGet({})
            fb.run(later, folder, datetime(2026, 12, 11, 22, 15, tzinfo=timezone.utc), leagues=(1,), markets=("1x2",))
            self.assertEqual(later.calls[0]["updated_after"], "2026-12-11T22:00:05Z")

    def test_nothing_changed_writes_no_file_but_moves_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fb.run(FakeGet({}), folder, NOW, leagues=(1,), markets=("1x2",))
            self.assertFalse((folder / "2026-12-11").exists())
            self.assertIn("last_start", json.loads((folder / "state.json").read_text()))

    def test_a_failed_run_keeps_the_old_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "state.json").write_text(json.dumps({"last_start": "2026-12-11T21:45:00Z"}))
            with self.assertRaises(fb.SourceError):
                fb.run(FakeGet({}, status=500), folder, NOW, leagues=(1,), markets=("1x2",))
            self.assertEqual(json.loads((folder / "state.json").read_text())["last_start"], "2026-12-11T21:45:00Z")


if __name__ == "__main__":
    unittest.main()


class AllLeagues(unittest.TestCase):
    def test_default_asks_every_league_without_a_league_filter(self):
        calls = []

        def get(path, params):
            calls.append(dict(params))
            return 200, {"results": [row("pinnacle")], "next": None}

        rows, n = fb.sweep(get, markets=("1x2",), since="2026-12-12T11:00:00Z")
        self.assertEqual(n, 1)
        self.assertNotIn("league_id", calls[0])
        self.assertEqual(calls[0]["updated_after"], "2026-12-12T11:00:00Z")
