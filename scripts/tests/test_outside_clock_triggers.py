"""GitHub's own timer barely fires on this repo (6 scheduled runs on 10 Dec across every workflow), so the repo's jobs
hang off the outside clock: 'Private tennis price moves', dispatched every 15 minutes with the tick in its title.
The golden sync and the ops alerts must run from that clock too, on their own ticks only."""
import unittest
from pathlib import Path

import yaml

FLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CLOCK = "Private tennis price moves"
NEW = ".github/workflows/tennis-sharp-feed.yml"
PROVIDER = "pinn" + "radar"  # split so the provider is not named in the repo
OLD = f".github/workflows/{PROVIDER}-tennis.yml"


def load(name):
    flow = yaml.safe_load((FLOWS / name).read_text(encoding="utf-8"))
    return flow.get("on", flow.get(True)), flow["jobs"]


def ticks(condition, minute, every):
    return [f"T{h:02d}:{minute}:00Z" for h in range(0, 24, every) if f"'T{h:02d}:{minute}:00Z'" in condition]


class OutsideClock(unittest.TestCase):
    def test_golden_sync_runs_every_three_hours_from_the_clock_and_after_atlas_runs(self):
        on, jobs = load("live-data-to-golden.yml")
        self.assertIn(CLOCK, on["workflow_run"]["workflows"])
        self.assertIn("Football Atlas Weekly Pinnacle", on["workflow_run"]["workflows"])
        condition = jobs["sync"]["if"]
        self.assertEqual(ticks(condition, "15", 3), [f"T{h:02d}:15:00Z" for h in range(0, 24, 3)])
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", condition)
        self.assertIn("github.event.workflow_run.conclusion != 'cancelled'", condition)
        self.assertNotIn("'T01:15:00Z'", condition)

    def test_ops_alerts_run_every_two_hours_from_the_clock_and_after_watched_jobs(self):
        on, jobs = load("ops-run-alerts.yml")
        self.assertIn(CLOCK, on["workflow_run"]["workflows"])
        for watched in ("Goalscorer Hot Live Poll", "Prop price history"):
            self.assertIn(watched, on["workflow_run"]["workflows"])
        condition = jobs["alerts"]["if"]
        self.assertEqual(ticks(condition, "45", 2), [f"T{h:02d}:45:00Z" for h in range(0, 24, 2)])
        self.assertIn("github.event.workflow_run.conclusion != 'skipped'", condition)
        self.assertNotIn("'T01:45:00Z'", condition)

    def test_clock_is_identified_by_file_path_not_run_name(self):
        """workflow_run.name is the run name ('Drop Shot Desk clock <tick>'), so names cannot identify the clock."""
        for name, job in (("live-data-to-golden.yml", "sync"), ("ops-run-alerts.yml", "alerts")):
            _, jobs = load(name)
            condition = jobs[job]["if"]
            self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
            self.assertNotIn(OLD, condition)
            self.assertNotIn("workflow_run.name", condition)

    def test_scanner_runs_from_one_file_that_does_not_name_the_provider(self):
        self.assertFalse((FLOWS.parent.parent / OLD).exists())
        flow = yaml.safe_load((FLOWS.parent.parent / NEW).read_text(encoding="utf-8"))
        on = flow.get("on", flow.get(True))
        self.assertEqual(flow["name"], CLOCK)
        self.assertTrue(on.get("schedule"))
        self.assertIn("scheduled_slot_utc", on["workflow_dispatch"]["inputs"])
        self.assertNotIn(PROVIDER, (FLOWS.parent.parent / NEW).read_text(encoding="utf-8").lower())


    def test_match_history_backfill_runs_once_a_night_from_the_clock_and_always_saves(self):
        on, jobs = load("match-history-backfill.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        self.assertNotIn("schedule", on)
        job = jobs["backfill"]
        self.assertIn("github.ref == 'refs/heads/main'", job["if"])
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", job["if"])
        self.assertIn("endsWith(github.event.workflow_run.display_title, 'T22:45:00Z')", job["if"])
        self.assertEqual(job["if"].count(":00Z'"), 1)
        self.assertEqual(job["steps"][-1]["if"], "always()")

    def test_odds_drop_lab_runs_once_a_day_from_the_clock(self):
        """GitHub's timer started the 07:38 UK lab at about 15:00 UK on 24 and 25 Dec. The clock starts it now. The
        timer stays as a backup (its budget entry is unchanged) and stands down when the clock's run already worked."""
        on, jobs = load("odds-drop-lab.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        self.assertEqual([item["cron"] for item in on["schedule"]], ["38 7 * * *"])
        due = jobs["due"]
        self.assertIn("github.repository == 'simonreds76-gif/il-margine'", due["if"])
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", due["if"])
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", due["if"])
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", due["if"])
        self.assertIn("endsWith(github.event.workflow_run.display_title, 'T07:45:00Z')", due["if"])
        self.assertEqual(due["if"].count(":00Z'"), 1)  # one tick, so one run a day
        self.assertNotIn("workflow_run.name", due["if"])
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", due["if"])
        self.assertEqual(due["permissions"], {"actions": "read"})
        self.assertNotIn("secrets.", str(due))
        self.assertEqual([step.get("id") for step in due["steps"]], [None, "check"])  # the host block comes first
        check = due["steps"][1]["run"]
        self.assertIn('[ "$EVENT" = "schedule" ]', check)
        self.assertIn("event=workflow_run", check)
        self.assertIn("status=success", check)
        self.assertEqual(due["outputs"], {"go": "${{ steps.check.outputs.go }}"})
        lab = jobs["lab"]
        self.assertEqual((lab["needs"], lab["if"]), ("due", "needs.due.outputs.go == 'true'"))
        # The queue is on the job, so the 95 ticks a day that start nothing can never push a real run out of it.
        self.assertEqual(lab["concurrency"], {"group": "private-odds-drop-lab", "cancel-in-progress": False})
        flow = yaml.safe_load((FLOWS / "odds-drop-lab.yml").read_text(encoding="utf-8"))
        self.assertNotIn("concurrency", flow)

    def test_pinnacle_history_runs_twice_an_hour_from_the_clock(self):
        """22 Dec: the */30 timer started about 5 runs a day, and the PC that also captures is off overnight UK,
        when Australian and Asian events are played."""
        on, jobs = load("pinnacle-capture-history.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        condition = jobs["capture"]["if"]
        self.assertIn("github.ref == 'refs/heads/main'", condition)
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", condition)
        for minute, runs in (("00", False), ("15", True), ("30", False), ("45", True)):
            self.assertEqual(f"':{minute}:00Z'" in condition, runs)

    def test_pinnacle_history_shares_a_tick_with_every_soft_book_slot(self):
        """Soft-book captures at 08:15, 14:15 and 20:15 UK and Pinnacle must be close in time to be compared.
        The UK is a whole hour from UTC all year, so the :15 tick matches both."""
        on, jobs = load("tennis-softbook-capture.yml")
        self.assertEqual(on["schedule"][0]["cron"].split()[0], "15")
        self.assertIn("':15:00Z'", load("pinnacle-capture-history.yml")[1]["capture"]["if"])

    def test_soft_book_read_starts_when_the_pinnacle_capture_has_finished(self):
        """1 Jan: both started in the same minute, so the newest Pinnacle price saved before a Bet365 read was 29 to 30 minutes old (72 hourly
        ticks, median 29). After the capture it is a minute or two old. Every clock tick starts a Pinnacle run, so every tick still comes here."""
        on, jobs = load("tennis-softbook-capture.yml")
        self.assertEqual(on["workflow_run"], {"workflows": ["Pinnacle Capture History"], "types": ["completed"]})
        self.assertEqual(load("pinnacle-capture-history.yml")[0]["workflow_run"]["workflows"], [CLOCK])
        self.assertEqual(jobs["capture"]["if"], "github.ref == 'refs/heads/main'")      # a failed Pinnacle capture never stops the Bet365 read

    def test_github_timers_stay_as_a_backup(self):
        for name in ("live-data-to-golden.yml", "ops-run-alerts.yml", "pinnacle-capture-history.yml"):
            on, _ = load(name)
            self.assertTrue(on.get("schedule"))

    def test_matchday_refresh_runs_after_every_round_from_the_clock(self):
        """22 Dec: one GitHub timer a week, up to 19 hours late, left Matchday eight days behind. The clock starts it on
        Monday (weekend), Tuesday (Monday night) and Friday (midweek). It must start the job, not hang the job off the
        clock: a skipped Atlas run every 15 minutes would copy live data to golden each time."""
        on, jobs = load("football-atlas-clock.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        condition = jobs["start"]["if"]
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", condition)
        self.assertEqual([f"T{h:02d}:{m}:00Z" for h in range(24) for m in ("00", "15", "30", "45")
                          if f"'T{h:02d}:{m}:00Z'" in condition], ["T08:30:00Z"])
        run = jobs["start"]["steps"][-1]["run"]
        self.assertIn("gh workflow run football-atlas-weekly.yml --ref main", run)
        self.assertIn("-f dry_run=false", run)
        atlas, _ = load("football-atlas-weekly.yml")
        self.assertNotIn("workflow_run", atlas)
        import os, subprocess, tempfile
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "gh"
            fake.write_text('#!/bin/sh\necho "$@" >> "$0.log"\n')
            fake.chmod(0o755)
            started, second = [], []
            for day in range(21, 28):  # Monday 21 to Sunday 27 December 2026
                log = Path(folder) / "gh.log"
                log.unlink(missing_ok=True)
                env = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "a/b",
                       "TICK": f"Drop Shot Desk clock 2026-12-{day}T08:30:00Z"}
                subprocess.run(["bash", "-e", "-c", run], env=env, check=True, capture_output=True)
                if log.exists():
                    (started if "football-atlas-weekly.yml" in log.read_text() else second).append(day)
            self.assertEqual(started, [21, 22, 25])
            self.assertEqual(second, [23, 26])  # second divisions on the days the Atlas job is not writing
            bad = subprocess.run(["bash", "-e", "-c", run], env={**env, "TICK": "no date"}, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)

    def test_second_divisions_job_is_started_by_the_clock_and_writes_only_its_own_files(self):
        on, jobs = load("second-divisions.yml")
        self.assertEqual(list(on), ["workflow_dispatch"])
        text = (FLOWS / "second-divisions.yml").read_text(encoding="utf-8")
        self.assertIn("ci-safe-push.sh golden-with-speed-insights", text)
        self.assertIn("git add src/data/second-divisions.json public/football-atlas/leagues", text)
        self.assertNotIn("secrets.", text)

    def test_props_paper_record_saves_forecasts_first_once_a_day(self):
        on, jobs = load("props-paper-record.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        condition = jobs["record"]["if"]
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
        self.assertEqual([f"T{h:02d}:{m}:00Z" for h in range(24) for m in ("00", "15", "30", "45")
                          if f"'T{h:02d}:{m}:00Z'" in condition], ["T06:30:00Z"])
        first, second, monthly = [step["run"] for step in jobs["record"]["steps"][-3:]]
        order = [first.index(x) for x in ("run.py forecast", "save forecasts", "run.py settle", "save results")]
        self.assertEqual(order, sorted(order))
        # The second book comes after the first is saved, and saves its own results before the weekly summary.
        order = [second.index(x) for x in ("run.py second", "git -C archive-copy push", "run.py weekly")]
        self.assertEqual(order, sorted(order))
        # The monthly test comes last, cannot fail the job and cannot hold it for long.
        last = jobs["record"]["steps"][-1]
        self.assertTrue(last["continue-on-error"] and last["timeout-minutes"] < jobs["record"]["timeout-minutes"])
        self.assertLess(monthly.index("takers.py"), monthly.index("push --quiet"))

    def test_props_paper_reads_follow_every_tick_and_save_to_the_archive_only(self):
        on, jobs = load("props-paper-reads.yml")
        self.assertEqual(on["workflow_run"], {"workflows": [CLOCK], "types": ["completed"], "branches": ["main"]})
        self.assertNotIn("schedule", on)
        condition = jobs["read"]["if"]
        self.assertIn(f"github.event.workflow_run.path == '{NEW}'", condition)
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", condition)
        self.assertNotIn("display_title", condition)
        steps = jobs["read"]["steps"]
        run = next(step["run"] for step in steps if step.get("id") == "odds")
        order = [run.index(x) for x in ("feed.py", "commit --quiet", "push --quiet")]
        self.assertEqual(order, sorted(order))
        # The odds are saved before the teams are asked for, and the picks panel comes last: it can never cost an odds read.
        names = [step.get("id") or step["name"] for step in steps if step.get("id") or "panel" in step.get("name", "")]
        self.assertEqual(names, ["odds", "teams", "Refresh the private picks panel"])
        # Only the hourly read or new official teams install anything.
        panel = steps[-1]
        self.assertIn("steps.odds.outputs.full == 'yes'", panel["if"])
        self.assertIn("steps.teams.outputs.teams != ''", panel["if"])
        # The signals are told later than the teams, with odds read after them.
        self.assertIn("steps.teams.outputs.tell != ''", panel["if"])
        self.assertEqual(panel["env"]["TELL"], "${{ steps.teams.outputs.tell }}")
        self.assertIn('panel.py "$TEAMS" "$TELL"', panel["run"])
        self.assertNotIn("${{", panel["run"])
        self.assertIn("FOOTBALL_CONTEXT_KEY", panel["env"])
        self.assertEqual([step["name"] for step in steps if "OPS_ALERT_TELEGRAM_BOT_TOKEN" in step.get("env", {})], [panel["name"]])


class TennisMatchPropReads(unittest.TestCase):
    """Bet365 double faults come one match at a time, from the board the hourly tennis read has just saved."""

    def setUp(self):
        _, jobs = load("tennis-softbook-capture.yml")
        self.job = jobs["capture"]
        self.steps = {step.get("name"): step for step in self.job["steps"]}
        self.names = [step.get("name") for step in self.job["steps"]]

    def test_matches_are_read_after_the_board_is_saved_and_through_the_meter(self):
        read = self.steps["Read Bet365 double faults match by match"]
        self.assertGreater(self.names.index("Read Bet365 double faults match by match"), self.names.index("Save soft-book prices privately"))
        self.assertIn("steps.capture.outputs.files != '0'", read["if"])
        self.assertIn('"$PROVIDER_ALLOWANCE_RUN" scripts/tennis_match_props_reads.py', read["run"])
        self.assertNotIn("ODDS_API_KEY", read["env"])

    def test_only_the_new_history_file_is_saved_to_the_site_branch(self):
        save = self.steps["Save double faults prices"]
        self.assertIn("git add -f data/tennis-props/inbox/bet365-lines-history-*-matches.csv", save["run"])
        self.assertEqual(save["run"].count("git add"), 1)
        self.assertEqual(self.job["permissions"], {"contents": "write"})
        checkout = next(step for step in self.job["steps"] if (step.get("with") or {}).get("ref") == "golden-with-speed-insights")
        self.assertIn("/data/tennis-props/inbox/bet365-lines-history-*.csv", checkout["with"]["sparse-checkout"])

    def test_a_props_failure_is_surfaced_last(self):
        self.assertEqual(self.names[-1], "Surface a source failure after saving what worked")
        self.assertIn("steps.props.outputs.status", self.job["steps"][-1]["if"])

if __name__ == "__main__":
    unittest.main()
