"""PR 1: the forward join reads, chooses and joins through an on-disk scratch table, with the same results."""
import gzip
import json
import random
import sqlite3
import tempfile
import tracemalloc
import unittest
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fable_forward as ff
import fable_forward_guard as guard


def obs(event, player, captured, *, odds=2.0, kind="price", book="Bet365", source=None, capture_kind="sweep",
        offset=-50, line=0.5, market="shots"):
    row = dict(source_event=str(event), source_player=str(player), name=f"P{player}", club_text="C", scope="epl",
               kickoff="2026-12-12T15:00:00Z", captured_at=captured, kind=kind, book=book, market=market, line=line,
               side="over", decimal_odds=odds, offset_minutes=offset, capture_kind=capture_kind,
               capture_status="saved", scheduled_offset_minutes=-50, home_text="H", away_text="A")
    if source:
        row["source"] = source
    if kind == "theo":
        row.update(theo_model="m", theo_horizon="base", theo_schema=2)
    return row


def mixed_rows(n_events=30, seed=7):
    """Interleaved rows from many events and both sources, with repeats, conflicts, late rows and replacements."""
    rng = random.Random(seed)
    rows = []
    for i in range(n_events * 12):
        event = rng.randrange(n_events)
        source = ff.MOVIODDS_SOURCE if rng.random() < .3 else None
        captured = f"2026-12-12T14:{rng.randrange(3):02d}:00Z"
        kind = rng.choice(["sweep", "fixture", "value-bets", "value-fixture"])
        offset = 5 if rng.random() < .05 else -50
        odds = rng.choice([2.0, 2.0, 2.0, 2.1])
        rows.append(obs(event, rng.randrange(3), captured, odds=odds, source=source, capture_kind=kind, offset=offset))
    return rows


def staged_result(rows, folder):
    scratch = ff.Scratch(folder)
    try:
        for row in rows:
            scratch.add_raw(row)
        counts = ff.choose_staged(scratch)
        return list(scratch.chosen()), counts, scratch
    except Exception:
        scratch.close()
        raise


class ChooseStagedTests(unittest.TestCase):
    def test_same_rows_order_and_counts_as_choose_observations(self):
        for seed in range(5):
            rows = mixed_rows(seed=seed)
            expected, conflicts, late = ff.choose_observations(rows)
            with tempfile.TemporaryDirectory() as tmp:
                got, counts, scratch = staged_result(rows, tmp)
                scratch.close()
            self.assertEqual(got, json.loads(json.dumps(expected)), seed)
            self.assertTrue(conflicts and late, "the sample must exercise conflicts and late rows")
            self.assertEqual(counts["quote_conflicts"], len(conflicts))
            self.assertEqual(counts["at_or_after_kickoff"], len(late))
            self.assertEqual(counts["observed_prices"], sum(r["kind"] == "price" for r in expected))
            self.assertEqual(counts["first_saved_capture"], min(r["captured_at"] for r in expected))

    def test_fixture_capture_replaces_but_keeps_first_position(self):
        a, b = obs(1, 1, "2026-12-12T14:00:00Z"), obs(2, 1, "2026-12-12T14:00:00Z")
        a_fixture = dict(a, capture_kind="fixture", capture_status="fixture-saved")
        rows = [a, b, a_fixture]
        expected, _, _ = ff.choose_observations(rows)
        with tempfile.TemporaryDirectory() as tmp:
            got, _, scratch = staged_result(rows, tmp)
            scratch.close()
        self.assertEqual([r["source_event"] for r in got], ["1", "2"])
        self.assertEqual(got[0]["capture_status"], "fixture-saved")
        self.assertEqual(got, expected)

    def test_rows_with_one_key_always_share_a_group(self):
        statshub, movi = obs(5, 1, "2026-12-12T14:00:00Z"), obs(5, 1, "2026-12-12T14:00:00Z", source=ff.MOVIODDS_SOURCE)
        self.assertNotEqual(ff.obs_key(statshub), ff.obs_key(movi))
        self.assertNotEqual(ff.observation_group(statshub), ff.observation_group(movi))
        self.assertEqual(ff.observation_group(statshub), ff.observation_group(dict(statshub, source="statshub")))

    def test_rows_are_re_iterable_for_the_two_resolve_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, scratch = staged_result(mixed_rows(), tmp)
            chosen = scratch.chosen()
            self.assertEqual(list(chosen), list(chosen))
            scratch.close()

    def test_memory_does_not_grow_with_the_number_of_fixtures(self):
        def peak(n_events):
            rows = mixed_rows(n_events=n_events)
            with tempfile.TemporaryDirectory() as tmp:
                scratch = ff.Scratch(tmp)
                tracemalloc.start()
                for row in rows:
                    scratch.add_raw(row)
                ff.choose_staged(scratch)
                for _ in scratch.chosen():
                    pass
                _, top = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                scratch.close()
            return top

        def list_peak(n_events):
            rows = mixed_rows(n_events=n_events)
            tracemalloc.start()
            kept = []
            for row in rows:
                kept.append(dict(row))
            ff.choose_observations(kept)
            _, top = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            return top

        small, large, old_large = peak(50), peak(800), list_peak(800)
        # 16 times the fixtures: the list-based way grows with them, the scratch table barely does.
        self.assertLess(large, old_large / 10, (small, large, old_large))
        self.assertLess(large, 1_000_000, (small, large))  # under 1 MB for 9,600 rows: nothing per row is kept


