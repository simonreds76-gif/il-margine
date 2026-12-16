import gzip
import json
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_private_corner_prices import c, T


class Routes(unittest.TestCase):
    def test_no_desk_access_from_workflow(self):
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/private-football-corners.yml"
        text = workflow.read_text(encoding="utf-8")
        for name in ("TENNIS_", "FEED_ACCESS", "FEED_URL", "review_refusal", "sharp-feed-health"):
            self.assertNotIn(name, text)
        self.assertIn("private_corner_prices.py capture ", text)

    def test_capture_never_uses_desk_even_on_empty_or_invalid_archive(self):
        for fallback in ([], ValueError(), [{"line": 9}]):
            with self.subTest(fallback=fallback), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                env = dict(GITHUB_OUTPUT=str(root / "output"), RUNNER_TEMP=tmp,
                           REVIEW_CORNER_REFUSAL="true")
                secondary = Mock(side_effect=[fallback])
                with (patch.dict(c.os.environ, env), patch.object(c, "now", return_value=T),
                      patch.object(c, "direct", return_value=([], [{"status": "http_403"}])) as direct,
                      patch.object(c, "private_lines", secondary),
                      patch.object(c, "can_use_sharp", side_effect=AssertionError),
                      patch.object(c, "read_sharp", side_effect=AssertionError)):
                    c.main(["capture", tmp, "reader"])
                    c.main(["capture", tmp, "reader"])
                    direct.assert_called_once()
                    secondary.assert_called_once()
                receipt, = root.rglob("*.json.gz")
                self.assertTrue(c.verified(receipt))
                result = json.loads(gzip.decompress(receipt.read_bytes()))
                self.assertFalse(result["sharp"]["attempted"])
                self.assertEqual(result["direct"][0]["status"], "http_403")
                self.assertEqual(result["private_reads"], 0)
                self.assertEqual((root / "output").read_text().strip(), "save=yes")
                if isinstance(fallback, list) and fallback:
                    self.assertEqual(result["lines"][0]["route"], "private football feed")
                    self.assertFalse((root / "empty-corners").exists())
                else:
                    self.assertEqual(result["sharp"]["reason"], "reserved_for_desk")
                    self.assertTrue((root / "empty-corners").exists())

    def test_old_commands_cannot_spend_desk_allowance(self):
        with patch.object(c, "complete", side_effect=AssertionError):
            for cmd in ("plan", "complete", "alert"):
                with self.assertRaisesRegex(ValueError, "Unknown command"):
                    c.main([cmd, "unused", "unused"])

    def test_priority(self):
        for outcome, expected in [("ok", "direct"), ("http_403", "private football feed")]:
            results = [{"line": 8.5}]
            secondary = Mock(return_value=results)
            third = Mock(side_effect=AssertionError)
            result = c.choose(lambda: (results if outcome == "ok" else [], [{"status": outcome}]),
                              secondary, third)
            self.assertEqual(result["lines"][0]["route"], expected)
            self.assertEqual(secondary.call_count, int(outcome != "ok"))

    def test_only_last_fallback(self):
        result = c.choose(lambda: ([], [{"status": "http_403"}]), lambda: [],
                          lambda: ([{"line": 9}], {"attempted": True}))
        self.assertEqual(result["lines"][0]["route"], "sharp feed")
        self.assertEqual(result["direct"][0]["status"], "http_403")

    def test_failed_read_keeps_refusal(self):
        result = c.choose(lambda: ([], [{"status": "http_403"}]), lambda: [],
                          lambda: ([], {"attempted": False, "reason": "no_health"}))
        self.assertEqual(result["direct"][0]["status"], "http_403")
        self.assertEqual(result["private_reads"], 0)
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

    def test_window_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertIsNone(c.window(T.replace(hour=11), folder))
            self.assertIsNotNone(c.window(T, folder))
            c.store(folder, {"observed_at": c.stamp(T), "window": c.window(T, folder), "lines":[]})
            self.assertIsNone(c.window(T+timedelta(minutes=1), folder))

if __name__ == "__main__":
    unittest.main()
