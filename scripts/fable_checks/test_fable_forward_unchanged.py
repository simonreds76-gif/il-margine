"""PR 3: a fixture whose inputs are the same as when its rows were last stored is counted, not rebuilt.
Anything that could change one of its rows gives a new fingerprint, and then it is rebuilt."""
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
import fable_forward_skip as skip
import fable_forward_store as store
from test_fable_forward_history_rule import FEED, WarehouseCase, fake_native, one_match

KICKOFF = "2026-12-12T15:00:00Z"
NOW = "2026-12-13T00:00:00Z"
FIXTURES = {"F1": ("11", 1, 2), "F2": ("22", 3, 4)}        # native fixture: source event, home, away
PLAYERS = {"11": (101, 102, 103), "22": (201, 202)}       # source event: source (and native) player ids


def quote(event, player, captured="2026-12-12T14:10:00Z", *, book="Bet365", odds=2.0, kind="price", line=0.5,
          market="shots", capture_kind="fixture", planned=-50):
    home, away = {"11": ("Alpha", "Beta"), "22": ("Gamma", "Delta")}[event]
    row = dict(source_event=event, source_player=str(player), name=f"Player {player}", club_text=home, scope="epl",
               kickoff=KICKOFF, captured_at=captured, kind=kind, book=book, market=market, line=line, side="over",
               decimal_odds=odds, capture_kind=capture_kind, capture_status="saved", scheduled_offset_minutes=planned,
               offset_minutes=(ff.datetime.fromisoformat(captured)-ff.datetime.fromisoformat(KICKOFF)).total_seconds()/60,
               home_text=home, away_text=away)
    if kind == "theo":
        row.update(theo_model="m", theo_horizon="base", theo_schema=2, theo_selected=True)
    return row


def window():
    rows = []
    for event, players in PLAYERS.items():
        for player in players:
            for captured in ("2026-12-12T14:10:00Z", "2026-12-12T14:50:00Z"):
                for line in (0.5, 1.5):
                    rows += [quote(event, player, captured, book=book, odds=2.0+line, line=line) for book in ("Bet365", "Kambi")]
                    rows.append(quote(event, player, captured, book="Theo", kind="theo", odds=1.9+line, line=line,
                                      capture_kind="value-fixture"))
    return rows


