import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as d
import odds_drop_worker as w


class ChartTests(unittest.TestCase):
    def setUp(self):
        self.db = d.connect(":memory:")
        self.addCleanup(self.db.close)
        self.line = (
            "football",
            "evt_123",
            8000,
            "crown",
            "totals",
            "full_time",
            "2.25",
        )
        self.m = dict(
            zip(
                ("sport", "event", "kickoff", "book", "market", "period", "line"),
                self.line,
            ),
            side="over",
            kind="price",
            poll=200,
            old="2.00",
        )

    def add(self, t, v, prev, book="crown", line="2.25", q=None):
        ts = q or t
        d.record(
            self.db,
            self.line[:3],
            (book, "totals", "full_time", line),
            {"over": Decimal(v), "under": Decimal("1.90")},
            ts,
            t,
            t,
            False,
            t,
            prev,
            True,
            300,
        )

    def test_flat_then_shorter_drift_and_return_with_gap(self):
        self.add(100, "2", 0)
        self.add(150, "2", 100, q=100)
        self.add(200, "1.9", 150)
        self.add(300, "2.1", 200)
        self.add(400, "1.8", 300)
        self.add(600, "1.7", 500)
        self.add(700, "1.7", 600, q=600)
        self.assertEqual(
            w.chart_history(self.db, [self.m, self.m], 0),
            {
                "0": [
                    [100000, 2.0, 150000, 0],
                    [200000, 1.9, 200000, 1],
                    [300000, 2.1, 300000, 1],
                    [400000, 1.8, 400000, 1],
                    [600000, 1.7, 700000, 0],
                ]
            },
        )

    def test_isolate_lines_books_sides_and_shifts(self):
        self.add(100, "2", 0)
        self.add(150, "3", 0, line="2.5")
        self.add(200, "4", 0, book="sbobet")
        m = self.m
        x = w.chart_history(
            self.db,
            [
                m,
                dict(m, line="2.5"),
                dict(m, book="sbobet"),
                dict(m, side="under"),
                dict(m, kind="shift"),
            ],
            0,
        )
        self.assertEqual([x[str(i)][0][1] for i in range(4)], [2, 3, 4, 1.9])
        self.assertEqual(w.chart_history(self.db, [m], 101), {})

    def test_first_change_after_upgrade_keeps_actual_old_receipt(self):
        self.add(100, "2", 0)
        self.add(150, "2", 100, q=100)
        self.db.execute("delete from chart_runs")
        self.add(200, "1.9", 150)
        self.assertEqual(
            w.chart_history(self.db, [self.m], 0)["0"][-2:],
            [[150000, 2.0, 150000, 0], [200000, 1.9, 200000, 1]],
        )

    def test_legacy_gaps_are_left_open(self):
        self.add(100, "2", 0)
        self.add(1000, "1.7", 100)
        self.db.execute("delete from chart_runs")
        self.assertEqual(
            w.chart_history(self.db, [self.m], 0)["0"],
            [[100000, 2.0, 100000, 0], [1000000, 1.7, 1000000, 0]],
        )


class ChartCheckTests(ChartTests):
    """Every new move must be on its chart: same time, same odds before and after."""

    def scan(self):
        self.add(100, "2", 0)
        self.add(150, "2", 100, q=100)
        self.add(200, "1.9", 150)
        move = dict(self.m, poll=200, received=200, old="2.00", new="1.90")
        return move, w.chart_history(self.db, [move], 0)

    def test_a_recorded_move_matches_its_chart(self):
        move, history = self.scan()
        self.assertEqual((1, 0), w.chart_check([move], history, 200))

    def test_wrong_odds_missing_point_or_missing_series_fail(self):
        move, history = self.scan()
        for bad in (dict(move, new="1.85"), dict(move, old="2.10"), dict(move, received=201)):
            self.assertEqual((1, 1), w.chart_check([bad], history, 200))
        self.assertEqual((1, 1), w.chart_check([move], {}, 200))

    def test_only_this_scan_and_only_price_moves_are_checked(self):
        move, history = self.scan()
        rows = [move, dict(move, poll=150, new="9"), dict(move, kind="shift", new="2.5")]
        self.assertEqual((1, 0), w.chart_check(rows, history, 200))

    def test_a_move_after_a_break_needs_only_its_own_point(self):
        self.add(100, "2", 0)
        self.add(1000, "1.7", 100)
        self.db.execute("delete from chart_runs")
        move = dict(self.m, poll=1000, received=1000, old="2.00", new="1.70")
        history = w.chart_history(self.db, [move], 0)
        self.assertEqual((1, 0), w.chart_check([move], history, 1000))

    def test_results_are_saved_and_totalled_for_the_day(self):
        w.save_check(self.db, "football", 200, 4, 1)
        w.save_check(self.db, "football", 300, 6, 0)
        w.save_check(self.db, "basketball", 300, 2, 2)
        self.assertEqual((10, 1), w.day_check(self.db, "football", 0))
        self.assertEqual((6, 0), w.day_check(self.db, "football", 250))

    def test_alert_is_sent_once_and_never_raises(self):
        sent = []
        w.ALERTED.clear()
        w.warn(3, 40, post=lambda text: sent.append(text))
        w.warn(5, 40, post=lambda text: sent.append(text))
        self.assertEqual(1, len(sent))
        self.assertIn("3 of 40", sent[0])
        w.ALERTED.clear()
        w.warn(1, 2, post=lambda text: 1 / 0)


class ChartCheckThroughIngest(unittest.TestCase):
    def test_real_scans_pass_the_check_in_both_sports(self):
        from test_odds_drop import EVENT, T, entry, quote

        for sport in d.MARKETS:
            db = d.connect(":memory:")
            self.addCleanup(db.close)
            e = dict(EVENT, sport=sport)
            d.ingest(db, [e], {"data": [entry(T, quote(T - 1500))]}, T, T)
            db.execute("INSERT INTO runs VALUES(?,?,?,?)", (T, "complete", 27, T + 180))
            d.ingest(db, [e], {"data": [entry(T + 170, quote(T + 100, 1.75))]}, T + 180, T + 180)
            moves = d.board(db, sport, T + 200)["moves"]
            self.assertTrue(moves)
            history = w.chart_history(db, moves, 0)
            checked, failed = w.chart_check(moves, history, T + 180)
            self.assertEqual((len([m for m in moves if m["kind"] == "price"]), 0), (checked, failed))
