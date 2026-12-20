"""Offline checks only. Never use real credentials or contact either service."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sharp_feed_health as health
import sharp_feed_gate as gate
from sharp_quotes_logger import BASE, stamp


class Admission(unittest.TestCase):
    now = stamp("2026-12-13T18:50:00Z")

    def decide(self, get, schedule="", attempt=1):
        return gate.admit("owner/repo", get, self.now, 42, schedule, attempt)

    def test_cron_and_completion_use_one_nine_minute_cooldown(self):
        for schedule in ("", "*/10 * * * *"):
            for clock, due in (("18:41:01", False), ("18:41:00", True), ("18:40:59", True)):
                with self.subTest(schedule=schedule, clock=clock):
                    marker = {"name": "sharp-feed-health-start", "expired": False,
                              "created_at": f"2026-12-13T{clock}Z",
                              "workflow_run": {"id": 12, "head_branch": "main",
                                               "repository_id": 1, "head_repository_id": 1}}
                    get = Mock(side_effect=[{"artifacts": [marker]},
                                            {"path": ".github/workflows/sharp-feed-health.yml"}])
                    self.assertEqual(self.decide(get, schedule), (due, due))
                    self.assertIn("name=sharp-feed-health-start&", get.call_args_list[0].args[0])

    def test_rollout_ignores_skips_and_summaries_but_counts_old_monitor(self):
        recent = {"id": 8, "run_started_at": "2026-12-13T18:49:00Z", "run_attempt": 1,
                  "status": "completed", "conclusion": "success"}
        for title, due in (("Sharp feed health / workflow_run", True),
                           ("Sharp feed health / schedule", True), ("Sharp feed health", False)):
            get = Mock(side_effect=[{"artifacts": []}, {"workflow_runs": [dict(recent, display_title=title)]}])
            self.assertEqual(self.decide(get), (due, due))
            self.assertIn("/workflows/sharp-feed-health.yml/runs?", get.call_args.args[0])

    def test_summary_and_delivery_reruns_never_reserve_a_probe(self):
        get = Mock()
        self.assertEqual(self.decide(get, health.SUMMARY_CRON), (True, False))
        self.assertEqual(self.decide(get, attempt=2), (True, False))
        get.assert_not_called()

    def test_backup_is_main_only_and_cooldown_precedes_credentials(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/sharp-feed-health.yml").read_text()
        trigger, jobs = workflow.split("\njobs:\n")
        self.assertIn("run-name: Sharp feed health / ", trigger)
        for item in ("workflow_run:", "types: [completed]", "branches: [main]", "Goalscorer Hot Live Poll",
                     "Prop price history", "Private tennis price moves", "Fair Odds Lab Pre-kickoff Line-ups",
                     "Football book prices", "Pinnacle Capture History", "Live data to golden"):
            self.assertIn(item, trigger)
        for guard in ("github.event.workflow_run.head_branch == 'main'",
                      "github.event.workflow_run.head_repository.full_name == github.repository"):
            self.assertIn(guard, jobs)
        self.assertIn("actions: read", workflow)
        self.assertIn("/scripts/ops_alert_gate.py", jobs)
        self.assertLess(jobs.index("python3 scripts/sharp_feed_gate.py"), jobs.index("actions/upload-artifact"))
        self.assertLess(jobs.index("name: sharp-feed-health-start"), jobs.index("MATCH_ARCHIVE_BACKUP_TOKEN"))
        self.assertIn("if: steps.admission.outputs.probe == 'true'", jobs)
        for step in jobs.split("\n      - "):
            if any(key in step for key in ("MATCH_ARCHIVE_BACKUP_TOKEN", "INFERSPORTS_API_KEY", "OPS_ALERT_TELEGRAM")):
                self.assertIn("steps.admission.outputs.proceed == 'true'", step)


class Probe(unittest.TestCase):
    @patch("sharp_feed_health.requests.get")
    def test_one_page_only_and_freshest_timestamp(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {
            "data": [{"as_of": "2026-12-12T15:59:00Z"},
                     {"odds": [{"as_of": "2026-12-12T16:59:55+01:00"}, {"as_of": "bad"}]}],
            "page": {"next_cursor": "unused"}}
        with patch.object(health, "utcnow", return_value=stamp("2026-12-12T16:00:00Z")), \
                patch.object(health.time, "monotonic", side_effect=[1, 1.125]):
            row = health.probe("dummy")
        get.assert_called_once_with(BASE + "/v1/events", headers={"Authorization": "Bearer dummy"},
                                    params={"sport": "football", "date": "2026-12-12", "limit": 100},
                                    timeout=20, allow_redirects=False)
        self.assertEqual(row["checked_at"], "2026-12-12T16:00:00Z")
        self.assertEqual((row["http_status"], row["response_ms"], row["event_count"]), (200, 125, 2))
        self.assertIsNone(row["error"])
        self.assertEqual(row["newest_as_of_age_s"], 5)

    @patch("sharp_feed_health.requests.get")
    def test_safe_single_attempt_errors(self, get):
        for exc, status, error in [(requests.ConnectTimeout("PRIVATE"), None, "timeout"),
                                   (requests.ConnectionError("PRIVATE"), None, "connect"),
                                   (None, 502, "5xx"), (None, 429, "4xx"), (None, 302, "3xx"),
                                   (None, 200, "invalid_response")]:
            with self.subTest(error=error):
                get.reset_mock()
                get.side_effect = exc
                get.return_value.status_code = status
                get.return_value.json.return_value = {"error": "PRIVATE"}
                row = health.probe("PRIVATE")
                get.assert_called_once()
                self.assertEqual((row["http_status"], row["error"]), (status, error))
                self.assertIsNone(row["event_count"])
                self.assertNotIn("PRIVATE", json.dumps(row))

    @patch("sharp_feed_health.requests.get")
    def test_no_as_of_is_unknown(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"data": []}
        row = health.probe("dummy")
        self.assertEqual(row["event_count"], 0)
        self.assertIsNone(row["error"])
        self.assertIsNone(row["newest_as_of_age_s"])


class PriceAge(unittest.TestCase):
    """The event list carries no price times, so each check also reads Pinnacle's prices for the next match."""
    now = "2026-12-12T16:00:00Z"

    def events(self, *starts):
        return {"data": [{"id": f"ev_{i}", "status": "scheduled", "scheduled_at": start} for i, start in enumerate(starts)]}

    def run_probe(self, events, odds=None, odds_status=200, odds_error=None):
        get, post = Mock(), Mock()
        get.return_value.status_code = 200
        get.return_value.json.return_value = events
        post.side_effect = odds_error
        post.return_value.status_code = odds_status
        post.return_value.json.return_value = odds
        with patch.object(health.requests, "get", get), patch.object(health.requests, "post", post), \
                patch.object(health, "utcnow", return_value=stamp(self.now)), \
                patch.object(health.time, "monotonic", side_effect=[1, 1.1]):
            return health.probe("dummy"), post

    def test_next_match_crown_sbo_price_age(self):
        odds = {"data": [{"event_id": "ev_1", "odds": [
            {"bookmaker": "crown", "as_of": "2026-12-12T15:58:30Z"},
            {"bookmaker": "sbobet", "as_of": "2026-12-12T15:59:20Z"}]}]}
        row, post = self.run_probe(self.events("2026-12-12T15:00:00Z", "2026-12-12T17:00:00Z",
                                               "2026-12-12T19:00:00Z"), odds)
        post.assert_called_once_with(BASE + "/v1/odds/batch", headers={"Authorization": "Bearer dummy"},
                                     json={"event_ids": ["ev_1", "ev_2"], "bookmakers": "crown,sbobet"},
                                     timeout=20, allow_redirects=False)
        self.assertEqual((row["price_age_s"], row["price_error"]), (40, None))
        self.assertEqual(row["response_ms"], 100)          # the event list only

    def test_reads_the_next_five_matches_and_uses_any_crown_or_sbo_price(self):
        starts = [f"2026-12-12T{h}:00:00Z" for h in (17, 18, 19, 20, 21, 22)]
        odds = {"data": [{"event_id": "ev_0", "odds": []},
                         {"event_id": "ev_3", "odds": [{"bookmaker": "crown", "as_of": "2026-12-12T15:59:00Z"}]}]}
        row, post = self.run_probe(self.events(*starts), odds)
        self.assertEqual(post.call_args.kwargs["json"]["event_ids"], ["ev_0", "ev_1", "ev_2", "ev_3", "ev_4"])
        self.assertEqual((row["price_age_s"], row["price_error"]), (60, None))

    def test_quotes_without_a_time_are_told_apart_from_no_quotes(self):
        odds = {"data": [{"event_id": "ev_0", "odds": [{"bookmaker": "sbobet", "prices": [1.9]}]}]}
        row, _ = self.run_probe(self.events("2026-12-12T17:00:00Z"), odds)
        self.assertEqual((row["price_age_s"], row["price_error"]), (None, "no_as_of"))

    def test_no_match_in_the_next_eight_hours_makes_no_price_call(self):
        row, post = self.run_probe(self.events("2026-12-13T02:00:00Z"))
        post.assert_not_called()
        self.assertEqual((row["price_age_s"], row["price_error"]), (None, "no_match"))

    def test_a_price_failure_is_recorded_but_is_not_an_outage(self):
        for status, exc, odds, error in [(503, None, {}, "5xx"), (200, requests.Timeout("PRIVATE"), None, "timeout"),
                                         (200, None, {"data": []}, "no_quotes")]:
            with self.subTest(error=error):
                row, _ = self.run_probe(self.events("2026-12-12T17:00:00Z"), odds, status, exc)
                self.assertEqual((row["error"], row["price_age_s"], row["price_error"]), (None, None, error))
                self.assertNotIn("PRIVATE", json.dumps(row))