class World:
    """Everything the join reads, held in memory, with the real resolve(), run(), append and export around it.

    The identity, native-result and history steps are stand-ins that answer from the dictionaries below, so a
    test can change one input and see which fixtures are rebuilt."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.out = self.folder/"out"
        self.files = {Path("a.json.gz"): window()}
        self.decisions = {str(p): dict(status="confirmed", reason="verified-sheet") for ps in PLAYERS.values() for p in ps}
        self.facts = {f: {p: dict(native_club=FIXTURES[f][1], started=True, minutes=90, position="F", shots=p % 3,
                                  shots_on_target=1, fouls_committed=0, fouls_won=0, tackles=1)
                          for p in PLAYERS[FIXTURES[f][0]]} for f in FIXTURES}
        self.evidence = {p: [dict(fixture=str(900+p), date="2026-12-01", kickoff="2026-12-01T19:00:00Z",
                                  available_at="2026-12-01T23:00:00Z", stat_value=1, minutes=90, started=True)]
                         for ps in PLAYERS.values() for p in ps}
        self.built = []          # every start history worked out: (player, market, capture)
        self.code = "code-1"
        warehouse = self.folder/"warehouse.sqlite3"
        with closing(sqlite3.connect(warehouse)) as db:
            db.execute("create table fixture(provider text, match_id text, competition text, when_utc text, home_id text, away_id text)")
            db.executemany("insert into fixture values(?,?,?,?,?,?)",
                           [(FEED, f, "Premier League", KICKOFF, str(h), str(a)) for f, (_, h, a) in FIXTURES.items()])
            db.commit()
        self.args = dict(props=Path("p"), value=self.folder/"value", archive=self.folder/"archive", golden=Path("g"),
                         warehouse=warehouse, first="2026-12-01", last="2026-12-14", out=self.out, feed=FEED)

    # stand-ins -----------------------------------------------------------------------------------------------
    def document(self, path):
        if path in self.files:
            return path
        name = Path(path).name
        if name == "players.json":
            return {f"IMP-{p}": dict(ids=dict(feed=p), status="confirmed") for ps in PLAYERS.values() for p in ps}
        if name == "clubs.json":
            return {f"C{n}": dict(ids=dict(feed=n), name=f"Club {n}") for n in (1, 2, 3, 4)}
        if name == "state.json":
            return dict(teams={})
        return {}

    def clubs_for_fixture(self, *_):
        by_home = {"Alpha": ("C1", "C2"), "Gamma": ("C3", "C4")}
        return lambda scope, kickoff, home_text, away_text, club_text: (*by_home[home_text], by_home[home_text][0])

    def apply_names(self, people, review, names, candidates, day, squads):
        fixture_of = {event: f for f, (event, _, _) in FIXTURES.items()}
        for n in names:
            d = self.decisions[n["source_id"]]
            yield dict(n, fixture=fixture_of[n["event"]], player="IMP-"+n["source_id"], linked_club=n["club"], **d)

    def native_result(self, db, working, feed, eid, home, away, people, pick=None):
        if eid not in self.facts:
            return None, "no-result-yet"
        return ({"home": [], "away": []}, self.facts[eid], dict.fromkeys(ff.MARKET_FIELDS, "agree")), "ok"

    def history(self, db, working, feed, people, evidence=None):
        def as_of(pid, market, capture):
            self.built.append((pid, market, capture))
            return store.History(self.evidence[pid])
        as_of.state = lambda pid, upto: [self.evidence[pid], upto]
        return as_of

    # running -------------------------------------------------------------------------------------------------
    def run(self, now=NOW, **extra):
        self.built.clear()
        stub = SimpleNamespace(close=lambda: None)
        with patch.object(ff, "files", return_value=[(p, "fixture") for p in self.files]), \
             patch.object(ff, "document", side_effect=self.document), \
             patch.object(ff, "prop_observations", side_effect=lambda doc, capture: iter(self.files[doc])), \
             patch.object(ff, "ClubNames", lambda *a: None), patch.object(ff, "disputed_keys", lambda review: set()), \
             patch.object(ff, "fixture_club_lookup", self.clubs_for_fixture), \
             patch.object(ff, "squad_observations", lambda root: []), \
             patch.object(ff, "resolve_moviodds_names", lambda people, names, candidates: {}), \
             patch.object(ff, "apply_names", self.apply_names), patch.object(ff, "native_result", self.native_result), \
             patch.object(ff, "EvidenceLog", lambda *a: stub), patch.object(ff, "dated_start_history", self.history), \
             patch.object(ff, "now_utc", return_value=now), patch.object(ff, "publish_readme", lambda folder, report: None), \
             patch.object(skip, "code_digest", lambda *a, **k: self.code), \
             patch.dict(ff.os.environ, {"ILMARGINE_SCRATCH": str(self.folder)}):
            return ff.run(SimpleNamespace(**self.args, **extra))

    def ledger(self):
        with closing(sqlite3.connect(self.out/"forward.sqlite3")) as db:
            return sorted((store.canonical(r) for r in store.Ledger(db).rows()))

    def export(self):
        with gzip.open(self.out/"quotes.csv.gz", "rt", encoding="utf-8") as f:
            return f.read()


def plain(report):
    """A report without the parts that say how this one run went."""
    return {k: v for k, v in report.items() if k not in ("run", "rows_appended", "existing_conflicts")}


def window_counts(report):
    """What a report says about this run's window, apart from what the ledger already held."""
    return {k: report[k] for k in ("prices_joined", "theo_quotes_joined", "fixtures_with_prices_joined", "identity",
                                   "fixtures_with_any_row_joined", "identity_by_source", "by_book_and_market",
                                   "fixtures_seen", "fixtures_by_check", "observed_prices")}


