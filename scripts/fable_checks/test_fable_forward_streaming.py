"""The forward export streams one fixture at a time and gives the same output as the whole-ledger version."""
import csv
import gzip
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import fable_forward as ff

HISTORY = [dict(date="2026-12-01", kickoff="2026-12-01T19:00:00Z", available_at="2026-12-01T22:00:00Z",
                minutes=90, started=True, stat_value=2)]


def rows_for(fixture, day, kickoff, player, n_lines=2, movi=True):
    """Prices and Theo reads for one fixture: T-50 and T-10 StatsHub, MoviOdds, daily and fixture Theo."""
    out = []
    base = dict(date=day, fixture=fixture, player_identity_id=player, market="shots", side="over",
                native_player=1, native_club=2, outcome_value=1, kickoff=kickoff, starts_history=HISTORY,
                source="statshub", theo_selected=True, theo_schema=2)
    k = f"{fixture}-{player}"
    for i in range(n_lines):
        line = 0.5 + i
        t50_at, t10_at = kickoff[:11] + "19:10:00Z", kickoff[:11] + "19:50:00Z"
        out += [
            dict(base, key=f"{k}-{i}-p50", kind="price", book="Bet365", line=line, price=2.0 + i,
                 capture_label="T-50", capture_kind="fixture", captured_at=t50_at, offset_minutes=-50),
            dict(base, key=f"{k}-{i}-p50b", kind="price", book="Paddy Power", line=line, price=1.9 + i,
                 capture_label="T-50", capture_kind="fixture", captured_at=t50_at, offset_minutes=-50),
            dict(base, key=f"{k}-{i}-p10", kind="price", book="Bet365", line=line, price=2.1 + i,
                 capture_label="T-10", capture_kind="fixture", captured_at=t10_at, offset_minutes=-10),
            dict(base, key=f"{k}-{i}-t50", kind="theo", book="Theo", line=line, price=1.8 + i,
                 capture_label="T-50", capture_kind="value-fixture", captured_at=kickoff[:11] + "19:12:00Z",
                 offset_minutes=-48),
            dict(base, key=f"{k}-{i}-td", kind="theo", book="Theo", line=line, price=1.7 + i,
                 capture_label="daily-value-bets", capture_kind="value-bets", captured_at=kickoff[:11] + "11:00:00Z",
                 offset_minutes=-540),
            dict(base, key=f"{k}-{i}-old", kind="theo", book="Theo", line=line, price=1.6 + i, theo_schema=1,
                 capture_label="daily-value-bets", capture_kind="value-bets", captured_at=kickoff[:11] + "10:00:00Z",
                 offset_minutes=-600),
        ]
        if movi:
            out.append(dict(base, key=f"{k}-{i}-mo", kind="price", book="Bet365", line=line, price=2.0 + i,
                            source=ff.MOVIODDS_SOURCE, capture_label="archive-update", capture_kind="moviodds",
                            captured_at=kickoff[:11] + "19:12:00Z", offset_minutes=-48))
    return out


def ledger_rows(rescheduled=False):
    rows = []
    for f, day in (("101", "2026-12-09"), ("102", "2026-12-09"), ("201", "2026-12-10")):
        for player in ("IMP-000001", "IMP-000002"):
            rows += rows_for(f, day, day + "T20:00:00Z", player)
    if rescheduled:  # fixture 101 also stored under a later date (moved kickoff)
        rows += rows_for("101", "2026-12-11", "2026-12-11T20:00:00Z", "IMP-000003", n_lines=1)
    return rows


def base_report():
    return dict(as_of="2026-12-17T12:00:00Z",
                identity=dict(verified_player_fixtures=1, requested_player_fixtures=2))