class Monitor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.get = Mock()
        self.get.return_value.status_code = 200
        self.get.return_value.json.return_value = {"data": []}

    def sample(self, when, fail=False, summary=False):
        self.get.side_effect = requests.Timeout("PRIVATE") if fail else None
        with patch.object(health, "utcnow", return_value=stamp(when)), \
                patch.object(health.requests, "get", self.get):
            health.prepare(self.root, "dummy", when, summary)

    def messages(self):
        return json.loads((self.root / "state.json").read_text())["pending"]

    def test_midnight_streak_and_one_recovery(self):
        self.sample("2026-12-12T23:40:00Z", True)
        self.sample("2026-12-12T23:50:00Z", True)
        self.sample("2026-12-12T23:55:00Z", summary=True)
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(len(self.messages()), 1)
        self.sample("2026-12-13T00:00:00Z", True)
        self.sample("2026-12-13T00:00:00Z", True)
        self.sample("2026-12-13T00:10:00Z", True)
        self.sample("2026-12-13T00:20:00Z")
        self.sample("2026-12-13T00:30:00Z")
        self.assertEqual(self.get.call_count, 6)
        self.assertEqual(len(self.messages()), 3)
        self.assertIn("DOWN", self.messages()[1])
        self.assertIn("RECOVERED", self.messages()[2])
        self.assertIn("40m", self.messages()[2])
        self.assertEqual(len((self.root / "2026-12-13.jsonl").read_text().splitlines()), 4)

    def test_transient_failures_are_silent(self):
        for minute, fail in [(0, True), (10, True), (20, False), (30, True)]:
            self.sample(f"2026-12-12T19:{minute:02}:00Z", fail)
        self.assertEqual(self.messages(), [])

    def test_sunday_warning_delayed_and_coincident_with_third_failure(self):
        for minute in (10, 20, 33, 40):
            self.sample(f"2026-12-13T11:{minute}:00Z", True)
        self.assertEqual(len(self.messages()), 1)
        self.assertIn("Simone", self.messages()[0])
        self.assertIn("11:55", self.messages()[0])
        self.assertIn("DOWN", self.messages()[0])

    def test_existing_outage_gets_one_extra_sunday_warning(self):
        for minute in (0, 10, 20, 30, 40, 50):
            self.sample(f"2026-12-13T11:{minute:02}:00Z", True)
        self.assertEqual(len(self.messages()), 2)
        self.assertIn("Simone", self.messages()[1])

    def test_no_warning_after_test_or_when_healthy(self):
        self.sample("2026-12-13T11:30:00Z")
        self.sample("2026-12-13T11:56:00Z", True)
        self.assertEqual(self.messages(), [])

    @patch("sharp_feed_health.requests.post")
    def test_delayed_delivery_removes_expired_advice_only(self, post):
        for minute in (10, 20, 30):
            self.sample(f"2026-12-13T11:{minute}:00Z", True)
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"ok": True}
        with patch.object(health, "utcnow", return_value=stamp("2026-12-13T11:55:00Z")):
            self.assertTrue(health.notify(self.root, "dummy", "dummy"))
        message = post.call_args.kwargs["data"]["text"]
        self.assertNotIn("Skip", message)
        self.assertIn("DOWN", message)

    def test_summary_clips_ongoing_and_recovered_outages(self):
        self.sample("2026-12-12T23:30:00Z", True)
        self.sample("2026-12-12T23:55:00Z", summary=True)
        self.assertIn("longest 25m", self.messages()[0])
        self.sample("2026-12-13T00:04:00Z")
        self.sample("2026-12-13T23:55:00Z", summary=True)
        self.assertIn("longest 4m", self.messages()[1])

    def test_summary_uses_london_day_and_elapsed_time(self):
        self.sample("2026-06-01T22:50:00Z", True)
        self.sample("2026-06-01T23:00:00Z", True)
        self.sample("2026-06-01T23:10:00Z")
        self.sample("2026-06-02T22:50:00Z", True)
        self.sample("2026-06-02T22:55:00Z", summary=True)
        summary = self.messages()[-1]
        for part in ("2026-06-02", "33.3%", "2 outages", "longest 10m", "as_of age n/a"):
            self.assertIn(part, summary)

    def test_summary_catchup_once_and_medians(self):
        for minute, age in [(30, 2), (40, 6)]:
            self.get.return_value.json.return_value = {"data": [], "as_of": f"2026-12-12T23:{minute-1}:{60-age}Z"}
            with patch.object(health.time, "monotonic", side_effect=[0, age / 1000]):
                self.sample(f"2026-12-12T23:{minute}:00Z")
        self.sample("2026-12-13T00:02:00Z")
        self.sample("2026-12-13T00:03:00Z", summary=True)
        self.assertEqual(len(self.messages()), 1)
        for part in ("100.0%", "0 outages", "response 4 ms", "as_of age 4 s", "Crown/SBO price age n/a (0/2 checks)"):
            self.assertIn(part, self.messages()[0])

    def test_summary_reports_price_age_and_how_many_checks_had_one(self):
        rows = [dict(checked_at=f"2026-12-12T2{i}:00:00Z", error=None, response_ms=500, outage_since=None,
                     newest_as_of_age_s=None, price_age_s=age, price_error=None if age is not None else "no_match")
                for i, age in enumerate([10, 30, None])]
        (self.root / "2026-12-12.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.assertIn("Crown/SBO price age 20 s (2/3 checks)", health.summary(self.root, health.date(2026, 12, 12)))

    @patch("sharp_feed_health.requests.post")
    def test_delivery_failure_keeps_only_unsent_messages(self, post):
        for minute in (0, 10, 20):
            self.sample(f"2026-12-12T20:{minute:02}:00Z", True)
        self.sample("2026-12-12T20:30:00Z")
        success = Mock(status_code=200)
        success.json.return_value = {"ok": True}
        post.side_effect = [success, requests.Timeout("PRIVATE"), success]
        self.assertFalse(health.notify(self.root, "PRIVATE", "dummy"))
        self.assertEqual(len(self.messages()), 1)
        self.assertTrue(health.notify(self.root, "PRIVATE", "dummy"))
        self.assertTrue(health.notify(self.root, "PRIVATE", "dummy"))
        self.assertEqual(post.call_count, 3)
        self.assertEqual(self.messages(), [])

    def test_workflow(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/sharp-feed-health.yml"
        workflow = path.read_text()
        for part in ("*/10 * * * *", "55 23 * * *", "timezone: Europe/London",
                     "github.ref == 'refs/heads/main'", "cancel-in-progress: false",
                     "analysis/sharp-feed-health", "git pull --quiet --rebase && git push --quiet",
                     "for attempt in 1 2 3", "OPS_ALERT_TELEGRAM_BOT_TOKEN", "OPS_ALERT_TELEGRAM_CHAT_ID"):
            self.assertIn(part, workflow)
        self.assertNotIn("workflow_dispatch", workflow)
        self.assertLess(workflow.index("git push --quiet"), workflow.index("sharp_feed_health.py notify"))