class UnchangedFixtures(unittest.TestCase):
    def world(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return World(tmp.name)

    def fresh(self, change):
        """What a first, full run stores when it sees the changed inputs from the start."""
        other = self.world()
        change(other)
        other.run()
        return other.ledger()

    def rebuilt(self, w, **extra):
        report = w.run(**extra)
        how = report["run"]["unchanged_fixtures"]
        return report, how, {pid // 100 for pid, _, _ in w.built}      # 1 = fixture F1's players, 2 = F2's

    def test_a_second_run_with_the_same_inputs_rebuilds_nothing(self):
        w = self.world()
        first = w.run()
        stored, exported = w.ledger(), w.export()
        self.assertEqual(first["run"]["unchanged_fixtures"]["mode"], "full")           # nothing recorded before
        self.assertEqual((first["rows_appended"], first["run"]["unchanged_fixtures"]["fixtures_rebuilt"]), (len(stored), 2))
        self.assertTrue(w.built)
        second, how, players = self.rebuilt(w)
        self.assertEqual(how, dict(mode="skip-unchanged", full_because=None, last_full_run=NOW, fixtures_unchanged=2,
                                   fixtures_rebuilt=0, rows_not_rebuilt=len(stored)))
        self.assertEqual((w.built, second["run"]["joined_rows"], second["rows_appended"]), ([], 0, 0))
        self.assertEqual(plain(second), plain(first))            # every count in the report is still the whole window
        self.assertEqual((w.ledger(), w.export()), (stored, exported))

    def test_a_new_capture_rebuilds_only_its_fixture(self):
        def change(world):
            world.files[Path("b.json.gz")] = [quote("11", 101, "2026-12-12T14:55:00Z", odds=3.1, planned=-10)]
        w = self.world()
        w.run()
        change(w)
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], how["fixtures_unchanged"], players), (1, 1, {1}))
        self.assertEqual((report["rows_appended"], report["existing_conflicts"]), (1, 0))
        self.assertEqual(w.ledger(), self.fresh(change))
        self.assertEqual(self.rebuilt(w)[1]["fixtures_rebuilt"], 0)                    # and it is settled again

    def test_a_changed_price_in_a_new_file_is_seen(self):
        # choose_observations drops a quote that two files disagree on: the fixture's rows change, so it is rebuilt.
        w = self.world()
        w.run()
        w.files[Path("b.json.gz")] = [quote("22", 201, odds=9.0)]
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], players), (1, {2}))

    def test_a_corrected_result_rebuilds_its_fixture_and_shows_the_conflicts(self):
        w = self.world()
        w.run()
        before = w.ledger()
        w.facts["F2"][201] = dict(w.facts["F2"][201], shots=5)
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], how["fixtures_unchanged"], players), (1, 1, {2}))
        self.assertEqual((report["rows_appended"], report["existing_conflicts"] > 0), (0, True))
        self.assertEqual(w.ledger(), before)                                           # stored rows are never replaced
        self.assertEqual(self.rebuilt(w)[1]["fixtures_rebuilt"], 0)

    def test_a_late_result_is_joined_when_it_arrives(self):
        w = self.world()
        late = w.facts.pop("F1")
        first, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], players), (1, {2}))
        again, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], how["fixtures_unchanged"], players), (0, 1, set()))
        w.facts["F1"] = late
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], how["fixtures_unchanged"], players), (1, 1, {1}))
        self.assertEqual(w.ledger(), self.fresh(lambda world: None))

    def test_a_changed_identity_decision_rebuilds_its_fixture(self):
        w = self.world()
        w.run()
        w.decisions["102"] = dict(status="probable", reason="verified-sheet")           # still joins, as another status
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], players, report["existing_conflicts"] > 0), (1, {1}, True))
        w.decisions["102"] = dict(status="probable", reason="dated-registry")           # no longer joins
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], players), (1, {1}))
        self.assertEqual(window_counts(report), window_counts(self.world_report(lambda world: world.decisions.update(
            {"102": dict(status="probable", reason="dated-registry")}))))
        self.assertTrue([b for b in report["by_book_and_market"] if b.get("dated-registry")])

    def world_report(self, change):
        other = self.world()
        change(other)
        return other.run()

    def test_new_evidence_for_a_players_past_matches_rebuilds_his_fixture(self):
        w = self.world()
        w.run()
        w.evidence[202] = w.evidence[202]+[dict(fixture="777", date="2026-11-20", kickoff="2026-11-20T19:00:00Z",
                                                 available_at="2026-11-21T02:00:00Z", stat_value=4, minutes=75, started=True)]
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], how["fixtures_unchanged"], players), (1, 1, {2}))

    def test_changed_code_rebuilds_everything(self):
        w = self.world()
        w.run()
        w.code = "code-2"
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["fixtures_rebuilt"], how["fixtures_unchanged"], players), (2, 0, {1, 2}))
        self.assertEqual((report["rows_appended"], report["existing_conflicts"]), (0, 0))

    def test_a_full_run_rebuilds_everything_and_counts_the_same(self):
        w = self.world()
        first = w.run()
        quiet = w.run()
        report, how, players = self.rebuilt(w, full=True)
        self.assertEqual((how["mode"], how["full_because"], how["fixtures_rebuilt"], players), ("full", "asked", 2, {1, 2}))
        self.assertEqual(plain(report), plain(quiet))
        self.assertEqual(plain(report), plain(first))
        self.assertEqual((report["rows_appended"], report["existing_conflicts"]), (0, 0))

    def test_a_full_run_comes_round_by_itself(self):
        w = self.world()
        w.run()
        self.assertEqual(self.rebuilt(w)[1]["mode"], "skip-unchanged")
        w.run(now="2026-12-19T23:59:00Z")
        with closing(sqlite3.connect(w.out/"forward.sqlite3")) as db:
            self.assertEqual(db.execute("select at,mode,fixtures_rebuilt,fixtures_unchanged from join_runs order by at").fetchall(),
                             [(NOW, "full", 2, 0), ("2026-12-19T23:59:00Z", "skip-unchanged", 0, 2)])
        w.args["last"] = "2026-12-21"
        report = w.run(now="2026-12-20T00:00:00Z")
        self.assertEqual((report["run"]["unchanged_fixtures"]["mode"], report["run"]["unchanged_fixtures"]["full_because"]),
                         ("full", "last full run is 7 days old or more"))
        report = w.run(now="2026-12-21T00:00:00Z", full_every_days=0)      # 0: full runs only when asked for
        self.assertEqual(report["run"]["unchanged_fixtures"]["mode"], "skip-unchanged")

    def test_a_run_stopped_during_the_append_records_nothing(self):
        w = self.world()

        def stopped(db, rows):
            raise ff.DeadlineReached()
        with patch.object(ff, "append", stopped), self.assertRaises(ff.DeadlineReached):
            w.run()
        report, how, players = self.rebuilt(w)
        self.assertEqual((how["mode"], how["fixtures_rebuilt"], players), ("full", 2, {1, 2}))
        self.assertEqual(report["rows_appended"], len(w.ledger()))

    def test_rows_that_do_not_join_are_still_counted_each_run(self):
        w = self.world()
        w.facts["F1"][103] = dict(w.facts["F1"][103], minutes=0)                        # on the sheet, did not play
        first = w.run()
        second = w.run()
        self.assertEqual(second["run"]["unchanged_fixtures"]["fixtures_unchanged"], 2)
        held = [b for b in first["by_book_and_market"] if b.get("no-verified-player-outcome")]
        self.assertTrue(held)
        self.assertEqual(plain(second), plain(first))


