"""
Copy the OnCourt odds tables (odds_atp, odds_wta, odds_mxt and any other odds_* table)
to CSV exactly as stored. Read-only: one SELECT per table, nothing else.

These hold bookmaker prices (Pinnacle among them) back to about 2012, including the
only long Challenger price history we have. Columns are written with OnCourt's own
names; mapping and research come later.

Run: C:\\Python312-32\\python.exe scripts/oncourt-extract-odds.py
Needs ONCOURT_PWD in the environment, as the other OnCourt extractors.

Output:
  data/oncourt/odds/<table>.csv for each odds table
  data/oncourt/odds/extract-report.json (tables, columns, row counts, time)
"""

import csv
import datetime as dt
import json
import os
import sys
from pathlib import Path

MDB_PATH = r"C:\Program Files (x86)\OnCourt\OnCourt.mdb"
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "oncourt" / "odds"


def odds_tables(cursor):
    return sorted(row[2] for row in cursor.tables() if row[3] == "TABLE" and str(row[2]).lower().startswith("odds"))


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def copy_table(cursor, table, out_path, batch=20000):
    cursor.execute(f"SELECT * FROM [{table}]")
    columns = [d[0] for d in cursor.description]
    rows = 0
    tmp = Path(str(out_path) + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        while True:
            chunk = cursor.fetchmany(batch)
            if not chunk:
                break
            writer.writerows([[_cell(v) for v in row] for row in chunk])
            rows += len(chunk)
    os.replace(tmp, out_path)
    return {"table": table, "rows": rows, "columns": columns}


def connect():
    import pyodbc

    pwd = os.environ.get("ONCOURT_PWD", "")
    if not pwd:
        sys.exit("Set ONCOURT_PWD environment variable")
    for drv in [d for d in pyodbc.drivers() if "Access" in d and "Text" not in d and "Excel" not in d]:
        try:
            return pyodbc.connect(f"DRIVER={{{drv}}};DBQ={MDB_PATH};PWD={pwd};READONLY=1;", readonly=True)
        except Exception:
            continue
    sys.exit("Could not connect to OnCourt.mdb")


def main():
    conn = connect()
    cursor = conn.cursor()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tables = odds_tables(cursor)
    print(f"Odds tables: {', '.join(tables) or 'none found'}")
    reports = []
    for table in tables:
        report = copy_table(cursor, table, OUT_DIR / f"{table}.csv")
        reports.append(report)
        print(f"  {table}: {report['rows']:,} rows, columns: {', '.join(report['columns'])}")
    (OUT_DIR / "extract-report.json").write_text(json.dumps(
        {"extracted_at": dt.datetime.now(dt.timezone.utc).isoformat(), "source": MDB_PATH, "tables": reports}, indent=2),
        encoding="utf-8")
    conn.close()


if __name__ == "__main__":
    main()
