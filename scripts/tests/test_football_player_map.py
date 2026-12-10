import contextlib
import gzip
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import football_player_map as players
import football_identity_evidence as evidence
from hosted_match_store import save_observation


class Archive:
    """Write the same packed bodies, fixture pointers and revisions as the private backup."""
    def __init__(self, root):
        self.root = root

    def put(self, key, value, replace=True):
        path = self.root / key
        if "/bodies/" in key:
            path = path.parent / path.name[:2] / path.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")


class PlayerMap(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Archive(self.root)
        self.put = self.store.put
        self.put("identity/clubs.json", {
            key: {"id": key, "ids": {"feed": n}, "national": n == 50}
            for n, key in [(10, "IMC-00001"), (20, "IMC-00002"), (50, "IMC-00003")]
        })
        self.put("identity/leagues.json", {"IML-0001": {"id": "IML-0001"}})
        self.registry = {"101": {"name": "Alex Silva", "date_of_birth": "2000-05-01", "team_id": 10,
                                 "position": "FW", "national_team_id": 50},
                         "102": {"name": "Alex Silva", "date_of_birth": "2002-08-14", "team_id": 10}}
        self.put("registry/players.json", self.registry)
        self.dates = {}
        self.squad(10, "2026-01-01", 101, 102)
        self.put("bets/settled-history.json", ["original result"])

    def squad(self, club, day, *ids):
        self.dates[str(club)] = day + "T08:30:00Z"
        self.put("registry/state.json", {"squads": self.dates})
        self.put(f"registry/squads/{club}.json", [{"id": i, "name": "Alex Silva"} for i in ids])

    def lineup(self, event, day, away_ids, *, status="confirmed", team=20, bench=()):
        kickoff = day + "T18:00:00Z"
        state = {"fixture": {"id": event, "event_date": kickoff, "home_team_id": 10, "away_team_id": team},
                 "resources": {}, "lineup_stages": {}}
        def side(t, ids, subs=()):
            people = lambda seq: [{"id": i, "name": "Archive player", "position": "M"} for i in seq]
            return {"team_id": t, "players": people(ids), "substitutes": people(subs)}
        body = {"event_id": event, "lineup_status": status,
                "lineups": {"home": side(10, [102]), "away": side(team, away_ids, bench)}}
        save_observation(self.store, state, "lineups", body, kickoff, "match", status)

    def read(self, name):
        return json.loads((self.root / "identity" / (name + ".json")).read_bytes())

    def build(self, day="2026-06-01", dry=False):
        return players.build(self.root, as_of=day, dry_run=dry)

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_native_ids_metadata_archive_only_bench_and_historical_spells(self):
        self.lineup(1, "2026-02-10", [101], bench=[900])
        self.lineup(2, "2026-02-11", [800], status="predicted")
        before = self.snapshot()
        result = self.build()
        self.assertEqual(result["new_players"], 3)
        people = self.read("players")
        self.assertEqual(list(people), ["IMP-000001", "IMP-000002", "IMP-000003"])
        first, second, bench = people.values()
        self.assertEqual([p["ids"]["feed"] for p in people.values()], [101, 102, 900])
        self.assertNotEqual(first["date_of_birth"], second["date_of_birth"])
        self.assertEqual((first["name"], first["position"], first["status"]), ("Alex Silva", "FW", "confirmed"))
        self.assertEqual(first["national_team"], "IMC-00003")
        self.assertEqual([(s["club"], s["from"], s["to"], s["how"]) for s in first["clubs"]],
                         [("IMC-00001", "2026-01-01", "2026-02-09", "squad list"),
                          ("IMC-00002", "2026-02-10", None, "line-up")])
        self.assertEqual(bench["clubs"][0]["club"], "IMC-00002")
        self.assertEqual({k: self.snapshot()[k] for k in before}, before)
        after = self.snapshot()
        self.assertEqual(self.build(day="2026-06-02")["new_players"], 0)
        self.assertEqual(self.snapshot(), after)

    def test_daily_registry_refresh_keeps_ids_and_old_spells_when_sources_disappear(self):
        self.build()
        self.put("registry/players.json", {"45": {"name": "New"}, "101": {"name": "Updated"}})
        self.squad(10, "2026-02-05", 45)
        self.squad(20, "2026-02-15", 101)
        self.build(day="2026-06-02")
        people = self.read("players")
        self.assertEqual(people["IMP-000003"]["ids"]["feed"], 45)
        self.assertEqual(people["IMP-000002"]["ids"]["feed"], 102)
        first = people["IMP-000001"]
        self.assertEqual(first["name"], "Updated")
        self.assertEqual(first["created"], "2026-06-01")
        self.assertEqual(first["updated"], "2026-06-02")
        self.assertEqual([s["club"] for s in first["clubs"]], ["IMC-00001", "IMC-00002"])

    def test_a_confirmed_lineup_beats_a_lagging_squad_and_14_day_boundary_goes_to_review(self):
        self.lineup(1, "2026-02-10", [101])
        self.squad(10, "2026-02-24", 101)
        self.put("identity/review.json", {"external": {"kind": "other"}})
        self.build()
        current = self.read("players")["IMP-000001"]["clubs"]
        self.assertEqual(current[-1]["club"], "IMC-00002")
        self.assertEqual(current[-1]["status"], "review")
        review = self.read("review")
        self.assertEqual(review["external"], {"kind": "other"})
        held = [r for r in review.values() if r.get("kind") == "club-conflict"]
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["player"], "IMP-000001")
        self.assertEqual(set(held[0]["clubs"]), {"IMC-00001", "IMC-00002"})
        self.build()
        self.assertEqual(review, self.read("review"))

    def test_same_day_equal_sources_are_held_and_national_duty_is_separate(self):
        self.squad(20, "2026-01-01", 101)
        self.lineup(1, "2026-02-01", [101], team=50)
        self.build()
        first = self.read("players")["IMP-000001"]
        self.assertEqual(first["clubs"], [])
        self.assertEqual(first["national_team"], "IMC-00003")
        self.assertTrue(any(r.get("player") == first["id"] for r in self.read("review").values()))

    def test_incomplete_native_ids_and_unknown_clubs_are_held_without_guessing(self):
        self.lineup(1, "2026-02-10", [None, 901], team=88)
        self.build()
        people = self.read("players")
        self.assertEqual(len(people), 3)
        self.assertEqual(people["IMP-000003"]["clubs"], [])
        self.assertEqual({r["kind"] for r in self.read("review").values()}, {"unknown-club", "missing-player-id"})

    def test_bad_sheet_is_quarantined_as_a_unit_with_safe_diagnostics_and_retried(self):
        self.lineup(346729, "2026-02-10", [801], bench=[802])
        self.lineup(346730, "2026-02-11", [805])
        current = self.root / "match-evidence-v1/fixtures/346729/current.json"
        pointer = json.loads(current.read_bytes())
        pointer["fixture"]["away_team_id"] = "sensitive-marker"
        current.write_text(json.dumps(pointer))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            report = self.build()
        self.assertEqual(report["confirmed_lineups"], 1)
        self.assertEqual(report["held_fixtures"], 1)
        self.assertEqual({r["ids"]["feed"] for r in self.read("players").values()}, {101, 102, 805})
        self.assertEqual(self.read("players")["IMP-000002"]["clubs"][0]["last_seen"], "2026-02-11")
        item = self.read("review")["bad-sheet/346729"]
        self.assertEqual(item["fixture"], 346729)
        self.assertIn(item["reference"], log.getvalue())
        self.assertIn("team mismatch", log.getvalue())
        self.assertNotIn("346729", log.getvalue())
        self.assertNotIn("sensitive-marker", log.getvalue())
        pointer["fixture"]["away_team_id"] = 20
        current.write_text(json.dumps(pointer))
        self.assertEqual(self.build()["review_items"], 0)
        self.assertEqual(self.read("review")["bad-sheet/346729"]["status"], "resolved")
        self.assertIn(801, {r["ids"]["feed"] for r in self.read("players").values()})

    def test_future_and_corrupt_sheet_keep_prior_verified_evidence(self):
        self.lineup(27, "2026-12-01", [900])
        self.assertEqual(self.build()["players"], 2)
        self.build(day="2027-01-01")
        before = self.read("players")
        path = next((self.root / "match-evidence-v1/bodies").glob("*/*.json"))
        obj = json.loads(path.read_bytes())
        obj["sha256"] = "0" * 64
        path.write_text(json.dumps(obj))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            report = self.build(day="2027-01-02")
        self.assertEqual(report["held_fixtures"], 1)
        self.assertEqual(report["confirmed_lineups"], 0)
        self.assertEqual(self.read("players"), before)
        self.assertIn("checksum mismatch", log.getvalue())
        self.assertEqual(report["review_items"], 1)

    def test_quarantine_never_logs_untrusted_private_review_text(self):
        self.lineup(91201, "2026-03-03", [901])
        self.put("match-evidence-v1/fixtures/91201/current.json", {})
        self.put("identity/review.json", {"bad-sheet/91201": {"kind": "bad-sheet", "fixture": 91201,
                                                            "reference": "private-marker"}})
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.build()["held_fixtures"], 1)
        self.assertNotIn("private-marker", log.getvalue())
        self.assertNotIn("91201", log.getvalue())
        self.assertRegex(self.read("review")["bad-sheet/91201"]["reference"], r"^FS-[a-f0-9]{16}$")

    def test_a_shared_registry_failure_is_still_fatal_and_publishes_nothing(self):
        self.build()
        self.put("registry/state.json", {})
        before = self.snapshot()
        with self.assertRaises(KeyError):
            self.build()
        self.assertEqual(self.snapshot(), before)

    def test_review_resolution_is_durable_idempotent_and_excludes_only_resolved_items(self):
        self.lineup(3, "2026-02-10", [None, 806], team=88)
        self.build()
        review = self.read("review")
        review["legacy"] = {"kind": "external"}
        self.put("identity/review.json", review)
        original = self.snapshot()
        key = "unknown-club/88"
        with patch.object(sys, "argv", ["map", "--archive", str(self.root), "--resolve-review", key]), contextlib.redirect_stdout(io.StringIO()):
            players.main()
            first = self.read("review")[key]
            players.main()
        self.assertEqual(first, self.read("review")[key])
        self.assertEqual(first["status"], "resolved")
        self.assertIn("resolved_at", first)
        self.assertEqual({p for p, b in self.snapshot().items() if original.get(p) != b}, {Path("identity/review.json")})
        self.assertEqual(self.build()["review_items"], 2)
        self.assertEqual(self.read("review")[key], first)

    def test_monthly_journal_migrates_old_files_and_bounds_each_group_to_observed_endpoints(self):
        folder = self.root / "identity/club-observations"
        folder.mkdir(parents=True)
        old = [["2026-01-" + f"{n:02d}", 101, "IMC-00001", "squad list"] for n in range(1, 31)]
        old += [["2026-01-15", 101, "IMC-00002", "squad list"]]
        jan = folder / "2026-01.json.gz"
        jan.write_bytes(gzip.compress(json.dumps(old).encode()))
        feb = {("2026-02-01", 101, "IMC-00001", "squad list"),
               ("2026-02-04", 101, "IMC-00001", "line-up")}
        sightings, updates = players.read_evidence(folder, feb)
        self.assertIn(jan, updates)
        self.assertEqual(sorted(sightings[101]), [
            ("2026-01-01", "IMC-00001", "squad list"), ("2026-01-15", "IMC-00002", "squad list"),
            ("2026-01-30", "IMC-00001", "squad list"), ("2026-02-01", "IMC-00001", "squad list"),
            ("2026-02-04", "IMC-00001", "line-up")])
        for path, data in updates.items():
            path.write_bytes(data)
        repeat, updates = players.read_evidence(folder, feb | {("2026-01-09", 101, "IMC-00001", "squad list")})
        self.assertEqual(sorted(sightings[101]), sorted(repeat[101]))
        self.assertEqual(updates, {})

    def test_malformed_pointer_preserves_cached_sheet_and_unverifiable_migration_publishes_nothing(self):
        self.lineup(5, "2026-03-03", [901])
        self.build()
        previous = self.read("players")
        self.put("match-evidence-v1/fixtures/5/current.json", {})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.build()["held_fixtures"], 1)
        self.assertEqual(previous, self.read("players"))
        (self.root / "identity/verified-lineups.json.gz").unlink()
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()) as log, self.assertRaises(ValueError):
            self.build()
        self.assertIn("malformed", log.getvalue())
        self.assertEqual(before, self.snapshot())

    def test_corrected_private_identifiers_close_only_their_open_review_items(self):
        self.lineup(11, "2026-02-10", [None, 901], team=88)
        self.assertEqual(self.build()["review_items"], 2)
        self.lineup(11, "2026-02-10", [902, 901], team=88)
        self.assertEqual(self.build()["review_items"], 1)
        clubs = self.read("clubs")
        clubs["IMC-00004"] = {"id": "IMC-00004", "ids": {"feed": 88}, "national": False}
        self.put("identity/clubs.json", clubs)
        self.assertEqual(self.build()["review_items"], 0)
        self.assertEqual({r["status"] for r in self.read("review").values()}, {"resolved"})

    def test_compaction_cannot_silently_confirm_a_midmonth_club_conflict(self):
        self.squad(10, "2026-01-01", 101)
        self.build()
        self.squad(10, "2026-01-15", 101)
        self.build()
        self.squad(10, "2026-01-31", 101)
        self.lineup(12, "2026-01-16", [101])
        self.build()
        self.assertTrue(any(r["kind"] == "club-conflict" for r in self.read("review").values()))
        self.assertTrue(all(spell["status"] == "review" for spell in self.read("players")["IMP-000001"]["clubs"]))

    def test_daily_refresh_skips_closed_months_and_backfill_rebuilds_the_same_history_as_a_cold_replay(self):
        self.squad(10, "2026-01-29", 101)
        self.build(day="2026-01-31")
        self.squad(20, "2026-02-05", 101)
        self.build(day="2026-02-06")
        self.squad(20, "2026-02-08", 101)
        with patch.object(evidence, "load_month", wraps=evidence.load_month) as reads:
            self.build(day="2026-02-09")
            self.assertNotIn("2026-01", [args.args[1] for args in reads.call_args_list])
        spells = self.read("players")["IMP-000001"]["clubs"]
        self.assertEqual(spells[0]["to"], "2026-02-04")
        self.assertEqual([row["status"] for row in spells], ["review", "review"])
        self.lineup(17, "2026-01-31", [101])
        with patch.object(evidence, "load_month", wraps=evidence.load_month) as reads:
            self.build(day="2026-02-09")
            self.assertIn("2026-01", [args.args[1] for args in reads.call_args_list])
        expected = self.snapshot()
        (self.root / "identity/club-replay.json.gz").unlink()
        self.build(day="2026-02-09")
        self.assertEqual(self.snapshot(), expected)

    def test_corrected_confirmed_sheet_keeps_the_native_id_and_closes_superseded_evidence_for_review(self):
        self.lineup(1, "2026-02-10", [700])
        self.build()
        self.lineup(1, "2026-02-10", [701])
        self.build(day="2026-06-02")
        original = self.read("players")["IMP-000003"]
        self.assertEqual(original["ids"]["feed"], 700)
        self.assertEqual([(s["to"], s["status"]) for s in original["clubs"]], [("2026-02-10", "review")])
        self.assertTrue(any(r.get("kind") == "superseded-spell" for r in self.read("review").values()))
        before = self.snapshot()
        self.build(day="2026-06-03")
        self.assertEqual(self.snapshot(), before)

    def test_separate_lineups_fifteen_days_apart_allow_a_transfer_without_a_conflict(self):
        self.lineup(1, "2026-01-16", [101])
        self.build()
        self.assertEqual(self.read("review"), {})
        spells = self.read("players")["IMP-000001"]["clubs"]
        self.assertEqual(spells[0]["to"], "2026-01-15")
        self.assertTrue(all(s["status"] == "confirmed" for s in spells))

    def test_current_registry_national_team_wins_over_historical_international_lineup(self):
        clubs = self.read("clubs")
        clubs["IMC-00004"] = {"id": "IMC-00004", "ids": {"feed": 51}, "national": True}
        self.put("identity/clubs.json", clubs)
        self.lineup(7, "2026-02-10", [101], team=51)
        self.build()
        self.assertEqual(self.read("players")["IMP-000001"]["national_team"], "IMC-00003")

    def test_dry_run_reports_only_totals_without_writes(self):
        before = self.snapshot()
        stream = io.StringIO()
        with patch.object(sys, "argv", ["map", "--archive", str(self.root), "--dry-run"]), contextlib.redirect_stdout(stream):
            players.main()
        self.assertTrue(all(type(value) is int for value in json.loads(stream.getvalue()).values()))
        self.assertEqual(self.snapshot(), before)


class Workflow(unittest.TestCase):
    def test_private_player_writes_have_their_own_opt_in_and_ci_runs_the_new_tests(self):
        flow = yaml.safe_load((ROOT / ".github/workflows/football-identity-map.yml").read_text())
        jobs = flow["jobs"]
        self.assertIn("test_football_player_map.py", str(jobs["test"]["steps"]))
        steps = jobs["map"]["steps"]
        player_steps = [s for s in steps if "replay_football_players.sh" in s.get("run", "")]
        replay = (ROOT/"scripts/replay_football_players.sh").read_text()
        self.assertIn("football_player_map.py", replay)
        self.assertIn("git add -- identity/players.json", replay)
        self.assertTrue(player_steps)
        for step in player_steps:
            self.assertIn("vars.FOOTBALL_IDENTITY_PLAYERS_ENABLED == 'true'", step["if"])
        all_runs = [s.get("run", "") for s in steps]
        self.assertLess(next(i for i, r in enumerate(all_runs) if "replay_football_players.sh" in r),
                        next(i for i, r in enumerate(all_runs) if "football_evidence_handoff.py publish" in r))
