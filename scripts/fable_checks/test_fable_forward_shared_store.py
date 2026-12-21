"""PR 2: start histories and player-in-fixture facts are stored once. Every row reads back exactly as written,
rows written the old way still work, and the export and report do not change."""
import gzip
import json
import random
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import fable_forward as ff
import fable_forward_store as store
from fable_theo_ladder import append_ladder


def history(n, seed=0):
    rng = random.Random(seed)
    return [dict(fixture=str(1000 + i), date=f"2026-11-{1 + i:02d}", kickoff=f"2026-11-{1 + i:02d}T19:00:00Z",
                 available_at=f"2026-11-{1 + i:02d}T23:00:00.123456Z", stat_value=rng.randrange(5),
                 minutes=rng.choice([90, 64, 12]), started=rng.random() < .8) for i in range(n)]


def rows_for(fixture="501", player=11, n_books=4, lines=(0.5, 1.5), captures=("19:10", "19:50"), market="shots",
             starts=12, source=None, name="Ødegaard"):
    """Realistic joined rows for one player in one fixture: many books, lines and captures share his facts."""
    out = []
    day = "2026-12-09"
    shared = dict(date=day, fixture=fixture, kickoff=day + "T20:00:00Z", scope="epl", source_event="88", source_player=str(player),
                  name=name, club_text="Arsenal", home_text="Arsenal", away_text="Real Madrid",
                  player_identity_id=f"IMP-{player:06d}", native_player=player, native_club=5, identity_rule="verified-sheet",
                  identity_status="confirmed", minutes=83, position="M", started=True, shots=2, shots_on_target=1,
                  fouls_committed=1, fouls_won=None, tackles=3, market=market, side="over", outcome_value=2,
                  capture_status="saved", scheduled_offset_minutes=None)
    if source:
        shared["source"] = source
    for at in captures:
        captured = f"{day}T{at}:00Z"
        offset = -50.0 if at == "19:10" else -10.0
        starts_history = history(starts, seed=player)
        for line in lines:
            for b in range(n_books):
                book = ("Bet365", "Paddy Power", "Kambi", "Winamax", "Betfred")[b]
                row = dict(shared, kind="price", book=book, line=line, price=1.8 + b / 10 + line, captured_at=captured,
                           offset_minutes=offset, capture_kind="fixture", capture_label="T-50" if offset == -50 else "T-10",
                           starts_history=starts_history)
                if source:
                    row["price_ts"] = captured
                row["key"] = ff.digest([fixture, player, market, line, book, captured, source])
                out.append(row)
            theo = dict(shared, kind="theo", book="Theo", line=line, price=1.7 + line, captured_at=captured,
                        offset_minutes=offset + 2, capture_kind="value-fixture", capture_label="T-50",
                        theo_model="player-shots-model3", theo_horizon="base", theo_rate=1.31, theo_selected=True,
                        theo_schema=2, starts_history=starts_history)
            theo["key"] = ff.digest([fixture, player, market, line, "Theo", captured, source])
            out.append(theo)
    return out


def sample(players=(11, 12, 13), fixtures=("501", "502")):
    rows = []
    for f in fixtures:
        for p in players:
            rows += rows_for(f, p)
        rows += rows_for(f, players[0], source=ff.MOVIODDS_SOURCE, n_books=1, captures=("19:10",))
    return rows


