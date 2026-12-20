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