class Marks(unittest.TestCase):
    def test_a_names_mark_covers_every_row_and_not_their_order(self):
        rows = [quote("11", 101, captured, book=book) for captured in ("2026-12-12T14:10:00Z", "2026-12-12T14:50:00Z")
                for book in ("Bet365", "Kambi")]

        def marks(rows):
            made = skip.NameMarks()
            for row in rows:
                made.add("k", row)
            return made.mark("k")
        base = marks(rows)
        self.assertEqual(base[1], 4)
        self.assertEqual(marks(rows[::-1]), base)
        self.assertEqual(marks([dict(reversed(list(r.items()))) for r in rows]), base)       # field order does not matter
        for changed in (rows[:-1], rows+[rows[0]], rows[:3]+[dict(rows[3], decimal_odds=2.05)],
                        rows[:3]+[dict(rows[3], capture_status="done")], rows[:3]+[dict(rows[3], line=1)],
                        rows[:2]+[rows[2], rows[2]]):
            self.assertNotEqual(marks(changed), base)

    def test_the_last_capture_is_the_latest_time_not_the_last_text(self):
        made = skip.NameMarks()
        for captured in ("2026-12-12T14:10:05.573000Z", "2026-12-12T14:10:05Z", "2026-12-12T14:10:04Z"):
            made.add("k", quote("11", 101, captured))
        self.assertEqual(made.last_capture("k"), "2026-12-12T14:10:05.573000Z")
        self.assertIn("k", made)
        self.assertNotIn("other", made)

    def test_a_fingerprint_moves_with_each_of_its_parts(self):
        names = [["n1", "mark", 4, dict(status="confirmed"), 101, 1, ["state"]], ["n2", "mark", 2, {}, 102, 1, []]]
        base = skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="agree")], names, "rule", "code")
        self.assertEqual(skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="agree")], names[::-1], "rule", "code"), base)
        for other in (skip.fingerprint("F2", [{101: dict(shots=1)}, dict(shots="agree")], names, "rule", "code"),
                      skip.fingerprint("F1", [{101: dict(shots=2)}, dict(shots="agree")], names, "rule", "code"),
                      skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="differ")], names, "rule", "code"),
                      skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="agree")], names[:1], "rule", "code"),
                      skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="agree")], names, "rule-2", "code"),
                      skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="agree")], names, "rule", "code-2"),
                      skip.fingerprint("F1", [{101: dict(shots=1)}, dict(shots="agree")],
                                       [names[0][:6]+[["state", "more"]], names[1]], "rule", "code")):
            self.assertNotEqual(other, base)

    def test_the_code_hash_covers_the_join_and_moves_when_a_file_changes(self):
        modules = skip.local_modules()
        for name in ("fable_forward", "fable_forward_store", "fable_forward_skip", "fable_forward_inputs", "fable_dataset",
                     "fable_theo_ladder", "football_prop_names", "football_identity_names"):
            self.assertIn(name, modules)
        self.assertTrue(all(path.parent == Path(ff.__file__).resolve().parent for path in modules.values()))
        self.assertFalse([name for name in modules if name.startswith("test_")])
        base = skip.code_digest()
        self.assertEqual(skip.code_digest(), base)
        target = modules["fable_dataset"]
        self.assertNotEqual(skip.code_digest(read=lambda path: path.read_bytes()+(b"#" if path == target else b"")), base)

    def test_code_digest_is_the_same_when_the_join_runs_as_a_script(self):
        # run-fable-forward.ps1 starts fable_forward.py directly, so the join is __main__
        # and there is no "fable_forward" entry in sys.modules.
        import sys
        imported = skip.code_digest()
        names = sorted(skip.local_modules())
        with patch.dict(sys.modules):
            del sys.modules["fable_forward"]
            sys.modules["__main__"] = ff
            self.assertEqual(sorted(skip.local_modules()), names)
            self.assertEqual(skip.code_digest(), imported)


    def test_a_loaded_name_with_no_file_behind_it_is_left_out_of_the_code_hash(self):
        # A helper patched in from a session read from standard input says its file is "<stdin>" in the current folder.
        import sys
        import types
        base = skip.code_digest()
        ghost = types.ModuleType("ghost")
        ghost.__file__ = str(Path(ff.__file__).resolve().parent/"<stdin>")

        def helper():
            pass
        helper.__module__ = "ghost"
        with patch.dict(sys.modules, {"ghost": ghost}), patch.object(ff, "ghost_helper", helper, create=True):
            self.assertNotIn("<stdin>", skip.local_modules())
            self.assertEqual(skip.code_digest(), base)