OLD_SCHEMA = """
    create table if not exists observations (
      key text primary key,date text not null,fixture text not null,kind text not null,book text not null,
      market text not null,side text not null,line real not null,price real not null,captured_at text not null,
      player_identity_id text not null,native_player integer not null,native_club integer not null,
      outcome_value integer not null,offset_minutes real not null,payload text not null);
    create index if not exists observation_day on observations(date,fixture,player_identity_id,market,line,side);
    create view if not exists research_observations as select * from observations
      where kind='price' or (kind='theo' and json_extract(payload,'$.theo_schema')=2);
    create trigger if not exists retain_forward_updates before update on observations
      begin select raise(abort, 'Forward records are append-only'); end;
    create trigger if not exists retain_forward_deletes before delete on observations
      begin select raise(abort, 'Forward records are append-only'); end;
"""
OLD_LADDER_VIEW = """
    create view research_observations as
      select *, json_extract(payload,'$.capture_kind') as capture_kind,
             json_extract(payload,'$.source_event') as source_event,
             json_extract(payload,'$.source_player') as source_player,
             null as scanner_horizon, null as scanner_fair_odds, null as theo_fair_odds, null as book_prices
      from observations where kind='price' or (kind='theo' and json_extract(payload,'$.theo_schema')=2)
    union all
      select key,json_extract(payload,'$.date'),null,'theo-ladder','Theo',
             json_extract(payload,'$.market'),json_extract(payload,'$.side'),json_extract(payload,'$.line'),
             null,json_extract(payload,'$.captured_at'),null,null,null,null,
             json_extract(payload,'$.offset_minutes'),payload,
             json_extract(payload,'$.capture_kind'),json_extract(payload,'$.source_event'),
             json_extract(payload,'$.source_player'),json_extract(payload,'$.scannerHorizon'),
             json_extract(payload,'$.scannerFairOdds'),json_extract(payload,'$.theoFairOdds'),
             json_extract(payload,'$.books')
      from theo_full_ladder
"""


def old_ledger(db, rows, ladder=()):
    """A ledger exactly as the code before the shared store left it, full-ladder table and view included."""
    db.executescript(OLD_SCHEMA)
    db.execute("create table theo_full_ladder (key text primary key, payload text not null)")
    db.execute("drop view research_observations")
    db.execute(OLD_LADDER_VIEW)
    for row in rows:
        db.execute("insert into observations values(" + ",".join(["?"] * 16) + ")",
                   [*[row[c] for c in store.COLUMNS], store.canonical(row)])
    for row in ladder:
        db.execute("insert into theo_full_ladder values(?,?)", (row["key"], store.canonical(row)))
    db.commit()


def legacy_append(db, rows):
    """The way rows were written before the shared store: the whole row in the payload."""
    store.schema(db)
    for row in rows:
        db.execute("insert into observations values(" + ",".join(["?"] * 16) + ")",
                   [*[row[c] for c in store.COLUMNS], store.canonical(row)])
    db.commit()


