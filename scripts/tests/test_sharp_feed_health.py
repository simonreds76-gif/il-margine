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
from sharp_quotes_logger import BASE, stamp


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
        for part in ("100.0%", "0 outages", "response 4 ms", "as_of age 4 s"):
            self.assertIn(part, self.messages()[0])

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
