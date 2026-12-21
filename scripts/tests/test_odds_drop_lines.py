import unittest

from test_odds_drop import EVENT, T, desk, entry, quote


def pair(t, first=2, second=1.5, book="crown", **kw):
    return [quote(t, first, -0.25, book, **kw), quote(t, second, -0.5, book, **kw)]


class MainLines(unittest.TestCase):
    def setUp(self):
        self.db = desk.connect(":memory:")
        self.addCleanup(self.db.close)

    def scan(self, t, rows, sport="football"):
        desk.ingest(
            self.db, [dict(EVENT, sport=sport)], {"data": [entry(t, *rows)]}, t, t
        )
        return [
            m for m in desk.board(self.db, sport, t)["moves"] if m["kind"] == "shift"
        ]

    def test_independent_books_order_and_unchanged_alternate(self):
        self.scan(T, pair(T) + pair(T, book="macau"))
        new = [quote(T, 1.5, -0.5), quote(T + 76, 1.3)] + pair(T, book="macau")
        (move,) = self.scan(T + 90, list(reversed(new)))
        self.assertEqual(
            ("crown", "-0.25", "-0.5", "inferred", T + 76),
            tuple(move[k] for k in ("book", "old", "new", "main_source", "quoted")),
        )
        self.assertEqual([move], self.scan(T + 180, new))

    def test_totals_and_handicap_do_not_mix(self):
        def totals(t, a, b):
            return [
                quote(t, line=l, market_type="totals", prices={"over": v, "under": 2})
                for l, v in [(210, a), (211, b)]
            ]

        self.scan(T, totals(T, 2, 1.6) + pair(T), "basketball")
        (move,) = self.scan(T + 90, totals(T + 90, 1.5, 1.98) + pair(T), "basketball")
        self.assertEqual(
            ("totals", "210", "211"), (move["market"], move["old"], move["new"])
        )

    def test_relative_balance_not_raw_difference(self):
        rows = [
            quote(T, line=-0.25, prices={"home": 1.45, "away": 1.55}),
            quote(T, line=-0.5, prices={"home": 1.95, "away": 2.07}),
        ]
        self.scan(T, rows)
        (move,) = self.scan(T + 90, pair(T + 90))
        self.assertEqual("-0.5", move["old"])

    def test_tie_missing_duplicate_or_disappearing_line_cannot_shift(self):
        for index, rows in enumerate(
            [
                pair(T + 90, 1.95, 1.95),
                [quote(T + 90, 2, -0.5)],
                [],
                pair(T + 90, 1.5, 2) + [quote(T + 90, 2, -0.5)],
                [quote(T + 90, 1.8, status="suspended"), quote(T + 90, 2, -0.5)],
                pair(T + 90, 1.5, 2, is_main=True),
                pair(T + 90, 1.5, 2, is_main=False),
            ]
        ):
            with self.subTest(index=index):
                self.scan(T, pair(T))
                self.assertFalse(self.scan(T + 90, rows))
                self.assertFalse(self.scan(T + 180, pair(T + 180, 1.5, 2)))
                self.db.close()
                self.db = desk.connect(":memory:")
                self.addCleanup(self.db.close)

    def test_real_flag_precedes_inference(self):
        self.scan(T, [quote(T, is_main=True), quote(T, 1.5, -0.5)])
        (move,) = self.scan(T + 90, [quote(T), quote(T + 90, 1.5, -0.5, is_main=True)])
        self.assertEqual("provider", move["main_source"])

    def test_missed_scan_and_backdated_change_break_evidence(self):
        self.scan(T, pair(T - 60))
        self.assertFalse(self.scan(T + 90, pair(T - 1, 1.5, 2)))
        self.db.execute("insert into sweeps values(?,?)", (T + 120, "football"))
        self.assertFalse(self.scan(T + 180, pair(T + 180)))


class MainLineProviderLag(unittest.TestCase):
    def shifts(self, change, db=None):
        # First receipt at T carries a provider snapshot from T - 60.
        db = db or desk.connect(":memory:")
        self.addCleanup(db.close)
        desk.ingest(db, [EVENT], {"data": [entry(T - 60, *pair(T - 600))]}, T, T)
        new = [quote(T - 600, 1.5, -0.5), quote(change, 1.3)]
        desk.ingest(db, [EVENT], {"data": [entry(change, *new)]}, T + 90, T + 90)
        return [m for m in desk.board(db, "football", T + 90)["moves"] if m["kind"] == "shift"]

    def test_shift_after_seen_snapshot_but_before_our_receipt_counts(self):
        (move,) = self.shifts(T - 30)
        self.assertEqual(("-0.25", "-0.5", T - 30), (move["old"], move["new"], move["quoted"]))

    def test_change_inside_seen_snapshot_cannot_shift(self):
        self.assertFalse(self.shifts(T - 60))

    def test_checkpoint_from_first_release_upgrades_in_place(self):
        import os
        import sqlite3
        import tempfile

        path = os.path.join(tempfile.mkdtemp(), "old.sqlite3")
        old = sqlite3.connect(path)
        old.execute(
            """CREATE TABLE line_choices(
            sport TEXT,event TEXT,kickoff REAL,book TEXT,market TEXT,period TEXT,
            poll REAL,received REAL,line TEXT,source TEXT,scores TEXT,
            PRIMARY KEY(sport,event,kickoff,book,market,period)) WITHOUT ROWID"""
        )
        old.commit()
        old.close()
        (move,) = self.shifts(T - 30, desk.connect(path))
        self.assertEqual("-0.5", move["new"])
