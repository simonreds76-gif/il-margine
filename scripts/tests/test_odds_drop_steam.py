import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as d
import odds_drop_steam as s

T = 1_800_000_000
MIN = 60


class SteamTests(unittest.TestCase):
    def setUp(self):
        self.db = d.connect(":memory:")
        self.addCleanup(self.db.close)

    def move(self, book, at, old, new, side="home", quoted=None, event="evt_1", sport="football"):
        drop = 100 * (old - new) / old
        self.db.execute(
            "INSERT INTO moves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (at, sport, event, T + 9000, book, "1x2", "full_time", "", side,
             "price", str(old), str(new), drop, quoted if quoted is not None else at - 5, at),
        )

    def bilbao(self, t0=T):
        plan = {
            "macau": [(0, 1.93, 1.88), (2 * MIN, 1.88, 1.84)],
            "crown": [(1.7 * MIN, 1.91, 1.87), (3 * MIN, 1.87, 1.83)],
            "sbobet": [(2.4 * MIN, 1.94, 1.87), (4.5 * MIN, 1.87, 1.84)],
            "nova88": [(2.3 * MIN, 1.94, 1.91), (4 * MIN, 1.91, 1.85)],
        }
        for book, steps in plan.items():
            for at, old, new in steps:
                self.move(book, t0 + at, old, new)

    def test_several_books_together_make_one_wave_with_the_first_mover(self):
        self.bilbao()
        waves = s.waves(self.db, "football", 0)
        self.assertEqual(len(waves), 1)
        w = waves[0]
        self.assertEqual(w["leaders"], ["macau"])
        self.assertEqual(sorted(b["book"] for b in w["books"]), ["crown", "macau", "nova88", "sbobet"])
        self.assertTrue(3.5 < w["median"] < 5.5, w["median"])
        self.assertEqual(w["end"], T + 4.5 * MIN)
        delays = {b["book"]: b["after"] for b in w["books"]}
        self.assertEqual(delays["macau"], 0)
        self.assertEqual(delays["crown"], round(1.7 * MIN))

    def test_a_wave_is_priced_when_it_is_first_seen_not_at_its_deepest(self):
        # Three books drop 2.00 -> 1.94 together; minutes later they keep going to 1.80.
        for i, b in enumerate(("macau", "crown", "sbobet")):
            self.move(b, T + i * 20, 2.00, 1.94)
        for i, b in enumerate(("macau", "crown", "sbobet")):
            self.move(b, T + 300 + i * 20, 1.94, 1.80)
        waves = s.waves(self.db, "football", 0)
        self.assertEqual(len(waves), 1)
        w = waves[0]
        self.assertEqual(w["detected"], T + 40)
        self.assertEqual(w["price"], 1.94)  # what a bettor could see at the alert
        self.assertGreater(w["median"], 9)  # the full move is still reported
        self.assertEqual(w["end"], T + 340)

    def test_one_book_or_small_moves_are_not_waves(self):
        self.move("macau", T, 1.85, 1.65)
        for i, b in enumerate(("macau", "crown", "sbobet")):
            self.move(b, T + 3000 + i * 30, 2.0, 1.98, side="away")
        self.assertEqual(s.waves(self.db, "football", 0), [])

    def test_waves_an_hour_apart_and_books_that_tie(self):
        for t, old, new in ((1000, 2.2, 2.05), (4600, 2.05, 1.9)):
            for i, b in enumerate(("macau", "crown", "sbobet")):
                self.move(b, T + t + i * 40, old, new, quoted=T + t if i < 2 else T + t + 80)
        waves = s.waves(self.db, "football", 0)
        self.assertEqual(len(waves), 2)
        self.assertEqual(waves[0]["leaders"], ["crown", "macau"])

    def test_tally_is_kept_across_days_and_rebuilt_without_duplicates(self):
        self.bilbao(T)
        s.update(self.db, "football", T + 3600)
        s.update(self.db, "football", T + 3700)
        self.assertEqual(self.db.execute("SELECT count(*) FROM steam_waves").fetchone()[0], 1)
        # The moves leave the rolling store; the wave stays in the tally.
        self.db.execute("DELETE FROM moves")
        self.bilbao(T + 2 * d.DAY)
        report = s.update(self.db, "football", T + 2 * d.DAY + 3600)
        self.assertEqual(report["periods"]["all"]["waves"], 2)
        self.assertEqual(report["periods"]["day"]["waves"], 1)
        macau = next(b for b in report["periods"]["all"]["books"] if b["book"] == "macau")
        self.assertEqual((macau["led"], macau["followed"]), (2, 0))
        crown = next(b for b in report["periods"]["all"]["books"] if b["book"] == "crown")
        self.assertEqual((crown["led"], crown["followed"], crown["lag"]), (0, 2, round(1.7 * MIN)))
        self.assertEqual(report["since"], T + 4.5 * MIN)
        self.assertEqual(report["periods"]["all"]["books"][0]["book"], "macau")

    def test_sports_are_kept_apart(self):
        self.bilbao()
        s.update(self.db, "football", T + 3600)
        self.assertEqual(s.update(self.db, "basketball", T + 3600)["periods"]["all"]["waves"], 0)