def exact(value):
    """A form that tells 1 from 1.0 and True, which == does not."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


class Store(unittest.TestCase):
    def ledger(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        return db

    def test_every_row_reads_back_exactly_as_written(self):
        rows = sample()
        odd = rows_for("503", 21, n_books=1, lines=(1,), captures=("19:10",))      # an int line, not a float
        odd[0].update(price=3, outcome_value=2.0, offset_minutes=-50, fixture=503, minutes=90.0, started=1,
                      position=None, key=odd[0]["key"] + "x")
        del odd[0]["club_text"], odd[0]["scheduled_offset_minutes"]
        rows += odd[:1]
        db = self.ledger()
        self.assertEqual(ff.append(db, rows), (len(rows), 0))
        back = {r["key"]: r for r in store.Ledger(db).rows()}
        self.assertEqual(len(back), len(rows))
        for row in rows:
            self.assertEqual(exact(back[row["key"]]), exact(row))
            self.assertEqual(set(back[row["key"]]), set(row))
        self.assertNotIn('"starts_history":', db.execute("select payload from observations").fetchone()[0])

    def test_shared_parts_are_stored_once_and_cannot_be_changed(self):
        db = self.ledger()
        rows = sample()
        ff.append(db, rows)
        count = lambda table: db.execute(f"select count(*) from {table}").fetchone()[0]
        self.assertEqual(count("observations"), len(rows))
        self.assertEqual(count("start_histories"), 3)                 # one per player: same history in both fixtures
        # Per player: the book capture at T-50, the one at T-10 and Theo's capture. The other source adds two.
        self.assertEqual(count("contexts"), 3 * 3 + 2)
        for table in ("start_histories", "contexts", "observations"):
            for change in (f"delete from {table}", f"update {table} set {'payload' if table == 'observations' else 'body'}='x'"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(change)

    def test_a_stored_key_is_compared_on_content_and_never_replaced(self):
        db = self.ledger()
        rows = sample()
        self.assertEqual(ff.append(db, rows), (len(rows), 0))
        self.assertEqual(ff.append(db, rows), (0, 0))
        self.assertEqual(ff.append(db, [json.loads(json.dumps(r)) for r in rows]), (0, 0))   # plain lists again
        row = rows[0]
        for change in (dict(outcome_value=3), dict(price=9.5), dict(name="Odegaard"), dict(minutes=84), dict(line=1),
                       dict(starts_history=row["starts_history"][:-1]), dict(capture_label="daily"), dict(tackles=None)):
            self.assertEqual(ff.append(db, [dict(row, **change)]), (0, 1), change)
        self.assertEqual(exact(next(store.Ledger(db).rows("where key=?", (row["key"],)))), exact(row))

    def test_rows_written_the_old_way_are_read_and_compared_as_before(self):
        rows = sample()
        db = self.ledger()
        legacy_append(db, rows[::2])
        self.assertEqual(ff.append(db, rows), (len(rows) - len(rows[::2]), 0))        # same content: no conflict
        self.assertEqual(ff.append(db, [dict(rows[0], outcome_value=5)]), (0, 1))
        back = {r["key"]: r for r in store.Ledger(db).rows()}
        self.assertEqual([exact(back[r["key"]]) for r in rows], [exact(r) for r in rows])
        payloads = dict(db.execute("select key,payload from observations"))
        self.assertIn('"starts_history":', payloads[rows[0]["key"]])       # the old row was left as it was
        self.assertNotIn('"starts_history":', payloads[rows[1]["key"]])

    def test_a_missing_shared_part_is_an_error_not_a_guess(self):
        db = self.ledger()
        ff.append(db, sample())
        db.execute("drop trigger retain_history_deletes")
        db.execute("delete from start_histories")
        with self.assertRaisesRegex(ValueError, "missing start_histories"):
            list(store.Ledger(db).rows())

    def test_export_and_report_are_the_same_for_old_new_and_mixed_ledgers(self):
        rows = sample()
        results = {}
        for kind in ("old", "new", "mixed"):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                with closing(sqlite3.connect(out / "forward.sqlite3")) as db:
                    if kind != "new":
                        legacy_append(db, rows if kind == "old" else rows[::3])
                    if kind != "old":
                        ff.append(db, rows)
                    report = ff.publish_groups(SimpleNamespace(out=out), ff.contract_batches(db),
                                               dict(as_of="2026-12-17T12:00:00Z", identity=dict(
                                                   verified_player_fixtures=1, requested_player_fixtures=2)), 0, 0)
                    whole = ff.publish_groups(SimpleNamespace(out=out), ff.observation_groups(db),
                                              dict(as_of="2026-12-17T12:00:00Z", identity=dict(
                                                  verified_player_fixtures=1, requested_player_fixtures=2)), 0, 0)
                with gzip.open(out / "quotes.csv.gz", "rt", encoding="utf-8", newline="") as f:
                    results[kind] = (f.read(), report, whole)
        self.assertGreater(results["old"][1]["stored_prices"], 0)
        self.assertGreater(results["old"][1]["covered_prices_with_history"], 0)
        self.assertEqual(results["new"], results["old"])
        self.assertEqual(results["mixed"], results["old"])

    def test_the_research_view_gives_whole_rows_for_both_kinds(self):
        rows = sample()
        db = self.ledger()
        legacy_append(db, rows[:5])
        ff.append(db, rows)
        append_ladder(db, [])
        seen = {key: (json.loads(payload), kind, event, player) for key, payload, kind, event, player in db.execute(
            "select key,payload,capture_kind,source_event,source_player from research_observations")}
        self.assertEqual(len(seen), len(rows))
        old_way = {r["key"] for r in rows[:5]}
        for row in rows:
            payload, kind, event, player = seen[row["key"]]
            self.assertEqual((kind, event, player), (row["capture_kind"], row["source_event"], row["source_player"]))
            # A row written the old way is returned as stored. A new one is rebuilt, with null fields left out.
            self.assertEqual(payload, row if row["key"] in old_way else {k: v for k, v in row.items() if v is not None})
        columns = [c[1] for c in db.execute("pragma table_info(research_observations)")]
        self.assertEqual(columns[:16], [*store.COLUMNS, "payload"])
        self.assertEqual(db.execute("select count(*),sum(json_extract(payload,'$.starts_history[0].stat_value') is not null) "
                                    "from research_observations").fetchone(), (len(rows), len(rows)))

    def test_a_ledger_left_by_the_old_code_is_taken_over_as_it_is(self):
        rows = sample()
        ladder = [dict(key="L1", date="2026-12-09", market="shots", side="over", line=0.5, captured_at="2026-12-09T19:10:00Z",
                       offset_minutes=-50.0, capture_kind="theo-full-ladder", source_event="88", source_player="11",
                       scannerHorizon="base", scannerFairOdds=1.9, theoFairOdds=1.8, books={"Bet365": 2.0})]
        db = self.ledger()
        old_ledger(db, rows[:40], ladder)
        before = db.execute("select key,payload from observations order by key").fetchall()
        was = db.execute("select * from research_observations order by key").fetchall()
        self.assertEqual(ff.append(db, rows), (len(rows) - 40, 0))
        self.assertEqual(append_ladder(db, ladder), (0, 0))
        self.assertEqual(db.execute("select key,payload from observations where key in (%s) order by key" % ",".join(
            "?" * 40), [r["key"] for r in rows[:40]]).fetchall(), before)            # old rows are not rewritten
        now = db.execute("select * from research_observations where key in (%s) order by key" % ",".join(
            "?" * 41), [r["key"] for r in rows[:40]] + ["L1"]).fetchall()
        self.assertEqual(now, was)                                                    # and the view shows them as before
        self.assertEqual(db.execute("select count(*) from research_observations").fetchone()[0], len(rows) + 1)
        self.assertEqual(db.execute("select capture_kind,source_event,scanner_fair_odds from research_observations "
                                    "where kind='theo-ladder'").fetchall(), [("theo-full-ladder", "88", 1.9)])
        back = {r["key"]: r for r in store.Ledger(db).rows()}
        self.assertEqual([exact(back[r["key"]]) for r in rows], [exact(r) for r in rows])

    def test_the_ledger_is_several_times_smaller(self):
        rows = []
        for p in range(11, 23):
            rows += rows_for("501", p, n_books=5, lines=(0.5, 1.5, 2.5), captures=("19:10", "19:50"), starts=16)
        sizes = {}
        with tempfile.TemporaryDirectory() as tmp:
            for kind in ("old", "new"):
                path = Path(tmp) / (kind + ".sqlite3")
                with closing(sqlite3.connect(path)) as db:
                    legacy_append(db, rows) if kind == "old" else ff.append(db, rows)
                    db.commit()
                sizes[kind] = path.stat().st_size
        self.assertLess(sizes["new"] * 4, sizes["old"])

    def test_a_history_knows_its_text_and_name(self):
        entries = history(6)
        a, b = store.History(entries), store.History([dict(reversed(list(e.items()))) for e in entries])
        self.assertEqual((a.ref, a.body), (b.ref, b.body))            # key order does not matter
        self.assertEqual(a, entries)
        self.assertEqual(json.dumps(a), json.dumps(entries))
        self.assertNotEqual(store.History(entries[:-1]).ref, a.ref)
        again = store.History.stored(a.body)
        self.assertEqual((again, again.ref, again.csv), (entries, a.ref, json.dumps(again, separators=(",", ":"))))


class ScratchStore(unittest.TestCase):
    def test_joined_rows_keep_each_history_once_and_come_back_exactly(self):
        rows = sample()
        with tempfile.TemporaryDirectory() as tmp:
            scratch = ff.Scratch(tmp)
            try:
                for row in rows:
                    scratch.add_joined(row)
                back = list(scratch.joined())
                self.assertEqual([exact(r) for r in back], [exact(r) for r in rows])
                self.assertEqual(list(scratch.joined()), back)                       # it can be read again
                self.assertEqual(scratch.db.execute("select count(*) from histories").fetchone()[0], 3)
                self.assertTrue(all(isinstance(r["starts_history"], store.History) for r in back))
                self.assertNotIn("available_at", scratch.db.execute("select body from joined").fetchone()[0])
            finally:
                scratch.close()


if __name__ == "__main__":
    unittest.main()