class ScanInputsTests(unittest.TestCase):
    def test_scan_passes_the_same_rows_in_the_same_order_as_read_inputs(self):
        rows_by_file = {Path(f"f{i}.json.gz"): [obs(i, p, "2026-12-12T14:00:00Z") for p in range(3)] for i in range(4)}
        rows_by_file[Path("f1.json.gz")].append(obs(1, 9, "2026-12-12T14:00:00Z") | {"kickoff": "2026-11-01T15:00:00Z"})
        args = SimpleNamespace(props=Path("p"), value=Path("v"), archive=Path("/no-archive"),
                               first="2026-12-01", last="2026-12-14")
        with patch.object(ff, "files", return_value=[(p, "sweep") for p in rows_by_file]), \
             patch.object(ff, "document", side_effect=lambda p: p), \
             patch.object(ff, "prop_observations", side_effect=lambda doc, capture: iter(rows_by_file[doc])):
            listed, processed, bad, inventory = ff.read_inputs(args, "2026-12-13T00:00:00Z")
            kept = []
            processed2, bad2, inventory2 = ff.scan_inputs(args, "2026-12-13T00:00:00Z", kept.append)
        self.assertEqual(listed, kept)
        self.assertEqual(len(kept), 12)  # the November row is outside the window
        self.assertEqual((processed, bad, inventory), (processed2, bad2, inventory2))


class HistoryCacheTests(unittest.TestCase):
    def test_a_fixture_dropped_from_the_cache_is_rebuilt_without_a_duplicate_key(self):
        working = sqlite3.connect(":memory:")
        self.addCleanup(working.close)
        working.execute("create table player_match(fixture text, native_player integer, primary key(fixture,native_player))")
        working.execute("create table offers(key text primary key)")

        def fake_native(db, work, feed, eid, home, away, people):
            work.execute("insert into player_match values(?,?)", (eid, 1))
            return ("sheet", {1: dict(started=True)}, {}), "ok"

        with patch.object(ff, "HISTORY_FIXTURES_CACHED", 1), patch.object(ff, "native_result", fake_native):
            as_of = ff.dated_start_history(None, working, "bsd", {})
            for eid in ("A", "B", "A", "B", "A"):  # each call evicts the other fixture
                result, why = as_of.historical_fixture(eid, 1, 2)
                self.assertEqual(why, "ok")
        self.assertEqual(working.execute("select count(*) from player_match").fetchone()[0], 0)