class Record(unittest.TestCase):
    def test_what_is_recorded_is_read_back_and_cannot_be_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"forward.sqlite3"
            empty = skip.Unchanged.load(path, NOW)
            self.assertEqual((empty.known, empty.full, empty.reason), ({}, True, "no full run recorded"))
            self.assertFalse(empty.same("F1", "a"))
            self.assertFalse(empty.same("F2", "b"))
            with closing(sqlite3.connect(path)) as db:
                empty.record(db, NOW)
                empty.record(db, NOW)                                                    # a repeat adds nothing
                self.assertEqual(db.execute("select * from joined_fixtures order by 1").fetchall(),
                                 [("F1", "a", NOW), ("F2", "b", NOW)])
                for change in ("delete from joined_fixtures", "update joined_fixtures set fingerprint='x'",
                               "delete from join_runs", "update join_runs set mode='x'"):
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute(change)
            later = skip.Unchanged.load(path, "2026-12-14T00:00:00Z")
            self.assertEqual((later.full, later.last_full), (False, NOW))
            self.assertTrue(later.same("F1", "a"))
            self.assertFalse(later.same("F1", "c"))                                      # the last call for a fixture stands
            self.assertFalse(later.same("F3", "a"))
            self.assertTrue(later.same("F2", "b"))
            with closing(sqlite3.connect(path)) as db:
                later.record(db, "2026-12-14T00:00:00Z")
            again = skip.Unchanged.load(path, "2026-12-15T00:00:00Z")
            self.assertEqual(again.known, {"F1": {"a", "c"}, "F2": {"b"}, "F3": {"a"}})
            self.assertTrue(again.same("F1", "a"))                                       # an earlier state that comes back
            asked = skip.Unchanged.load(path, "2026-12-15T00:00:00Z", full=True)
            self.assertEqual((asked.full, asked.reason, asked.same("F1", "a")), (True, "asked", False))

    def test_a_ledger_from_before_this_change_has_nothing_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"forward.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                store.schema(db)
                db.commit()
            self.assertEqual(skip.Unchanged.load(path, NOW).known, {})


