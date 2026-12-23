import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as d
import odds_drop_worker as w


def uk(day, hour, minute=0, month=12):
    return datetime(2026, month, day, hour, minute, tzinfo=w.UK).timestamp()


class Store(dict):
    fail = False

    def put(self, bucket, name, raw):
        if self.fail:
            raise RuntimeError("storage request rejected")
        self[bucket, name] = json.loads(raw)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.db = d.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = Store()

    def move(self, at, new="1.90", event="evt_1"):
        with self.db:
            self.db.execute(
                "INSERT INTO moves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (at, "football", event, at + 9000, "nova88", "1x2", "full_time", "",
                 "home", "price", "2.00", new, 5.0, at - 5, at),
            )
            self.db.execute(
                "INSERT INTO chart_runs VALUES(?,?,?,?,?)",
                (json.dumps(["football", event, at]), at, at + 60, '{"home":"1.90"}', 1),
            )

    def saved(self, day):
        return self.store[w.STATE, f"archive/{day}.bin"]

    def test_a_betting_day_runs_from_five_to_five(self):
        self.assertEqual(w.betting_day(uk(23, 5))[0], "2026-12-23")
        self.assertEqual(w.betting_day(uk(24, 3, 30))[0], "2026-12-23")
        self.assertEqual(w.betting_day(uk(24, 5))[0], "2026-12-24")
        _, start, end = w.betting_day(uk(23, 12))
        self.assertEqual((start, end), (uk(23, 5), uk(24, 5)))

    def test_saves_the_day_hourly_and_keeps_every_change(self):
        self.move(uk(23, 9))
        self.assertTrue(w.archive(self.db, self.store, uk(23, 9, 1)))
        self.move(uk(23, 9, 30), "1.85")
        self.assertFalse(w.archive(self.db, self.store, uk(23, 9, 31)))
        self.assertTrue(w.archive(self.db, self.store, uk(23, 10, 2)))
        day = self.saved("2026-12-23")
        self.assertEqual(len(day["moves"]["rows"]), 2)
        self.assertEqual(len(day["chart_runs"]["rows"]), 2)
        self.assertEqual(day["moves"]["columns"][:3], ["poll", "sport", "event"])

    def test_the_finished_day_is_completed_next_morning(self):
        self.move(uk(23, 9))
        w.archive(self.db, self.store, uk(23, 22))
        self.move(uk(23, 22, 50))
        self.move(uk(24, 7, 1), event="evt_2")
        w.archive(self.db, self.store, uk(24, 7, 2))
        self.assertEqual(len(self.saved("2026-12-23")["moves"]["rows"]), 2)
        self.assertEqual(len(self.saved("2026-12-24")["moves"]["rows"]), 1)

    def test_a_late_start_never_overwrites_a_fuller_day(self):
        self.move(uk(23, 9))
        self.move(uk(23, 20))
        w.archive(self.db, self.store, uk(23, 22))
        # The rolling store has already dropped the morning by now.
        with self.db:
            self.db.execute("DELETE FROM moves WHERE poll<?", (uk(23, 12),))
        w.archive(self.db, self.store, uk(24, 12, 30))
        self.assertEqual(len(self.saved("2026-12-23")["moves"]["rows"]), 2)

    def test_a_storage_failure_never_stops_the_collector_and_is_retried(self):
        self.move(uk(23, 9))
        self.store.fail = True
        self.assertFalse(w.archive(self.db, self.store, uk(23, 9, 1)))
        self.store.fail = False
        self.assertTrue(w.archive(self.db, self.store, uk(23, 9, 3)))

    def test_every_scan_saves_before_old_rows_are_trimmed(self):
        import inspect

        source = inspect.getsource(w.cycle)
        self.assertLess(source.index("archive(db, store"), source.index("checkpoint(db, store)"))


class BoardSizeTests(unittest.TestCase):
    def pair(self, now):
        def row(at):
            return {"sport": "football", "event": "e", "kickoff": now + 9000, "book": "crown",
                    "market": "1x2", "period": "full_time", "line": "", "side": "home", "kind": "price",
                    "poll": at, "received": at, "old": "2.00", "new": "1.90", "drop": 5.123456,
                    "leaders": ["crown"], "books": ["crown"], "lag": None, "local_id": None, "uk": None}

        moves = [row(now - h * 3600) for h in range(23, 0, -1)]
        return {"football": {"moves": moves, "history": {}, "health": {}},
                "basketball": {"moves": [], "history": {}, "health": {}}}

    def test_unread_fields_are_dropped_and_the_day_stays_whole(self):
        now = uk(23, 18)
        out = json.loads(w.fitted(d.connect(":memory:"), self.pair(now), now))
        self.assertEqual(len(out["football"]["moves"]), 23)
        self.assertEqual(out["football"]["health"]["board_hours"], 24)
        m = out["football"]["moves"][0]
        self.assertFalse({"leaders", "books", "lag", "local_id", "uk"} & set(m))
        self.assertEqual(m["drop"], 5.123)

    def test_a_busy_day_shortens_the_view_instead_of_stopping_the_collector(self):
        from unittest.mock import patch

        now = uk(23, 18)
        whole = len(w.fitted(d.connect(":memory:"), self.pair(now), now))
        with patch.object(w, "BOARD_LIMIT", int(whole * 0.8)):
            out = json.loads(w.fitted(d.connect(":memory:"), self.pair(now), now))
        self.assertEqual(out["football"]["health"]["board_hours"], 18)
        self.assertEqual(len(out["football"]["moves"]), 18)


if __name__ == "__main__":
    unittest.main()