def read_csv(path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        return f.read()


class Streaming(unittest.TestCase):
    def build(self, rows):
        self.tmp = tempfile.TemporaryDirectory()
        out = Path(self.tmp.name)
        with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
            self.assertEqual(ff.append(db, rows), (len(rows), 0))
        return out

    def tearDown(self):
        if hasattr(self, "tmp"):
            self.tmp.cleanup()

    def whole_and_streamed(self, rows):
        out = self.build(rows)
        args = SimpleNamespace(out=out)
        with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
            all_rows = list(ff.Ledger(db).rows("order by date,fixture,captured_at,key"))
            whole = ff.publish(args, all_rows, base_report(), 5, 0)
            whole_csv = read_csv(out / "quotes.csv.gz")
            streamed = ff.publish_groups(args, ff.observation_groups(db), base_report(), 5, 0)
            streamed_csv = read_csv(out / "quotes.csv.gz")
        return whole, whole_csv, streamed, streamed_csv

    def test_same_csv_and_report_as_whole_ledger(self):
        whole, whole_csv, streamed, streamed_csv = self.whole_and_streamed(ledger_rows())
        self.assertEqual(streamed_csv, whole_csv)
        self.assertEqual(json.dumps(streamed, sort_keys=False), json.dumps(whole, sort_keys=False))
        self.assertGreater(whole["stored_prices"], 0)
        self.assertGreater(whole["bet365_source_agreement"]["total"]["compared"], 0)
        self.assertIn("eligible", whole["t50_status"])

    def test_rescheduled_fixture_is_kept_together(self):
        whole, whole_csv, streamed, streamed_csv = self.whole_and_streamed(ledger_rows(rescheduled=True))
        self.assertEqual(streamed, whole)
        rows = lambda text: sorted(csv.reader(io.StringIO(text)))
        self.assertEqual(rows(streamed_csv), rows(whole_csv))

    def test_groups_hold_one_fixture_and_use_the_index(self):
        out = self.build(ledger_rows(rescheduled=True))
        with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
            groups = list(ff.observation_groups(db))
            plan = " ".join(r[-1] for r in db.execute(
                "explain query plan select payload from observations where date=? and fixture=? "
                "order by captured_at,key", ("2026-12-09", "101")))
            distinct_plan = " ".join(r[-1] for r in db.execute(
                "explain query plan select distinct date,fixture from observations order by date,fixture"))
        self.assertEqual([len({r["fixture"] for r in g}) for g in groups], [1, 1, 1])
        self.assertEqual(sorted({g[0]["fixture"] for g in groups}), ["101", "102", "201"])
        self.assertIn("observation_day", plan)
        self.assertIn("COVERING INDEX observation_day", distinct_plan)

    def test_memory_stays_flat_as_the_ledger_grows(self):
        # The export keeps fixed buffers (gzip, CSV writer, file), about 1.5 MB on
        # Windows, so a ratio to a small whole export says nothing. What must hold
        # is that streaming does not grow with the ledger while the whole export does.
        import tracemalloc

        def peak(fn):
            tracemalloc.start()
            fn()
            top = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            return top

        def measure(fixtures):
            rows = []
            for n in range(fixtures):
                day = f"2026-12-{9 + n * 4 // fixtures:02d}"
                rows += rows_for(str(1000 + n), day, day + "T20:00:00Z", "IMP-000001", n_lines=3)
            out = self.build(rows)
            args = SimpleNamespace(out=out)
            with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
                whole = peak(lambda: ff.publish(args, list(ff.Ledger(db).rows(
                    "order by date,fixture,captured_at,key")), base_report(), 0, 0))
                streamed = peak(lambda: ff.publish_groups(args, ff.observation_groups(db), base_report(), 0, 0))
            return whole, streamed

        small_whole, small_streamed = measure(40)
        big_whole, big_streamed = measure(320)
        whole_growth = big_whole - small_whole
        self.assertGreater(whole_growth, small_whole)  # the whole export really grows
        self.assertLess(big_streamed - small_streamed, whole_growth / 20)
        self.assertLess(big_streamed, big_whole / 5)

    def test_failed_export_leaves_previous_file_and_no_temp(self):
        out = self.build(ledger_rows())
        (out / "quotes.csv.gz").write_bytes(b"previous")

        def boom():
            yield ledger_rows()[:3]
            raise RuntimeError("stop mid-way")

        with self.assertRaises(RuntimeError):
            ff.publish_groups(SimpleNamespace(out=out), boom(), base_report(), 0, 0)
        self.assertEqual((out / "quotes.csv.gz").read_bytes(), b"previous")
        self.assertEqual(list(out.glob("quotes-*.tmp")), [])

    def test_deliver_never_loads_the_whole_table(self):
        src = (Path(ff.__file__)).read_text(encoding="utf-8")
        deliver = src[src.index("def deliver("):src.index("def observation_groups(")]
        self.assertNotIn("for p in db.execute", deliver)
        # The export is by date now: delivery hands over to it, and it reads one contract at a time, one date at a time.
        self.assertIn("publish_by_date(args,db", deliver)
        by_date = src[src.index("def publish_by_date("):src.index("class JoinedTally")]
        self.assertNotIn("for p in db.execute", by_date)
        self.assertIn("contract_batches(db,fixtures[day])", by_date)

    def fixture_and_contract_exports(self, rows):
        out = self.build(rows)
        args = SimpleNamespace(out=out)
        with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
            by_fixture = ff.publish_groups(args, ff.observation_groups(db), base_report(), 5, 0)
            fixture_csv = read_csv(out / "quotes.csv.gz")
            by_contract = ff.publish_groups(args, ff.contract_batches(db), base_report(), 5, 0)
            contract_csv = read_csv(out / "quotes.csv.gz")
        return by_fixture, fixture_csv, by_contract, contract_csv

    def test_contract_batches_export_exactly_as_fixture_groups(self):
        import random
        for rescheduled in (False, True):
            rows = ledger_rows(rescheduled=rescheduled)
            # Contracts that first appear at different times, so contract order is really exercised.
            rows += [dict(r, key=r["key"] + "-late", captured_at=r["captured_at"][:11] + "19:55:00Z",
                          player_identity_id="IMP-000000", offset_minutes=-5)
                     for r in rows_for("102", "2026-12-09", "2026-12-09T20:00:00Z", "IMP-000000", n_lines=2)]
            random.Random(5).shuffle(rows)  # insertion order must not matter
            by_fixture, fixture_csv, by_contract, contract_csv = self.fixture_and_contract_exports(rows)
            self.assertEqual(contract_csv, fixture_csv, rescheduled)  # byte for byte, same row order
            self.assertEqual(json.dumps(by_contract), json.dumps(by_fixture))
            self.assertGreater(by_fixture["stored_prices"], 0)
            self.assertGreater(by_fixture["superseded_theo"], 0)

    def test_contract_batches_hold_one_contract_not_one_fixture(self):
        """Contract export memory stays flat as one fixture grows; the fixture export grows with it.
        (A ratio at one size is fragile: fixed costs such as CSV and gzip buffers differ by platform.)"""
        import tracemalloc

        def peaks(players):
            rows = []
            for n in range(players):
                rows += rows_for("777", "2026-12-09", "2026-12-09T20:00:00Z", f"IMP-{n:06d}", n_lines=4)
            out = self.build(rows)
            args = SimpleNamespace(out=out)

            def peak(fn):
                tracemalloc.start()
                fn()
                top = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                return top

            with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
                fixture = peak(lambda: ff.publish_groups(args, ff.observation_groups(db), base_report(), 0, 0))
                contract = peak(lambda: ff.publish_groups(args, ff.contract_batches(db), base_report(), 0, 0))
            self.tmp.cleanup()
            return fixture, contract

        small_fixture, small_contract = peaks(20)
        large_fixture, large_contract = peaks(160)  # 8 times the rows in one fixture
        self.assertGreater(large_fixture, small_fixture * 4, (small_fixture, large_fixture))
        self.assertLess(large_contract, small_contract * 2, (small_contract, large_contract))
        self.assertLess(large_contract, large_fixture / 3, (large_contract, large_fixture))

if __name__ == "__main__":
    unittest.main()
