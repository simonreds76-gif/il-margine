import gzip
import json
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_private_corner_prices import c, T


class Routes(unittest.TestCase):
    def test_direct_lines_come_first_and_the_sharp_feed_adds_cards_and_every_match(self):
        private = Mock(side_effect=AssertionError)
        budget = {"spare": 2}
        found = c.choose(lambda: ([{"line": 8.5}], [{"status": "ok"}]), private, lambda: budget)
        self.assertEqual((found["private_status"], found["sharp"]["budget"]), ("unused", budget))
        done = c.settle(found, [{"line": 9.5}], [{"line": 4.5}])
        self.assertEqual([r["route"] for r in done["lines"]], ["direct"])
        self.assertEqual((done["all_corners"][0]["line"], done["cards"][0]["line"]), (9.5, 4.5))

    def test_sharp_feed_then_private_feed_when_direct_is_refused(self):
        def found():
            return c.choose(lambda: ([], [{"status": "http_403"}]), lambda: [{"line": 8}], lambda: {"spare": 1})

        self.assertFalse(found()["lines"])
        self.assertEqual(c.settle(found(), [{"line": 9}])["lines"][0]["route"], "sharp feed")
        done = c.settle(found())
        self.assertEqual((done["lines"][0]["route"], done["cards"]), ("private football feed", []))
        self.assertNotIn("spare", done)
        self.assertEqual(done["private_reads"], 0)

    def test_failed_read_keeps_refusal(self):
        result = c.settle(c.choose(lambda: ([], [{"status": "http_403"}]), lambda: [],
                                   lambda: {"spare": 0, "reason": "no_health"}))
        self.assertEqual(result["direct"][0]["status"], "http_403")
        self.assertFalse(result["lines"])
        self.assertFalse(result["sharp"]["attempted"])

    def test_same_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "2030-01-02"
            folder.mkdir()
            def save(slot, *rows):
                path = folder / (slot + ".jsonl.gz")
                path.write_bytes(gzip.compress(b"".join(json.dumps(row).encode() + b"\n" for row in rows)))
            row = dict(bookmaker_id=5, bookmaker_slug="sample", bookmaker_name="Sample", market="total_corners", event_id=123,
                       is_live=False, line=8.5, outcome="over", decimal_odds=1.91,
                       observed_at=c.stamp(T - timedelta(minutes=3)),
                       updated_at=c.stamp(T - timedelta(minutes=18)))
            under = dict(row, outcome="under")
            save("135700", row)
            save("135800", under)
            self.assertFalse(c.private_lines(Path(tmp), T))
            for change in [dict(event_id=456), dict(line=9), dict(is_live=True), dict(market="other"),
                           dict(bookmaker_id=99), dict(bookmaker_slug="wrong"), dict(observed_at=None), dict(decimal_odds=0),
                           dict(updated_at=c.stamp(T)), dict(observed_at=c.stamp(T+timedelta(minutes=1)))]:
                save("135700", row, dict(under, **change))
                self.assertFalse(c.private_lines(Path(tmp), T), change)
            save("135700", row, under)
            lines = c.private_lines(Path(tmp), T)
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["observed_at"], row["observed_at"])
            self.assertFalse(c.private_lines(Path(tmp), T+timedelta(minutes=31)))
            save("135800", dict(under, decimal_odds=1.88, observed_at=c.stamp(T-timedelta(minutes=2))))
            self.assertFalse(c.private_lines(Path(tmp), T))

    def test_direct_pairs(self):
        row = dict(league="a", home_team="North", away_team="South", line=8.5,
                   kickoff_iso=c.stamp(T+timedelta(minutes=1)), side="over", odds_decimal=1.9)
        under = dict(row, side="under")
        self.assertEqual(len(c.pair_direct([row, under], T)), 1)
        for rows in ([row], [row, under, row], [row, dict(under, line=9)]):
            self.assertFalse(c.pair_direct(rows, T))
        self.assertFalse(c.pair_direct([row, under], T+timedelta(minutes=1)))

    def test_window_is_named_once_and_held_for_the_run(self):
        with tempfile.TemporaryDirectory() as tmp, patch("corner_times.due", return_value=True):
            folder = Path(tmp)
            slot = c.window(T, folder)
            self.assertEqual(c.held(slot, T + timedelta(minutes=3)), slot)
            for late in (T - timedelta(minutes=1), T + timedelta(minutes=16), T + timedelta(days=1)):
                with self.assertRaises(ValueError):
                    c.held(slot, late)
            for bad in (None, "", "2030-01-02", slot + "/../x"):
                with self.assertRaises(ValueError):
                    c.held(bad, T)
            attempts = folder / str(T.date()) / "attempts"
            attempts.mkdir(parents=True)
            (attempts / (slot + ".json")).write_text("{}")
            self.assertIsNone(c.window(T + timedelta(minutes=15), folder))
            c.store(folder, {"observed_at": c.stamp(T), "window": slot, "lines": []})
            self.assertIsNotNone(c.window(T + timedelta(minutes=15), folder))
        with tempfile.TemporaryDirectory() as tmp, patch("corner_times.due", return_value=False):
            self.assertIsNone(c.window(T, Path(tmp)))

if __name__ == "__main__":
    unittest.main()
