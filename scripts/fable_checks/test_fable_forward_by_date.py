"""PR 4: the export is kept one file per fixture date. Only dates whose ledger rows changed are written again,
and quotes.csv.gz is put together from those files by copying bytes. Its content and the report do not change."""
import gzip
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fable_forward as ff
import fable_forward_bydate as bydate
import fable_forward_skip as skip
from test_fable_forward_shared_store import legacy_append
from test_fable_forward_streaming import base_report, ledger_rows, read_csv, rows_for


def whole_export(rows):
    """The export the way it was made before: every row of the ledger, written in one go."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        with closing(sqlite3.connect(out/"forward.sqlite3")) as db:
            ff.append(db, rows)
            report = ff.publish_groups(SimpleNamespace(out=out), ff.contract_batches(db), base_report(), 5, 0)
        return read_csv(out/"quotes.csv.gz"), report


class ByDate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.folder = self.out/bydate.FOLDER

    def export(self, rows=(), **options):
        """Append rows, then export by date. Returns (csv text, report, what the export did)."""
        with closing(sqlite3.connect(self.out/"forward.sqlite3")) as db:
            ff.append(db, rows)
            report = base_report()
            report["run"] = {}
            report = ff.publish_by_date(SimpleNamespace(out=self.out, **options), db, report, 5, 0)
        did = report.pop("run")["export"]
        return read_csv(self.out/"quotes.csv.gz"), report, did

    def files(self):
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(self.folder.glob("*.csv.gz"))}

    def assert_same_as_whole(self, got, rows):
        text, report = whole_export(rows)
        self.assertEqual(got[0], text)
        self.assertEqual(json.dumps(got[1], sort_keys=False), json.dumps(report, sort_keys=False))

    def test_same_csv_and_report_as_the_whole_export(self):
        for rows in (ledger_rows(), ledger_rows(rescheduled=True)):
            with self.subTest(rows=len(rows)):
                self.setUp()
                got = self.export(rows)
                self.assert_same_as_whole(got, rows)
                self.assertGreater(got[1]["bet365_source_agreement"]["total"]["compared"], 0)
                self.assertIn("eligible", got[1]["t50_status"])
                self.assertEqual(got[2]["dates_written"], len(self.files()))

    def test_rows_written_the_old_way_export_the_same(self):
        rows = ledger_rows(rescheduled=True)
        with closing(sqlite3.connect(self.out/"forward.sqlite3")) as db:
            legacy_append(db, rows[::2])
        self.assert_same_as_whole(self.export(rows), rows)

    def test_each_date_file_stands_alone_and_together_they_are_the_whole(self):
        rows = ledger_rows(rescheduled=True)
        text = self.export(rows)[0]
        header, _, body = text.partition("\r\n")
        self.assertEqual(sorted(self.files()), ["2026-12-09.csv.gz", "2026-12-10.csv.gz", "2026-12-11.csv.gz"])
        parts = []
        for name in sorted(self.files()):
            own_header, _, own_body = read_csv(self.folder/name).partition("\r\n")
            self.assertEqual(own_header, header)
            parts.append(own_body)
        self.assertEqual("".join(parts), body)
        fixture = text.split("\r\n")[0].split(",").index("fixture")
        seen = {name[:10]: {line.split(",")[fixture] for line in read_csv(self.folder/name).split("\r\n")[1:] if line}
                for name in self.files()}
        # Fixture 101 moved from the 9th to the 11th: all its rows are exported once, under its last date.
        self.assertEqual(seen, {"2026-12-09": {"102"}, "2026-12-10": {"201"}, "2026-12-11": {"101"}})

    def test_a_second_run_writes_no_date_file(self):
        rows = ledger_rows()
        first = self.export(rows)
        before = self.files()
        with patch.object(ff, "contract_batches", side_effect=AssertionError("no date should be read again")):
            again = self.export()
        self.assertEqual((again[0], again[1]), (first[0], first[1]))
        self.assertEqual(self.files(), before)
        self.assertEqual(again[2], dict(dates_written=0, dates_kept=2, dates_removed=0, rebuilt_because=None))

    def test_new_rows_rewrite_only_their_date(self):
        rows = ledger_rows()
        self.export(rows)
        before = self.files()
        more = rows_for("202", "2026-12-10", "2026-12-10T20:00:00Z", "IMP-000009", n_lines=1)
        got = self.export(more)
        after = self.files()
        self.assertEqual(got[2], dict(dates_written=1, dates_kept=1, dates_removed=0, rebuilt_because=None))
        self.assertEqual(after["2026-12-09.csv.gz"], before["2026-12-09.csv.gz"])
        self.assertNotEqual(after["2026-12-10.csv.gz"][0], before["2026-12-10.csv.gz"][0])
        self.assert_same_as_whole(got, rows+more)

    def test_a_late_theo_read_rewrites_its_date(self):
        rows = [r for r in ledger_rows() if not r["key"].endswith("-t50")]
        late = [r for r in ledger_rows() if r["key"].endswith("-t50") and r["fixture"] == "201"]
        first = self.export(rows)
        self.assertNotIn("eligible", first[1]["t50_status"])
        got = self.export(late)
        self.assertEqual((got[2]["dates_written"], got[2]["dates_kept"]), (1, 1))
        self.assertIn("eligible", got[1]["t50_status"])
        self.assert_same_as_whole(got, rows+late)

    def test_a_moved_fixture_leaves_its_old_date(self):
        rows = ledger_rows()
        self.export(rows)
        moved = rows_for("101", "2026-12-11", "2026-12-11T20:00:00Z", "IMP-000003", n_lines=1)
        got = self.export(moved)
        self.assertEqual(got[2], dict(dates_written=2, dates_kept=1, dates_removed=0, rebuilt_because=None))
        self.assert_same_as_whole(got, rows+moved)

    def test_a_date_left_with_no_fixture_loses_its_file(self):
        rows = rows_for("301", "2026-12-08", "2026-12-08T20:00:00Z", "IMP-000001")+ledger_rows()
        self.export(rows)
        self.assertIn("2026-12-08.csv.gz", self.files())
        moved = rows_for("301", "2026-12-12", "2026-12-12T20:00:00Z", "IMP-000005", n_lines=1)   # other keys: a new player
        got = self.export(moved)
        self.assertNotIn("2026-12-08.csv.gz", self.files())
        self.assertEqual((got[2]["dates_removed"], got[2]["dates_written"], got[2]["dates_kept"]), (1, 1, 2))
        self.assert_same_as_whole(got, rows+moved)
        self.assertNotIn("2026-12-08", json.loads((self.folder/bydate.INDEX).read_text(encoding="utf-8"))["dates"])

    def test_a_date_with_theo_reads_only_has_a_header_and_no_rows(self):
        rows = ledger_rows()+[r for r in rows_for("401", "2026-12-12", "2026-12-12T20:00:00Z", "IMP-000001") if r["kind"] == "theo"]
        got = self.export(rows)
        self.assertEqual(read_csv(self.folder/"2026-12-12.csv.gz").count("\r\n"), 1)
        self.assert_same_as_whole(got, rows)

    def test_a_lost_or_damaged_file_is_made_again(self):
        rows = ledger_rows(rescheduled=True)
        first = self.export(rows)
        good = self.files()
        (self.folder/"2026-12-09.csv.gz").unlink()
        (self.folder/"2026-12-10.csv.gz").write_bytes(good["2026-12-10.csv.gz"][0][:-7])
        got = self.export()
        self.assertEqual((got[0], got[1]), (first[0], first[1]))
        self.assertEqual((got[2]["dates_written"], got[2]["dates_kept"]), (2, 1))
        self.assertEqual({k: v[0] for k, v in self.files().items()}, {k: v[0] for k, v in good.items()})
        for damage in (lambda p: p.unlink(), lambda p: p.write_text("not json", encoding="utf-8"),
                       lambda p: p.write_text('{"format": 0, "dates": {}}', encoding="utf-8")):
            damage(self.folder/bydate.INDEX)
            got = self.export()
            self.assertEqual((got[0], got[1], got[2]["dates_written"]), (first[0], first[1], 3))

    def test_a_file_changed_at_the_same_size_is_caught_by_its_hash(self):
        rows = ledger_rows()
        first = self.export(rows)
        good = self.files()
        path = self.folder/"2026-12-10.csv.gz"
        data = bytearray(good[path.name][0])
        data[len(data)//2] ^= 0xFF                                     # one byte flipped, same length
        path.write_bytes(bytes(data))
        got = self.export()
        self.assertEqual((got[0], got[1]), (first[0], first[1]))
        self.assertEqual((got[2]["dates_written"], got[2]["dates_kept"]), (1, 1))
        self.assertEqual(path.read_bytes(), good[path.name][0])

    def test_changed_code_or_a_full_export_writes_every_date_again(self):
        rows = ledger_rows()
        first = self.export(rows)
        before = self.files()
        with patch.object(skip, "code_digest", lambda *a, **k: "other-code"):
            got = self.export()
            self.assertEqual((got[0], got[1], got[2]["dates_written"], got[2]["dates_kept"]), (first[0], first[1], 2, 0))
            self.assertEqual(self.export()[2]["dates_written"], 0)
        got = self.export(full_export=True)
        self.assertEqual((got[2]["dates_written"], got[2]["rebuilt_because"]), (2, "asked"))
        self.assertEqual({k: v[0] for k, v in self.files().items()}, {k: v[0] for k, v in before.items()})   # same bytes

    def test_a_run_stopped_in_the_export_keeps_the_last_good_one(self):
        rows = ledger_rows()
        first = self.export(rows)
        whole = (self.out/"quotes.csv.gz").read_bytes()
        more = rows_for("103", "2026-12-09", "2026-12-09T20:00:00Z", "IMP-000009")+rows_for(
            "202", "2026-12-10", "2026-12-10T20:00:00Z", "IMP-000009")
        was = self.files()["2026-12-09.csv.gz"][0]

        def out_of_time():                 # time runs out once the first date is written, before the second is
            if (self.folder/"2026-12-09.csv.gz").read_bytes() != was:
                raise ff.DeadlineReached()
        with patch.object(ff, "on_time", out_of_time), self.assertRaises(ff.DeadlineReached):
            self.export(more)
        self.assertEqual((self.out/"quotes.csv.gz").read_bytes(), whole)
        self.assertEqual([p.name for p in self.out.rglob("*.tmp")], [])
        got = self.export()
        self.assertEqual((got[2]["dates_written"], got[2]["dates_kept"]), (1, 1))           # the finished date is kept
        self.assert_same_as_whole(got, rows+more)

    def test_the_plan_reads_only_the_index(self):
        rows = ledger_rows(rescheduled=True)
        with closing(sqlite3.connect(self.out/"forward.sqlite3")) as db:
            ff.append(db, rows)
            plan = " ".join(r[-1] for r in db.execute("explain query plan "+bydate.PLAN_QUERY))
            days = list(bydate.fixture_plan(db))
        self.assertIn("COVERING INDEX observation_day", plan)
        self.assertEqual([(day, [f for f, _ in fixtures]) for day, fixtures, _ in days],
                         [("2026-12-09", ["102"]), ("2026-12-10", ["201"]), ("2026-12-11", ["101"])])
        self.assertEqual(dict(days[2][1])["101"], ["2026-12-09", "2026-12-11"])
        with closing(sqlite3.connect(self.out/"forward.sqlite3")) as db:
            self.assertEqual([(f, d) for _, fixtures, _ in days for f, d in fixtures],
                             [(f, d) for f, d in ff.fixture_dates(db)])

    def test_delivery_uses_the_by_date_export(self):
        rows = ledger_rows()
        report = base_report()
        report["run"] = {}
        with patch.object(ff, "publish_readme", lambda folder, report: None):
            got = ff.deliver(SimpleNamespace(out=self.out), rows, report)
        self.assertEqual(got["run"]["export"]["dates_written"], 2)
        self.assertGreaterEqual(got["run"]["integrity_check_seconds"], 0)
        self.assertEqual(read_csv(self.out/"quotes.csv.gz"), whole_export(rows)[0])
        self.assertEqual(json.loads((self.out/"report.json").read_text(encoding="utf-8"))["stored_prices"], got["stored_prices"])


class Members(unittest.TestCase):
    def test_gzip_members_join_into_one_readable_file(self):
        a, b = bydate.member("h1,h2\r\n".encode()), bydate.member("1,2\r\n".encode())
        self.assertEqual(gzip.decompress(a+b), b"h1,h2\r\n1,2\r\n")
        self.assertEqual(bydate.member(b"x"), bydate.member(b"x"))                         # no clock time inside
        self.assertEqual(gzip.decompress(bydate.member(b"")), b"")


if __name__ == "__main__":
    unittest.main()