class EvidenceState(WarehouseCase):
    """The part of a fingerprint that stands for a player's start histories: what they can draw on up to a moment."""

    def state_and_histories(self, w, upto="2026-12-05T19:10:00Z"):
        working = sqlite3.connect(":memory:")
        self.addCleanup(working.close)
        with patch.object(ff, "native_result", fake_native(w)):
            as_of = self.started(w, working)
            captures = ("2026-12-02T12:00:00Z", "2026-12-04T19:10:00Z", upto)
            return skip.text(as_of.state(11, upto)), [as_of(11, "shots", c) for c in captures]

    def test_what_arrives_after_the_last_capture_changes_nothing(self):
        w = self.warehouse()
        game = one_match(w)
        state, histories = self.state_and_histories(w)
        self.assertTrue(histories[-1])
        later = "2026-12-08T04:00:00Z"                     # a new match, and the old one downloaded again and corrected
        w.listing(later, {101: game, 202: dict(home=1, away=4, kickoff="2026-12-07T19:00:00Z")})
        lineup = w.family(202, "lineups", later, dict(v=1))
        w.family(202, "stats", later, dict(v=1))
        w.played(202, 11, 1, w.family(202, "player-stats", later, dict(values={"11": 4})), lineup)
        w.family(101, "player-stats", later, dict(values={"11": 3}))
        self.assertEqual(self.state_and_histories(w), (state, histories))
        # An old season filled in afterwards: the match is before the capture, its downloads are not.
        one_match(w, eid=55, at="2026-12-09T03:00:00Z", kickoff="2026-11-25T19:00:00Z", shots=1)
        self.assertEqual(self.state_and_histories(w), (state, histories))
        self.assertNotEqual(self.state_and_histories(w, upto="2026-12-09T19:10:00Z")[0], state)   # a later capture sees it

    def test_evidence_dated_before_the_last_capture_changes_the_state(self):
        w = self.warehouse()
        one_match(w)
        state, histories = self.state_and_histories(w)
        # An older match turns up in the warehouse with downloads dated before the capture (a merged or rebuilt log).
        one_match(w, eid=55, at="2026-11-25T23:00:00Z", kickoff="2026-11-25T19:00:00Z", shots=1)
        new_state, new_histories = self.state_and_histories(w)
        self.assertNotEqual(new_state, state)
        self.assertNotEqual(new_histories, histories)

    def test_a_correction_before_the_last_capture_changes_the_state(self):
        w = self.warehouse()
        one_match(w)
        state, histories = self.state_and_histories(w)
        w.family(101, "player-stats", "2026-12-03T04:00:00Z", dict(values={"11": 3}))
        new_state, new_histories = self.state_and_histories(w)
        self.assertNotEqual(new_state, state)
        self.assertNotEqual(new_histories, histories)


if __name__ == "__main__":
    unittest.main()
