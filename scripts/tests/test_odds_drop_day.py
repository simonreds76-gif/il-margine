import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as d
import odds_drop_worker as worker


def epoch(day, clock):
    return datetime.fromisoformat(day + "T" + clock).replace(tzinfo=UTC).timestamp()


class TestDay(unittest.TestCase):
    def setUp(self):
        self.db = d.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_london_hours_change_with_dst(self):
        for day, early, start, stop in [
            ("2026-12-20", 7, 9, 23),
            ("2026-07-21", 6, 8, 22),
        ]:
            base = epoch(day, "00:00")
            self.assertEqual(
                worker.window(base + start * 3600),
                tuple(base + n * 3600 for n in [early, start, stop]),
            )
            self.assertEqual(worker.allowance(self.db, base + early * 3600 - 1), 0)
            self.assertEqual(worker.allowance(self.db, base + early * 3600), 320)
            self.assertEqual(worker.allowance(self.db, base + start * 3600), 4500)
            # The day stops at 23:00 UK; the basketball night window takes over.
            self.assertEqual(worker.allowance(self.db, base + stop * 3600), worker.NIGHT)
            self.assertEqual(worker.allowance(self.db, base + (stop + 4.5) * 3600), 0)

    def test_night_window_is_basketball_only_and_capped(self):
        for day, hour in [("2026-12-20", 23), ("2026-07-20", 22)]:
            base = epoch(day, "00:00")
            begin = base + hour * 3600
            end = begin + 4.5 * 3600
            for t in (begin, begin + 3600, end - 1):
                self.assertEqual(worker.night(t), (begin, end))
            for t in (begin - 1, end):
                self.assertIsNone(worker.night(t))
            self.assertEqual(worker.allowance(self.db, begin + 60), worker.NIGHT)
            self.assertEqual(worker.deadline(begin + 60), end)
            self.assertEqual(worker.sports(begin + 60), ("basketball",))
            self.assertEqual(worker.sports(base + 12 * 3600), tuple(d.MARKETS))
        t = epoch("2026-12-20", "23:30")
        with self.db:
            self.db.executemany("insert into calls values(?,?,?)", [(t - 600, "n", 200)] * 200)
        self.assertEqual(worker.allowance(self.db, t), worker.NIGHT - 200)
        with self.db:
            self.db.executemany("insert into calls values(?,?,?)", [(t - 40000, "d", 200)] * 4290)
        self.assertEqual(worker.allowance(self.db, t), 10)
        # A night pace spreads the allowance over four and a half hours.
        self.assertGreaterEqual(worker.cadence(3, False, night=True), 3 * 16200 // worker.NIGHT)

    def test_early_allowance_cannot_cannibalise_core(self):
        t = epoch("2026-12-20", "08:00")
        with self.db:
            self.db.executemany(
                "insert into calls values(?,?,?)", [(t - 500, "old", 200)] * 316
            )
        self.assertEqual(worker.allowance(self.db, t), 4)
        self.assertEqual(worker.allowance(self.db, t + 3600), 4184)
        with self.db:
            self.db.executemany(
                "insert into calls values(?,?,?)", [(t - 40000, "old", 200)] * 4100
            )
        self.assertEqual(worker.allowance(self.db, t), 0)

    def test_crash_debits_unfinished_reservation_only_once(self):
        t = epoch("2026-12-20", "10:00")
        m = {"at": t, "reserved": 40, "parent": 0}
        self.assertTrue(worker.recover(self.db, m, t + 50))
        self.assertFalse(worker.recover(self.db, m, t + 51))
        self.assertEqual(
            self.db.execute("select count(*) from calls").fetchone()[0], 40
        )
        self.assertEqual(
            self.db.execute("select count(*) from sweeps").fetchone()[0], 2
        )
        self.assertGreaterEqual(d.next_start(self.db), t + 140)

    def test_pacing_and_boundaries(self):
        self.assertEqual(worker.cadence(22, False), 285)
        self.assertEqual(worker.cadence(27, False), 349)
        self.assertEqual(worker.cadence(22, True), 495)
        self.assertEqual(worker.cadence(1, False), 45)
        t = epoch("2026-12-20", "22:59")
        mark = []
        charge = worker.guard(self.db, mark.append, t, 4500, lambda: t)
        charge(t)
        self.assertEqual(mark[0]["reserved"], 40)
        with self.assertRaises(d.Stop):
            charge(t + 60)

    def test_rolling_cap_over_two_days(self):
        first = epoch("2026-12-20", "07:00")
        t = first
        costs = [12, 22, 27, 18, 45, 33]
        i = 0
        while t < first + 172800:
            morning, start, stop = worker.window(t)
            if t >= stop or t < morning:
                t += 60
                continue
            n = costs[i % len(costs)]
            if worker.allowance(self.db, t) < n:
                t += 60
                continue
            with self.db:
                self.db.executemany(
                    "insert into calls values(?,?,?)",
                    [(t + j * 1.3, "fake", 200) for j in range(n)],
                )
            used = self.db.execute(
                "select count(*) from calls where at>?", (t - 86400,)
            ).fetchone()[0]
            self.assertLessEqual(used, 4500)
            t += worker.cadence(n, t < start)
            i += 1
        self.assertGreater(i, 250)

    def test_night_publish_uses_one_run_and_keeps_football_receipt(self):
        import json
        import tempfile
        from unittest.mock import Mock, patch

        from test_odds_drop import EVENT, entry, quote

        store = Mock()
        day = epoch("2026-12-22", "22:55")
        late = epoch("2026-12-22", "23:08")
        with tempfile.TemporaryDirectory() as tmp:
            for now in (day, late):
                def listing(db, sport, poll, date):
                    return [dict(EVENT, sport=sport, scheduled_at=d.iso(late + 7200))]

                def batch(db, path, **kwargs):
                    return {"data": [entry(now, quote(now))]}

                with (
                    patch.dict(d.os.environ, INFERSPORTS_API_KEY="unused"),
                    patch.object(d.time, "time", return_value=now),
                    patch.object(d, "discover", side_effect=listing),
                    patch.object(d, "request", side_effect=batch),
                    patch.object(d, "captures", return_value=[]),
                ):
                    d.sweep(self.db, None, sports=worker.sports(now))
                    worker.publish(self.db, store, Path(tmp))
            pair = json.loads(store.put.call_args.args[2])
            self.assertEqual(pair["football"]["run"]["poll"], late)
            self.assertEqual(pair["basketball"]["run"]["poll"], late)
            self.assertEqual(pair["football"]["health"]["at"], day)
            self.assertEqual(pair["basketball"]["health"]["at"], late)
            self.assertFalse(pair["football"]["run"]["scanned"])
            self.assertEqual(
                [r[0] for r in self.db.execute("SELECT sport FROM sweeps WHERE poll=?", (late,))],
                ["basketball"],
            )

    def test_two_automatic_sweeps_survive_handoff(self):
        import json
        import tempfile
        from unittest.mock import patch

        from test_odds_drop import EVENT, entry, quote

        class MemoryStore:
            def __init__(self):
                self.files = {}

            def put(self, bucket, name, raw):
                self.files[bucket, name] = raw

            def read(self, bucket, name):
                return self.files[bucket, name]

            def remember(self, marker):
                self.put(worker.STATE, worker.INTENT, json.dumps(marker).encode())

        t = epoch("2026-12-20", "10:00")
        store = MemoryStore()
        original = worker.guard
        db = self.db
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for i in range(2):
                now = t + 100 * i

                def scan(conn, sport, poll, day, now=now):
                    d.reserve(conn, now, True, "events")
                    return [dict(EVENT, sport=sport, scheduled_at=d.iso(t + 3600))]

                def batch(conn, path, now=now, i=i, **kwargs):
                    d.reserve(conn, now, True, path)
                    return {"data": [entry(now, quote(now, 2 if not i else 1.8))]}

                with (
                    patch.dict(d.os.environ, INFERSPORTS_API_KEY="unused"),
                    patch.object(d.time, "time", return_value=now),
                    patch.object(d, "discover", side_effect=scan),
                    patch.object(d, "request", side_effect=batch),
                    patch.object(d, "captures", return_value=[]),
                    patch.object(
                        worker,
                        "guard",
                        side_effect=lambda db, save, t, limit, now=now: original(
                            db, save, t, limit, lambda: now
                        ),
                    ),
                ):
                    self.assertTrue(worker.cycle(db, store, path, True))
                    pair = json.loads(store.read(worker.DESK, worker.BOARD))
                    for sport in d.MARKETS:
                        self.assertEqual(pair[sport]["health"]["at"], now)
                        self.assertEqual(len(pair[sport]["moves"]), i)
                    if i == 0:
                        db = worker.restore(store, path / "restore.sqlite3")
                    else:
                        self.assertEqual(
                            db.execute("select count(*) from calls").fetchone()[0], 6
                        )
                        db.close()