class AsOfHistoryTests(unittest.TestCase):
    def test_as_of_matches_the_old_rule_for_every_capture_and_market(self):
        rng = random.Random(11)
        receipts = lambda day, h: [f"2026-{day}T{h:02d}:00:00Z"] * 6
        fixtures = {}
        for n in range(40):
            day = f"{10 + n // 28:02d}-{1 + n % 28:02d}"
            fixtures[f"E{n}"] = (f"2026-{day}T15:00:00Z", receipts(day, rng.choice([17, 18, 23])))
        players = {pid: rng.sample(sorted(fixtures), 25) for pid in (11, 12, 13)}

        class FakeDb:
            def execute(self, sql, params):
                pid = int(params[1])
                rows = [(eid, fixtures[eid][0], 1, 2, rng_team[pid, eid], *fixtures[eid][1]) for eid in players[pid]]
                return SimpleNamespace(fetchall=lambda: sorted(rows, key=lambda r: (r[1], r[0]), reverse=True))

        rng_team = {(pid, eid): rng.choice([1, 1, 1, 2]) for pid in players for eid in fixtures}
        facts = {}
        for eid in fixtures:
            by = {}
            for pid in players:
                if rng.random() < .85:
                    by[pid] = dict(native_club=rng.choice([1, 1, 2]), started=rng.random() < .7,
                                   minutes=rng.choice([0, 30, 90]), shots=rng.choice([None, 0, 2]), fouls_committed=1)
            facts[eid] = None if rng.random() < .1 else ("sheet", by, {})

        def fake_native(db, work, feed, eid, home, away, people):
            return (facts[eid], "ok") if facts[eid] else (None, "missing")

        working = sqlite3.connect(":memory:")
        self.addCleanup(working.close)
        with patch.object(ff, "native_result", fake_native), patch.object(ff, "HISTORY_FIXTURES_CACHED", 3), \
             patch.object(ff, "HISTORY_PLAYERS_CACHED", 2), patch.object(ff, "HISTORY_AS_OF_CACHED", 4):
            as_of = ff.dated_start_history(FakeDb(), working, "bsd", {})
            checked = 0
            for pid in players:
                for market in ("shots", "fouls_committed", "tackles"):
                    for day in range(1, 29, 3):
                        capture = f"2026-11-{day:02d}T{rng.choice([12, 16, 21])}:30:00Z"
                        expected = []
                        for row in ff.history_before(as_of.records(pid), capture):
                            native, _ = fake_native(None, None, None, row["fixture"], 1, 2, None)
                            fact = native[1].get(pid) if native else None
                            if fact and "started" in fact and fact["native_club"] == row["team"] \
                                    and fact.get(market) is not None and (fact.get("minutes") or 0) > 0:
                                expected.append({**{k: row[k] for k in ("fixture", "date", "kickoff", "available_at")},
                                                 "stat_value": fact[market], "minutes": fact["minutes"],
                                                 "started": fact["started"]})
                        self.assertEqual(as_of(pid, market, capture), expected)
                        checked += bool(expected)
            self.assertGreater(checked, 10)


