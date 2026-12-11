"""Counts-only check that the paid football plan returns every bookmaker by name (11 Dec 2026)."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_odds_plan_probe as probe

NOW = datetime(2026, 12, 11, 22, 0, tzinfo=timezone.utc)


def row(book, event=1, market="1x2", line=None, external=False, at="2026-12-11T21:50:00Z", **more):
    return dict(event_id=event, bookmaker=book, market=market, outcome="HOME", line=line, decimal_odds=2.0,
                external=external, updated_at=at, is_live=False, **more)


class Summary(unittest.TestCase):
    def test_named_books_mean_the_plan_is_active_and_sharps_are_counted(self):
        rows = [row("pinnacle"), row("pinnacle", market="asian_handicap", line=-0.25),
                row("pinnacle", market="asian_handicap", line=-0.5), row("sbo", event=2),
                row("sisal"), row("snai", event=2), row("bet365", external=True)]
        out = probe.summarise(rows, NOW)
        self.assertTrue(out["named_bookmakers"])
        self.assertEqual(out["bookmakers"], 5)
        self.assertEqual(out["sharp"]["pinnacle"], {"rows": 3, "matches": 1, "external_rows": 0,
                                                    "asian_handicap_lines": 2, "newest_minutes": 10})
        self.assertEqual(out["sharp"]["sbo"]["matches"], 1)
        self.assertEqual(out["italian"], {"sisal": 1, "snai": 1})
        self.assertEqual(out["external_books"], ["bet365"])

    def test_consensus_only_means_the_plan_is_not_active(self):
        out = probe.summarise([row("consensus"), row("consensus", event=2)], NOW)
        self.assertFalse(out["named_bookmakers"])
        self.assertEqual(out["bookmakers"], 0)

    def test_bookmaker_as_an_object_or_slug_field_is_read_the_same(self):
        out = probe.summarise([row({"slug": "pinnacle", "name": "Pinnacle"}), dict(row(None), bookmaker_slug="sbo")], NOW)
        self.assertEqual(sorted(out["sharp"]), ["pinnacle", "sbo"])


if __name__ == "__main__":
    unittest.main()
