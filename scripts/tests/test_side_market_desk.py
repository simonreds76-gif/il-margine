"""The desk's corners and cards file. Made-up odds only, no network."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import side_market_desk as desk

NOW = datetime(2030, 1, 2, 12, tzinfo=timezone.utc)
KICK = NOW + timedelta(hours=6)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def t(hours):
    return round((NOW - timedelta(hours=hours)).timestamp())


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("football-corners", "football-books"):
            (self.root / name).mkdir()

    def full(self, hours, *rows, cards=(), **extra):
        """One of the four full readings: rows of (line, over, under)."""
        at = NOW - timedelta(hours=hours)

        def pair(line, over, under, market="total_corners", **kw):
            return dict(dict(parent_id="1", home="Inter Milan", away="Côte Köln", league="Italy - Serie A",
                             kickoff=iso(KICK), market=market, line=line, over=over, under=under, max=500.0,
                             route="sharp feed", observed_at=iso(at)), **kw)

        data = dict(observed_at=iso(at), lines=[pair(*r, **extra) for r in rows],
                    cards=[pair(*r, market="total_cards") for r in cards])
        path = self.root / "football-corners" / f"{at:%Y-%m-%d}" / f"{at:%H%M%S}-000001.json.gz"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(gzip.compress(json.dumps(data).encode()))

    def quick(self, hours, rows, home="Inter", away="FC Koln", kickoff=KICK):
        """One 15-minute save: rows of (book, line, side, odds)."""
        at = NOW - timedelta(hours=hours)
        folder = self.root / "football-books"
        (folder / "matches.json").write_text(json.dumps({"77": dict(home=home, away=away, league="Serie A", kickoff=iso(kickoff))}))
        path = folder / f"{at:%Y-%m-%d}" / f"{at:%H%M%S}.jsonl.gz"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(gzip.compress("\n".join(json.dumps(dict(
            event_id=77, market="total_corners", bookmaker_slug=b, line=line, outcome=side, decimal_odds=odds,
            updated_at=iso(at - timedelta(minutes=10)), observed_at=iso(at))) for b, line, side, odds in rows).encode()))

    def build(self):
        return desk.build(self.root, NOW.timestamp())

    def test_opening_now_and_the_drop(self):
        self.full(24, (9.5, 2.1, 1.75), (10.5, 2.6, 1.5))
        self.full(3, (9.5, 1.9, 1.92), (10.5, 2.3, 1.62))
        data = self.build()
        row = data["rows"][0]
        self.assertEqual((row["market"], row["lead"], row["main"], row["max"]), ("corners", 9.5, [9.5, 9.5], 500))
        line = row["lines"][0]
        self.assertEqual((line["open"], line["now"], line["opened"], line["changed"]), ([2.1, 1.75], [1.9, 1.92], t(24), t(3)))
        self.assertAlmostEqual(line["fair"][0], 0.454, delta=0.003)
        self.assertAlmostEqual(line["fair"][1], 0.503, delta=0.003)
        self.assertEqual(line["books"]["pinnacle"]["over"], [[t(24), 2.1], [t(3), 1.9]])
        self.assertEqual((data["full"], data["quick"]), (t(3), 0))

    def test_the_biggest_stake_at_the_opening_and_now(self):
        self.full(24, (9.5, 2.1, 1.75), (10.5, 2.6, 1.5))
        self.full(12, (9.5, 2.0, 1.82))
        self.full(3, (9.5, 1.9, 1.92), max=2500.0)
        row = self.build()["rows"][0]
        self.assertEqual(row["stakes"], [[t(24), 500.0], [t(3), 2500.0]])
        self.assertEqual((row["max"], row["currency"]), (2500.0, "USD"))
        self.quick(1, [("pinnacle", 8.5, "over", 1.95), ("pinnacle", 8.5, "under", 1.87)], home="Genoa", away="Pisa")
        other = next(r for r in self.build()["rows"] if r["home"] == "Genoa")
        self.assertEqual((other["stakes"], other["max"], other["currency"]), ([], None, "USD"))

    def test_cards_are_a_row_of_their_own(self):
        self.full(3, (9.5, 1.9, 1.92), cards=[(4.5, 2.0, 1.8)])
        self.assertEqual([(r["market"], r["lead"]) for r in self.build()["rows"]], [("cards", 4.5), ("corners", 9.5)])

    def test_the_headline_covers_the_whole_move_when_the_main_line_changes(self):
        self.full(24, (9.0, 1.9, 1.9), (9.5, 2.1, 1.75), (10.0, 2.4, 1.6))
        self.full(3, (9.5, 1.7, 2.2), (10.0, 1.85, 1.98), (10.5, 1.95, 1.88))
        row = self.build()["rows"][0]
        self.assertEqual((row["main"], row["lead"]), ([9.0, 10.5], 10.0))
        self.assertEqual({r["line"]: r["current"] for r in row["lines"]}, {9.0: False, 9.5: True, 10.0: True, 10.5: True})

    def test_the_two_feeds_make_one_match_with_uk_books(self):
        self.full(24, (9.5, 2.1, 1.75))
        self.quick(2, [("pinnacle", 9.5, "over", 1.95), ("pinnacle", 9.5, "under", 1.87), ("paddypower", 9.5, "OVER", 2.05),
                       ("snai", 9.5, "over", 2.2)])
        rows = self.build()["rows"]
        self.assertEqual(len(rows), 1)
        line = rows[0]["lines"][0]
        self.assertEqual((rows[0]["home"], line["now"], set(line["books"])), ("Inter Milan", [1.95, 1.87], {"pinnacle", "paddypower"}))

    def test_a_common_word_in_two_names_does_not_link_or_split_a_match(self):
        self.full(5, (9.5, 2.0, 1.8), home="Carlisle United", away="Hartlepool United")
        self.full(4, (9.5, 2.0, 1.8), home="Sutton United", away="Southend United", parent_id="2")
        pin = [("pinnacle", 9.5, "over", 1.95), ("pinnacle", 9.5, "under", 1.87)]
        self.quick(1, pin, home="Carlisle United", away="Hartlepool United")
        rows = self.build()["rows"]
        self.assertEqual(sorted(r["id"] for r in rows), ["p1", "p2"])
        self.assertEqual({r["id"]: r["lines"][0]["now"][0] for r in rows}, {"p1": 1.95, "p2": 2.0})
        self.quick(1, pin, home="Woking United", away="Barrow United")
        self.assertEqual(sorted(r["id"] for r in self.build()["rows"]), ["b77", "p1", "p2"])

    def test_a_match_only_the_second_feed_has_stays_on_its_own(self):
        self.full(24, (9.5, 2.1, 1.75))
        self.quick(2, [("pinnacle", 8.5, "over", 1.95), ("pinnacle", 8.5, "under", 1.87)], home="Genoa", away="Pisa")
        self.assertEqual({r["home"] for r in self.build()["rows"]}, {"Inter Milan", "Genoa"})

    def test_old_matches_and_readings_after_kick_off_are_left_out(self):
        self.quick(30, [("pinnacle", 8.5, "over", 1.95), ("pinnacle", 8.5, "under", 1.87)], kickoff=NOW - timedelta(hours=25))
        self.assertEqual(self.build()["rows"], [])
        self.quick(30, [("pinnacle", 8.5, "over", 1.95), ("pinnacle", 8.5, "under", 1.87)], kickoff=NOW - timedelta(hours=5))
        self.quick(4, [("pinnacle", 8.5, "over", 1.2)], kickoff=NOW - timedelta(hours=5))
        self.assertEqual(self.build()["rows"][0]["lines"][0]["now"], [1.95, 1.87])

    def test_one_side_alone_and_an_empty_archive_give_no_row(self):
        self.assertEqual(self.build()["rows"], [])
        self.quick(2, [("pinnacle", 8.5, "over", 1.95), ("paddypower", 8.5, "under", 1.87)])
        self.assertEqual(self.build()["rows"], [])


if __name__ == "__main__":
    unittest.main()