class RunPlumbingTests(unittest.TestCase):
    """run() through the scratch table gives the same ledger, export and report as the list-based run."""

    def fake_resolve(self, args, captured, cutoff, emit=None):
        rows = []
        emit = emit or rows.append
        reasons, missed = Counter(), defaultdict(set)
        for row in captured:
            if row["source_player"] == "2":
                b = (row["kind"], ff.canonical_book(row["book"]), row["market"], row.get("source", ff.STATSHUB_SOURCE))
                reasons[(*b, "no-verified-player-outcome")] += 1
                missed[b].add(row["source_event"])
                continue
            emit(dict(row, date=row["kickoff"][:10], fixture="F" + row["source_event"], price=row["decimal_odds"],
                      player_identity_id="IMP-" + row["source_player"], native_player=int(row["source_player"]),
                      native_club=7, outcome_value=1, capture_label="T-50", starts_history=[],
                      minutes=90, position="F", started=True, identity_rule="r", identity_status="confirmed"))
        coverage = {s: dict(requested_player_fixtures=0, verified_player_fixtures=0) for s in
                    (ff.STATSHUB_SOURCE, ff.MOVIODDS_SOURCE)}
        return rows, coverage, reasons, missed, {"F1": "epl"}, {"F1": "ok"}, {}

    def reference_run(self, args):
        """The list-based run() from c4c698f, kept here as the reference."""
        cutoff = ff.now_utc()
        raw, inputs, bad, moviodds = ff.read_inputs(args, cutoff)
        ladder_rows, ladder_errors = ff.read_ladder(args.value, args.first, args.last, cutoff)
        observed, conflicts, late = ff.choose_observations(raw)
        rows, coverage, reasons, missed, known, checked, errors = ff.resolve(args, observed, cutoff)
        actual = [r for r in rows if r["kind"] == "price"]
        metrics = defaultdict(Counter)
        for row in rows:
            metrics[row["kind"], ff.canonical_book(row["book"]), row["market"], row.get("source", ff.STATSHUB_SOURCE)]["joined"] += 1
        for (kind, book, market, source, reason), n in reasons.items():
            metrics[kind, book, market, source][reason] += n
        for b, players in missed.items():
            metrics[b]["unmatched_players"] = len(players)
        all_books = [dict(kind=k[0], book=k[1], market=k[2], source=k[3], **m) for k, m in sorted(metrics.items())]
        movi_joined = [r for r in actual if r.get("source") == ff.MOVIODDS_SOURCE]
        moviodds.update(joined_prices=len(movi_joined), joined_fixtures=len({r["fixture"] for r in movi_joined}))
        report = dict(as_of=cutoff, archive_revision=None, first_fixture_date=args.first, last_fixture_date=args.last,
                      leagues=list(ff.LEAGUES.values()), fixtures_seen=len(known),
                      fixtures_with_prices_joined=len({r["fixture"] for r in actual}),
                      fixtures_with_any_row_joined=len({r["fixture"] for r in rows}), prices_joined=len(actual),
                      theo_quotes_joined=len(rows) - len(actual), pricing_inputs=len(inputs),
                      input_errors={**bad, **ladder_errors},
                      observed_prices=sum(r["kind"] == "price" for r in observed),
                      first_saved_capture=min((r["captured_at"] for r in observed), default=None),
                      quote_conflicts=len(conflicts), at_or_after_kickoff=len(late), identity=coverage[ff.STATSHUB_SOURCE],
                      identity_by_source=coverage, moviodds_archive=moviodds,
                      fixtures_by_check=dict(Counter(checked.values())), held_body_errors=errors,
                      by_book_and_market=all_books)
        return ff.deliver(args, rows, report, ladder_rows)

    def test_new_run_matches_the_list_based_run(self):
        rows = mixed_rows(n_events=6, seed=3)
        for i, row in enumerate(rows):
            if i % 4 == 0:
                row.update(kind="theo", book="Theo", theo_model="m", theo_horizon="base", theo_schema=2,
                           capture_kind="value-fixture", theo_selected=True)
        files = {Path(f"f{i}.json.gz"): rows[i::3] for i in range(3)}
        outputs = {}
        for name in ("reference", "new"):
            with tempfile.TemporaryDirectory() as tmp:
                args = SimpleNamespace(props=Path("p"), value=Path(tmp) / "value", archive=Path(tmp) / "archive",
                                       first="2026-12-01", last="2026-12-14", out=Path(tmp) / "out")
                with patch.object(ff, "files", return_value=[(p, "sweep") for p in files]), \
                     patch.object(ff, "document", side_effect=lambda p: p), \
                     patch.object(ff, "prop_observations", side_effect=lambda doc, capture: iter(files[doc])), \
                     patch.object(ff, "resolve", self.fake_resolve), \
                     patch.object(ff, "now_utc", return_value="2026-12-13T00:00:00Z"), \
                     patch.object(ff, "check_projected", lambda projected: None), \
                     patch.object(ff, "publish_readme", lambda folder, report: None), \
                     patch.dict(ff.os.environ, {"ILMARGINE_SCRATCH": tmp}):
                    report = self.reference_run(args) if name == "reference" else ff.run(args)
                with closing(sqlite3.connect(args.out / "forward.sqlite3")) as db:
                    ledger = db.execute("select key,payload from observations order by key").fetchall()
                with gzip.open(args.out / "quotes.csv.gz", "rt", encoding="utf-8") as f:
                    quotes = f.read()
                saved = json.loads((args.out / "report.json").read_text(encoding="utf-8"))
                outputs[name] = (ledger, quotes, report, saved)
        ref, new = outputs["reference"], outputs["new"]
        self.assertTrue(ref[0], "the sample must join rows")
        self.assertEqual(new[0], ref[0])
        self.assertEqual(new[1], ref[1])
        run_stats = new[2].pop("run")
        self.assertEqual(new[2], ref[2])
        self.assertEqual({k: v for k, v in new[3].items() if k != "run"}, ref[3])
        self.assertEqual(set(run_stats["minutes_by_stage"]), {"read_inputs", "choose", "resolve", "append", "export"})
        self.assertIn("peak_memory_mb", new[3]["run"])