if __name__ == "__main__":
    unittest.main()


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.db = d.connect(":memory:")
        self.addCleanup(self.db.close)
        self.t = SteamTests("test_sports_are_kept_apart")
        self.t.db = self.db

    def test_settlement_handles_quarter_lines_pushes_and_sides(self):
        st = s.settle
        self.assertEqual(st("1x2", "", "home", 2, 1, 2.0), 1.0)
        self.assertEqual(st("1x2", "", "draw", 2, 1, 3.4), -1.0)
        self.assertEqual(st("asian_handicap", "-0.5", "home", 1, 0, 1.9), 0.9)
        self.assertEqual(st("asian_handicap", "-0.5", "away", 1, 0, 1.9), -1.0)
        self.assertEqual(st("asian_handicap", "-1", "home", 1, 0, 1.9), 0.0)
        self.assertEqual(st("asian_handicap", "-0.75", "home", 1, 0, 2.0), 0.5)  # wins at -0.5, pushes at -1
        self.assertEqual(st("asian_handicap", "-0.25", "home", 0, 0, 2.0), -0.5)  # half lost, half pushed
        self.assertEqual(st("asian_handicap", "0.75", "away", 1, 2, 1.9), 0.45)  # the line is home's: away gives 0.75
        self.assertEqual(st("totals", "2.25", "over", 1, 1, 1.9), -0.5)
        self.assertEqual(st("totals", "2.75", "over", 2, 1, 2.0), 0.5)
        self.assertEqual(st("totals", "2.5", "under", 2, 1, 1.8), -1.0)

    def test_close_result_and_splits_by_leader(self):
        self.t.bilbao(T)  # home win, macau leads, kick-off at T+9000
        # Odds keep shortening after the wave, before kick-off.
        self.t.move("macau", T + 3000, 1.84, 1.80)
        report = s.update(self.db, "football", T + 9100)
        o = report["periods"]["all"]["overall"]
        self.assertEqual((o["closed"], o["beat"]), (1, 1))
        self.assertGreater(o["clv"], 0)
        self.assertEqual(o["settled"], 0)
        asked = []

        def ask(db, path):
            asked.append(path)
            return {"event_id": "evt_1", "score": {"home": 2, "away": 0}}

        s.fetch_results(self.db, T + 9000 + s.RESULT_AFTER - 1, ask)
        self.assertEqual(asked, [])
        s.fetch_results(self.db, T + 9000 + s.RESULT_AFTER + 1, ask)
        s.fetch_results(self.db, T + 9000 + s.RESULT_AFTER + 5, ask)
        self.assertEqual(asked, ["results/evt_1"])
        report = s.tally(self.db, "football", T + 20000)
        o = report["periods"]["all"]["overall"]
        self.assertEqual((o["settled"], o["won"]), (1, 1))
        macau = report["periods"]["all"]["books"][0]
        self.assertEqual(macau["book"], "macau")
        self.assertEqual(macau["when_led"]["settled"], 1)
        self.assertEqual([r["key"] for r in report["periods"]["all"]["splits"]["market"]], ["1x2"])
        self.assertEqual(report["periods"]["all"]["splits"]["timing"][0]["key"], "1–6h")

    def test_missing_results_are_retried_then_given_up(self):
        self.t.bilbao(T)
        s.update(self.db, "football", T + 9100)
        later = T + 9000 + s.RESULT_AFTER + 1
        s.fetch_results(self.db, later, lambda db, path: {})
        self.assertEqual(s.pending_results(self.db, later + 60), [])
        self.assertEqual(len(s.pending_results(self.db, later + s.RESULT_RETRY + 1)), 1)
        s.fetch_results(self.db, T + 9000 + s.RESULT_GIVE_UP + 1, lambda db, path: {})
        self.assertEqual(self.db.execute("SELECT state FROM steam_results").fetchone()[0], "none")
        self.assertEqual(s.pending_results(self.db, T + 30 * d.DAY), [])

    def test_half_time_waves_are_judged_on_the_close_only(self):
        self.t.bilbao(T)
        self.db.execute("UPDATE moves SET period='half_time'")
        s.update(self.db, "football", T + 9100)
        s.fetch_results(self.db, T + 9000 + s.RESULT_AFTER + 1, lambda db, p: {"score": {"home": 1, "away": 0}})
        o = s.tally(self.db, "football", T + 20000)["periods"]["all"]["overall"]
        self.assertEqual((o["closed"], o["settled"]), (1, 0))


class PublishTests(unittest.TestCase):
    def test_the_desk_snapshot_carries_the_tally_for_both_sports(self):
        import json as j
        import tempfile

        import odds_drop_worker as w

        db = d.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 8, T + 120))
        for sport in d.MARKETS:
            db.execute("INSERT INTO sweeps VALUES(?,?)", (T, sport))

        class Store(dict):
            def put(self, bucket, name, raw):
                self[bucket, name] = raw

            def read(self, bucket, name):
                return self[bucket, name]

        store = Store()
        with tempfile.TemporaryDirectory() as tmp:
            w.publish(db, store, Path(tmp))
        pair = j.loads(store[w.DESK, w.BOARD])
        for sport in d.MARKETS:
            self.assertEqual(set(pair[sport]["leaders"]["periods"]), {"day", "week", "all"})


class WorkerTests(unittest.TestCase):
    def test_results_are_asked_inside_the_scan_guard(self):
        import inspect

        import odds_drop_worker as w

        source = inspect.getsource(w.cycle)
        sweep = source.index("d.sweep(")
        self.assertLess(sweep, source.index("steam.fetch_results("), source)
        self.assertLess(source.index("steam.fetch_results("), source.index("finally:"))
