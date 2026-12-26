"""Offline only. Exercise both daily children with synthetic schedules and no network."""
import contextlib
import csv
import importlib.util
import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

S = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(S))
from tennis_refresh_freshness import sha


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), S / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


daily = load("run-daily-odds")
scraper = load("pinnacle-scrape-odds")
qual = load("supplement-masters-qualifying")


class SlateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.native = self.data / "oncourt"
        self.native.mkdir(parents=True)
        self.now = datetime.now(timezone.utc)
        self.date = self.now.date().isoformat()
        self.tomorrow = (self.now.date() + timedelta(days=1)).isoformat()
        self.far = (self.now.date() + timedelta(days=9)).isoformat()
        self.report = self.data / "backtest/masters-qualifying-coverage.json"
        self.old = self.data / f"pinnacle-odds-{self.date}.csv"
        self.old.write_text("previous good capture")
        self.ticket = self.root / "receipt.json"
        self.enterContext(patch.dict(os.environ, TENNIS_RUNTIME_RUN_ID="current",
                                     TENNIS_DAILY_RECEIPT=str(self.ticket)))
        self.enterContext(patch.object(qual, "ROOT", self.root))
        self.enterContext(patch.object(qual, "DEFAULT_REPORT", self.report))
        self.enterContext(patch("requests.sessions.Session.request", side_effect=AssertionError("network")))
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.write("tours", "id,name,date,rank,court_id", [
            (1, "ATP Beijing", self.date, 2, 1), (2, "Bali Challenger", self.date, 1, 1),
            (3, "M15 Bali", self.date, 0, 1), (4, "United Cup", "2040-01-01", 2, 1),
            (5, "United Cup - Australia", self.tomorrow, 2, 1), (6, "ATP Tokyo", self.far, 2, 1)])
        self.write("players", "id,name", [(1, "Alex One"), (2, "Max Two"), (3, "Team A/Team B"),
                                          (4, "Team C/Team D"), (5, "Tim Three")])
        self.schedule()
        self.price = dict(player1_name="Max Two", player2_name="Alex One", league="ATP",
                          league_name="ATP Beijing", odds1=2.2, odds2=1.7, pinnacle_margin=4.2,
                          match_date=self.tomorrow,
                          kickoff_iso=(self.now + timedelta(days=1)).isoformat())

    def write(self, name, header, rows):
        with (self.native / (name + "_atp.csv")).open("w", newline="") as f:
            out = csv.writer(f)
            out.writerow(header.split(","))
            out.writerows(rows)

    def schedule(self, *rows):
        self.write("today", "tour_id,date,player1_id,player2_id,round_id,complete,result,live", rows)
        self.extraction = self.native / "extraction-status.json"
        self.extraction.write_text(json.dumps(dict(
            state="VERIFIED", run_id="current", completed_at=self.now.isoformat(),
            exports={p.name: {"sha256": sha(p)} for p in self.native.glob("*.csv")})))

    def scrape(self, rows=(), error=None):
        with patch.object(scraper, "VERBOSE", False), patch.object(scraper, "DRY_RUN", False), \
             patch.object(scraper, "SUPABASE_URL", "offline"), patch.object(scraper, "SUPABASE_KEY", "offline"), \
             patch.object(scraper, "scrape_pinnacle", return_value=list(rows), side_effect=error), \
             patch.object(scraper, "append_forecast_price_history"), patch.object(scraper, "upsert_to_supabase"), \
             patch.object(scraper, "scrape_outrights", return_value=[]):
            try:
                scraper.main()
            except SystemExit as ex:
                return ex.code
        return 0

    def gate(self):
        with patch.object(sys, "argv", ["qual"]):
            return qual.main()

    def test_clean_empty_never_touches_even_recent_previous_csv(self):
        self.schedule((3,self.date,1,2,1,0,"",0), (2,self.date,3,4,4,0,"",0),
                      (1,self.date,1,2,4,1,"6-2 6-2",0), (2,self.date,1,2,4,0,"",1),
                      (4,"",1,2,8,0,"",0))
        self.assertEqual(self.scrape(), 0)
        self.assertEqual(self.gate(), 0)
        report = json.loads(self.report.read_text())
        self.assertEqual(report["status"], "verified_no_fixtures")
        self.assertEqual(report["run_id"], "current")
        self.assertIsNone(report["pinnacle_file"])
        self.assertEqual(self.old.read_text(), "previous good capture")

    def test_no_old_csv_is_needed(self):
        self.old.unlink()
        self.assertEqual(self.scrape(), 0)
        self.assertEqual(self.gate(), 0)
        self.assertFalse(self.old.exists())

    def test_empty_with_scheduled_singles_fails(self):
        self.assertEqual(self.scrape(), 0)
        for tour, day, rnd in [(1,self.date,1),(1,self.tomorrow,4),(2,self.date,3),(2,self.tomorrow,9)]:
            with self.subTest(tour=tour, day=day):
                self.schedule((tour,day,1,2,rnd,0,"",0))
                self.assertNotEqual(self.gate(), 0)
                self.assertEqual(json.loads(self.report.read_text())["status"], "missing_scheduled_prices")

    def test_feed_failure_cannot_create_empty_proof(self):
        self.assertNotEqual(self.scrape(error=scraper.PinnacleFetchError("HTTP 503")), 0)
        self.assertFalse(self.ticket.exists())
        self.assertNotEqual(self.gate(), 0)

    def test_mismatched_or_stale_receipt_fails(self):
        self.scrape()
        receipt = json.loads(self.ticket.read_text())
        for values in ({"run_id": "old"}, {"outcome": "failed"}, {"rows": 1},
                       {"checked_at": (self.now - timedelta(hours=3)).isoformat()}):
            self.ticket.write_text(json.dumps({**receipt, **values}))
            self.assertNotEqual(self.gate(), 0)

    def test_missing_changed_or_unverified_schedule_fails(self):
        self.scrape()
        for case in ("wrong_run", "changed", "missing", "bad_tour", "unknown_day"):
            self.schedule()
            if case == "wrong_run":
                self.extraction.write_text(self.extraction.read_text().replace("current", "previous"))
            elif case == "changed":
                (self.native / "today_atp.csv").write_text("bogus\n")
            elif case == "missing":
                (self.native / "today_atp.csv").unlink()
            else:
                self.schedule((99 if case == "bad_tour" else 1, self.date if case == "bad_tour" else "",
                               1,2,4,0,"",0))
            with self.subTest(case=case):
                self.assertNotEqual(self.gate(), 0)

    def test_changed_nonempty_snapshot_cannot_cover_scheduled_match(self):
        self.schedule((1,self.tomorrow,1,2,4,0,"",0))
        self.scrape([self.price])
        self.old.write_text(self.old.read_text().replace("2.2,", "2.5,"))
        self.assertNotEqual(self.gate(), 0)

    def test_only_prestart_two_sided_same_event_prices_cover_challenger(self):
        self.schedule((2,self.tomorrow,1,2,4,0,"",0))
        quote = dict(self.price, league="Challenger", league_name="ATP Challenger Bali - R1")
        self.scrape([quote])
        self.assertEqual(self.gate(), 0)
        for change in (dict(odds1="nan"), dict(odds2=""), dict(league_name="ATP Challenger Rome"),
                       dict(kickoff_iso=(self.now + timedelta(days=8)).isoformat()),
                       dict(league_name="ATP Challenger Bali - Qualifiers"),
                       dict(kickoff_iso=self.now.isoformat()), dict(player2_name="Tim Three")):
            with self.subTest(change=change):
                self.scrape([{**quote, **change}])
                self.assertEqual(self.gate(), 0)
                self.assertEqual(self.read()["singles_without_price"], 1)

    def test_scheduled_gap_fails_the_observed_coverage_step(self):
        self.schedule((2,self.tomorrow,1,2,4,0,"",0))
        self.exercise_daily("gap")

    def read(self):
        return json.loads(self.report.read_text())

    def test_a_normal_night_with_some_unpriced_matches_continues_and_names_them(self):
        # Pinnacle never has every match the night before: 18 of 18 replayed nights (20 Oct to 13 Dec) had gaps.
        self.schedule((1,self.tomorrow,1,2,4,0,"",0))
        self.assertEqual(self.scrape([self.price]), 0)
        self.assertEqual(self.gate(), 0)
        self.assertNotEqual(json.loads(self.report.read_text())["status"], "verified_no_fixtures")
        self.assertEqual(self.read()["singles_without_price"], 0)
        self.schedule((1,self.tomorrow,1,2,4,0,"",0),(2,self.date,2,5,4,0,"",0))
        self.assertEqual(self.gate(), 0)
        self.assertEqual(self.read()["missing_singles"], [[2, 4, 2, 5]])

    def test_an_unpriced_qualifying_match_does_not_stop_the_night(self):
        self.schedule((1,self.tomorrow,1,2,4,0,"",0),(1,self.date,2,5,1,0,"",0))
        self.scrape([self.price])
        self.assertEqual(self.gate(), 0)

    def test_a_draw_without_play_dates_or_with_open_places_continues_when_prices_exist(self):
        self.schedule((1,self.tomorrow,1,2,4,0,"",0),(1,"",2,5,4,0,"",0),(1,self.date,0,5,4,0,"",0),(1,self.date,3699,5,4,0,"",0))
        self.scrape([self.price])
        self.assertEqual(self.gate(), 0)
        self.assertEqual(self.read()["waiting_singles"], 3)

    def test_a_draw_without_play_dates_is_never_called_empty(self):
        self.schedule((1,"",1,2,4,0,"",0))
        self.scrape()
        self.assertNotEqual(self.gate(), 0)
        self.assertNotEqual(self.read()["status"], "verified_no_fixtures")

    def test_team_events_alone_are_nothing_to_price(self):
        self.schedule((5,self.tomorrow,1,2,8,0,"",0),(5,"",1,5,8,0,"",0))
        self.scrape([dict(self.price, league_name="United Cup Men Singles - Round Robin")])
        self.assertEqual(self.gate(), 0)
        self.assertEqual((self.read()["status"], self.read()["team_event_singles"]), ("team_events_only", 2))

    def test_any_other_open_match_keeps_pricing_on(self):
        for other in ((1,self.tomorrow,2,5,4,0,"",0),(1,"",2,5,4,0,"",0),(6,self.far,2,5,4,0,"",0),(2,self.date,2,5,4,0,"",1)):
            with self.subTest(other=other):
                self.schedule((5,self.tomorrow,1,2,8,0,"",0), other)
                self.scrape([self.price])
                self.assertEqual(self.gate(), 0)
                self.assertNotEqual(self.read()["status"], "team_events_only")

    def test_team_events_alone_end_the_run_cleanly_before_pricing(self):
        self.schedule((5,self.tomorrow,1,2,8,0,"",0))
        self.exercise_daily("team")

    def test_failed_scraper_stops_the_orchestrator(self):
        self.exercise_daily("failure")

    def test_empty_skips_pricing_but_runs_the_observed_coverage_step(self):
        self.exercise_daily("empty")

    def test_nonempty_keeps_fair_odds_synchronization(self):
        self.exercise_daily("priced")

    def test_freshness_reads_a_team_event_night_as_current(self):
        import tennis_input_freshness as freshness
        item = next(i for i in freshness.INPUTS if i.id == "pinnacle_daily")
        for status, found in (("team_events_only", "CURRENT"), ("missing_scheduled_prices", None)):
            self.report.parent.mkdir(parents=True, exist_ok=True)
            self.report.write_text(json.dumps(dict(status=status, scheduled_singles=0, generated_at=self.now.isoformat())))
            result = freshness.empty_slate(self.root, item, self.now)
            self.assertEqual(result and result["state"], found)

    def exercise_daily(self, case):
        calls = []
        def observed(cmd, env, **kw):
            name = Path(cmd[1]).name
            calls.append(name)
            with patch.dict(os.environ, env):
                if name == "pinnacle-scrape-odds.py":
                    code = 1 if case == "failure" else self.scrape([self.price] if case in ("priced", "team") else [])
                elif name == "supplement-masters-qualifying.py":
                    code = self.gate()
                else:
                    code = 0
            return subprocess.CompletedProcess(cmd, code)
        del os.environ["TENNIS_DAILY_RECEIPT"]
        with patch.object(daily, "ROOT", self.root), patch.object(daily, "observed_run", side_effect=observed), \
             patch.object(sys, "argv", ["daily", "--skip-strict-report"]), contextlib.redirect_stdout(io.StringIO()) as log:
            if case in ("failure", "gap"):
                with self.assertRaises(SystemExit) as ex:
                    daily.main()
                self.assertNotEqual(ex.exception.code, 0)
                self.assertEqual("supplement-masters-qualifying.py" in calls, case == "gap")
            else:
                self.assertEqual(daily.main(), 0)
                self.assertIn("supplement-masters-qualifying.py", calls)
        self.assertEqual("run-fair-odds-refresh.py" in calls, case == "priced")
        self.assertEqual("TENNIS_DAILY verified_no_fixtures current" in log.getvalue(), case in ("empty", "team"))
        self.assertNotIn("Synced daily_fair_odds:", log.getvalue())


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell")
class WrapperTests(unittest.TestCase):
    def test_only_same_run_verified_empty_bypasses_sync_and_picks(self):
        # Execute only the branch between the odds process and the independent
        # post-steps. Trap any entry into the normal pricing path before it runs.
        for script, step in [("oncourt-am-refresh.ps1", 3), ("oncourt-daily.ps1", 6)]:
            source = (S / script).read_text(encoding="utf-8-sig")
            start = source.index(f"if ($step{step}Exit -ne 0)")
            stop = source.index("Exit-TaskLock $lockHandle" if step == 3 else "# Step 9:", start)
            block = source[start:stop]
            boundary = "# Generate every ML" if step == 3 else "$propsDate ="
            block = block.replace(boundary, "exit 42\n" + boundary, 1)
            self.assertIn("exit 42", block)
            for code, line, expected in [(0, "TENNIS_DAILY verified_no_fixtures current", 0),
                                         (1, "TENNIS_DAILY verified_no_fixtures current", 1),
                                         (0, "TENNIS_DAILY verified_no_fixtures old", 1),
                                         (0, "", 1), (0, "Synced daily_fair_odds: 2 current", 42)]:
                prefix = ("$ErrorActionPreference='Stop'\nfunction Log($msg) {Write-Host $msg}\n"
                          "function Set-RunStatusFailure($a,$b) {Write-Host $a}\n"
                          "$env:TENNIS_RUNTIME_RUN_ID='current'\n"
                          f"$step{step}Exit={code}\n$step{step}Lines=@('{line}')\n")
                with self.subTest(script=script, line=line, code=code), tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "branch.ps1"
                    path.write_text(prefix + block + "\nexit 0\n", encoding="utf-8-sig")
                    proc = subprocess.run(["powershell.exe", "-NonInteractive", "-NoProfile",
                                           "-ExecutionPolicy", "Bypass", "-File", str(path)],
                                          cwd=tmp, capture_output=True, timeout=15)
                    self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
                    if code:
                        self.assertIn(b"DailyOddsFailed", proc.stdout)


if __name__ == "__main__":
    unittest.main()