class GuardTests(unittest.TestCase):
    def test_start_is_refused_without_disk_space_or_commit_headroom(self):
        gib = guard.GIB
        ok = guard.preflight([Path("D:/out")], 10, 4, headroom=lambda: 8 * gib, free=lambda p: 30 * gib)
        self.assertEqual(ok["commit_headroom_gb"], 8)
        with self.assertRaisesRegex(guard.StartRefused, "free"):
            guard.preflight([Path("D:/out")], 10, 4, headroom=lambda: 8 * gib, free=lambda p: 5 * gib)
        with self.assertRaisesRegex(guard.StartRefused, "commit headroom"):
            guard.preflight([Path("D:/out")], 10, 4, headroom=lambda: 3 * gib, free=lambda p: 30 * gib)
        unknown = guard.preflight([Path("D:/out")], 10, 4, headroom=lambda: None, free=lambda p: 30 * gib)
        self.assertIsNone(unknown["commit_headroom_gb"])

    def test_cap_is_a_no_op_off_windows_and_peak_is_reported(self):
        with patch.object(guard.sys, "platform", "linux"):
            self.assertFalse(guard.apply_memory_cap(2048))
            self.assertIsNone(guard.commit_headroom_bytes())
        self.assertGreater(guard.peak_memory_mb(), 0)

    def test_scratch_goes_where_configured(self):
        with patch.dict(guard.os.environ, {"ILMARGINE_SCRATCH": "/x/scratch"}):
            self.assertEqual(guard.scratch_root(), Path("/x/scratch"))
        with patch.dict(guard.os.environ, {}, clear=True), patch.object(guard.sys, "platform", "win32"):
            self.assertEqual(guard.scratch_root(), Path("D:/IlMargine/tmp"))


if __name__ == "__main__":
    unittest.main()


