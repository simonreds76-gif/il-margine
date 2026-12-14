"""The OnCourt odds tables are copied to CSV exactly as stored, read-only."""
import csv
import datetime as dt
import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("extract_odds", Path(__file__).resolve().parents[1] / "oncourt-extract-odds.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class FakeCursor:
    def __init__(self, tables, rows):
        self._tables, self._rows, self.sql = tables, rows, []
        self.description = None

    def tables(self):
        return [(None, None, name, kind) for name, kind in self._tables]

    def execute(self, sql):
        self.sql.append(sql)
        self.description = [("ID1_O",), ("ID_B_O",), ("K1",), ("DATE_O",)]
        return self

    def fetchmany(self, size):
        out, self._rows = self._rows[:size], self._rows[size:]
        return out


class Extract(unittest.TestCase):
    def test_finds_only_the_odds_tables(self):
        cur = FakeCursor([("odds_atp", "TABLE"), ("odds_wta", "TABLE"), ("odds_mxt", "TABLE"),
                          ("games_atp", "TABLE"), ("odds_view", "VIEW")], [])
        self.assertEqual(mod.odds_tables(cur), ["odds_atp", "odds_mxt", "odds_wta"])

    def test_copies_every_column_and_row_without_changing_values(self):
        rows = [(1, 2, 1.85, dt.datetime(2014, 3, 2)), (3, 2, None, None)] * 3
        cur = FakeCursor([], list(rows))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "odds_atp.csv"
            report = mod.copy_table(cur, "odds_atp", out, batch=4)
            got = list(csv.reader(open(out, encoding="utf-8")))
        self.assertEqual(cur.sql, ["SELECT * FROM [odds_atp]"])
        self.assertEqual(got[0], ["ID1_O", "ID_B_O", "K1", "DATE_O"])
        self.assertEqual(got[1], ["1", "2", "1.85", "2014-03-02 00:00:00"])
        self.assertEqual(got[2], ["3", "2", "", ""])
        self.assertEqual(report, {"table": "odds_atp", "rows": 6, "columns": ["ID1_O", "ID_B_O", "K1", "DATE_O"]})

    def test_never_writes_to_the_database(self):
        source = (Path(__file__).resolve().parents[1] / "oncourt-extract-odds.py").read_text(encoding="utf-8").upper()
        for word in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER ", ".COMMIT("):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