class InterruptedRunTests(unittest.TestCase):
    """19 Dec 2026: Task Scheduler cut a run off at its 2 h limit; its scratch stayed on D: and the next
    run refused to start with 8.7 GB free."""

    def test_each_stage_frees_its_scratch_file_when_done(self):
        # closing() inside the folder's with: Windows cannot remove a database file that is still open.
        with tempfile.TemporaryDirectory() as tmp, closing(ff.Scratch(tmp)) as scratch:
            for row in mixed_rows():
                scratch.add_raw(row)
            ff.choose_staged(scratch)
            self.assertTrue((Path(tmp) / "raw.sqlite3").exists())
            scratch.drop("raw")
            self.assertFalse((Path(tmp) / "raw.sqlite3").exists())
            self.assertTrue(list(scratch.chosen()), "chosen rows still readable after raw is gone")
            scratch.drop("chosen")
            self.assertFalse((Path(tmp) / "chosen.sqlite3").exists())
            self.assertTrue(guard.is_scratch_folder(Path(tmp)), "a run's own folder is recognised as scratch")
            scratch.add_joined({"x": 1})
            self.assertEqual(list(scratch.joined()), [{"x": 1}])

    def test_old_scratch_is_removed_and_everything_else_is_left_alone(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folders = {
                "fable-forward-old": [guard.SCRATCH_MARKER, "raw.sqlite3", "etilqs_abc"],   # stale scratch: goes
                "fable-forward-9oa89aji": ["forward-scratch.sqlite3"],                    # PR 1 style, stale: goes
                "fable-forward-live": [guard.SCRATCH_MARKER, "joined.sqlite3"],           # recent: stays
                "fable-forward-run": ["run-fable-forward.ps1", "release.txt"],            # launcher folder: stays
                "fable-forward-repair-20261214": ["forward.sqlite3", "forward.sqlite3-journal"],  # repair copy: stays
                "fable-forward-mixed": [guard.SCRATCH_MARKER, "notes.md"],                # unexpected file: stays
                "keep-me": [guard.SCRATCH_MARKER, "raw.sqlite3"],                         # other prefix: stays
            }
            now = 1_800_000_000
            for name, files in folders.items():
                folder = root / name
                folder.mkdir()
                for f in files:
                    (folder / f).write_bytes(b"x")
                age = 600 if name == "fable-forward-live" else 7 * 3600
                for path in [folder, *folder.iterdir()]:
                    os.utime(path, (now - age, now - age))
            (root / "fable-forward-run" / "sub").mkdir()
            os.utime(root / "fable-forward-run", (now - 7 * 3600, now - 7 * 3600))
            removed = guard.remove_stale_scratch(root, "fable-forward-", 6, now=now)
            self.assertEqual(removed, ["fable-forward-9oa89aji", "fable-forward-old"])
            self.assertEqual(sorted(p.name for p in root.iterdir()),
                             sorted(set(folders) - {"fable-forward-9oa89aji", "fable-forward-old"}))
            self.assertEqual(guard.remove_stale_scratch(None, "fable-forward-", 6), [])
            self.assertEqual(guard.remove_stale_scratch(root, "fable-forward-", 0, now=now), [])

    def test_deadline_stops_an_append_and_rolls_it_back(self):
        rows = [dict(key=f"k{i}", date="2026-12-12", fixture="F", kind="price", book="Bet365", market="shots",
                     side="over", line=0.5, price=2.0, captured_at="2026-12-12T14:00:00Z", player_identity_id="IMP-1",
                     native_player=1, native_club=2, outcome_value=1, offset_minutes=-50) for i in range(30000)]
        with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(Path(tmp) / "forward.sqlite3")) as db:
            self.assertEqual(ff.append(db, rows[:5]), (5, 0))
            calls = iter([False, False] + [True] * 10)  # set_deadline, on time at row 0, out of time at row 20,000
            with patch.object(ff.time, "monotonic", side_effect=lambda: 2e9 if next(calls) else 0.0):
                ff.set_deadline(1)
                try:
                    with self.assertRaises(ff.DeadlineReached):
                        ff.append(db, rows)
                finally:
                    ff.set_deadline(0)
            self.assertEqual(db.execute("select count(*) from observations").fetchone()[0], 5)
            self.assertIsNone(ff._DEADLINE)
