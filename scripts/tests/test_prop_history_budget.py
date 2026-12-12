import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prop_price_history as history
import prop_history_budget as budget

NOW = datetime(2026, 12, 13, 0, 8, tzinfo=timezone.utc)


class Feed:
    def __init__(self, left=95):
        self.calls = 0
        self.left = left

    def __call__(self, path, **params):
        self.calls += 1
        data = [{"id": i, "date": "2026-12-01T10:00:00Z"} for i in range(1, 200)] if path.endswith("events") else {}
        return 200, data, {"x-ratelimit-limit": "100", "x-ratelimit-remaining": str(self.left - self.calls),
                           "x-ratelimit-reset": "2026-12-13T01:00:00Z", "other": "sensitive"}


class Budget(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "_usage.json"

    def read(self, feed, at=NOW, **kw):
        return history.download(feed, self.root, ["epl"], "Test", "2026-12", at, **kw)

    def test_order_and_utc_hour_shares(self):
        self.assertEqual(list(budget.reservations(NOW).items()), [
            ("gk_saves", 40), ("goalscorer_hot", 195), ("tennis_props", 0), ("other_scheduled", 130)])
        shares = [budget.hour_share(NOW, h) for h in range(24)]
        self.assertEqual(sum(shares), 135)
        self.assertEqual(set(shares), {5, 6})
        self.assertEqual(budget.hour_floor(NOW), 45)
        midnight = datetime(2027, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(budget.history_limit(midnight.replace(year=2026, month=12, day=31, hour=23)), 135)
        self.assertEqual(list(budget.reservations(midnight).items()), [
            ("gk_saves", 40), ("goalscorer_hot", 195), ("tennis_props", 81), ("other_scheduled", 130)])
        shares = [budget.hour_share(midnight, h) for h in range(24)]
        self.assertEqual(sum(shares), 54)
        self.assertEqual(set(shares), {2, 3})
        self.assertEqual(budget.DAILY_STOP, 400)
        self.assertEqual(budget.hour_floor(midnight), 47)

    def test_repeat_manual_and_scheduled_calls_cannot_borrow_unused_hours(self):
        feed = Feed()
        for h in (0, 1, 3, 11):
            at = NOW.replace(hour=h)
            first = self.read(feed, at, daily_budget=5000, reserve=0, max_requests=5000)
            self.assertEqual(first["requests"], budget.hour_share(NOW, h))
            self.assertEqual(self.read(feed, at)["requests"], 0)
        self.assertEqual(feed.calls, 23)
        self.assertEqual(json.loads(self.path.read_text())["days"]["2026-12-13"], 23)
        self.assertEqual(self.read(feed, NOW.replace(day=14))["requests"], 5)

    def test_first_legacy_day_already_spent_and_tighter_user_budget(self):
        self.path.write_text(json.dumps({"days": {"2026-12-13": 250}, "runs": []}))
        feed = Feed()
        self.assertEqual(self.read(feed, daily_budget=5000)["requests"], 0)
        self.assertEqual(feed.calls, 0)
        self.assertEqual(self.read(feed, NOW.replace(day=14), daily_budget=1)["requests"], 1)

    def test_balance_logged_no_extra_read_redacted_and_reserve_persists(self):
        feed = Feed(left=46)
        report = self.read(feed, reserve=1)
        self.assertEqual((feed.calls, report["requests"], report["allowance_left"]), (1, 1, 45))
        self.assertEqual(report["hourly_limit"], 100)
        self.assertEqual(report["reset_at"], "2026-12-13T01:00:00Z")
        self.assertNotIn("sensitive", self.path.read_text()+json.dumps(report))
        self.assertEqual(self.read(feed)["requests"], 0)
        self.assertEqual(feed.calls, 1)
        self.assertEqual(self.read(Feed(), NOW.replace(hour=1))["requests"], 6)

    def test_cutoff_includes_other_consumers_and_stops_at_exactly_400(self):
        # Model scheduled work plus higher non-history usage observed in an early hour.
        ledger = {"days": {"2026-12-13": 100}, "runs": [
            {"at": "2026-12-13T00:08:00Z", "requests": 5, "hourly_limit": 100,
             "allowance_left": 95 - (299 - budget.scheduled_through(NOW.replace(hour=18)))}]}
        self.path.write_text(json.dumps(ledger))
        feed = Feed(left=100)
        result = self.read(feed, NOW.replace(hour=18))
        self.assertEqual(result["requests"], 1)
        self.assertEqual(result["shared_used_estimate"], 400)
        self.assertEqual(result["stopped"], "daily cutoff")
        self.assertEqual(self.read(feed, NOW.replace(hour=19))["requests"], 0)
        self.assertEqual(feed.calls, 1)

    def test_pacing_cannot_starve_later_leagues_on_open_month_lists(self):
        def empty(path, **params):
            return 200, [], {"x-ratelimit-limit": "100", "x-ratelimit-remaining": "96"}
        leagues = list(history.LEAGUES)
        for h in range(4):
            at = datetime(2027, 1, 3, h, tzinfo=timezone.utc)
            history.download(empty, self.root, leagues, "Test", "2027-01", at)
        self.assertEqual(len(list(self.root.glob("*/2027-01.json.gz"))), len(leagues))

    def test_missing_headers_timeout_and_rate_refusal_count_attempts(self):
        def timeout(*args, **kw):
            raise history.requests.Timeout("sensitive")
        for i, get in enumerate([lambda *a, **kw: (200, [], {}), timeout, lambda *a, **kw: (429, {}, {})]):
            at = NOW.replace(day=14+i)
            result = self.read(get, at)
            self.assertEqual(result["requests"], 1)
            self.assertEqual(self.read(Feed(), at)["requests"], 0)
            self.assertNotIn("sensitive", self.path.read_text())
        self.assertEqual(self.read(Feed(), at.replace(hour=7))["requests"], 0)

    def test_provider_has_one_get_and_no_redirect_or_extra_probe(self):
        with patch("prop_price_history.requests.get") as call:
            call.return_value.status_code = 200
            call.return_value.json.return_value = []
            call.return_value.headers = {"X-RateLimit-Limit": "100", "X-RateLimit-Remaining": "78",
                                         "X-RateLimit-Reset": "2026-12-13T01:00:00Z", "secret": "sensitive"}
            result = self.read(history.provider("sensitive", pause=lambda _: None))
        self.assertEqual(call.call_count, 1)
        self.assertFalse(call.call_args.kwargs["allow_redirects"])
        self.assertEqual(result["allowance_left"], 78)
        self.assertNotIn("sensitive", json.dumps(result))

    def test_workflow_defaults_are_bounded(self):
        flow = (Path(__file__).resolve().parents[2]/".github/workflows/prop-price-history.yml").read_text()
        for setting, value in (("max_requests", 6), ("daily_budget", 135), ("reserve", 45)):
            self.assertIn(f"inputs.{setting} || '{value}'", flow)
        self.assertNotIn("inputs.daily_budget || '250'", flow)

    def test_full_days_stop_before_a_late_live_window_and_do_not_restart(self):
        for day, expected in [(NOW, 106), (datetime(2027, 1, 3, tzinfo=timezone.utc), 42)]:
            with self.subTest(day=day):
                reports = []
                for hour in range(24):
                    reports.append(self.read(Feed(left=100), day.replace(hour=hour)))
                self.assertEqual(sum(r["requests"] for r in reports), expected)
                self.assertTrue(all(r["shared_used_estimate"] <= 400 for r in reports if r["requests"]))
                self.assertTrue(all(r["stopped"] == "daily cutoff" for r in reports[19:]))
                self.assertEqual(reports[-1]["spent_today"], expected)

    def test_repeated_headers_in_one_hour_do_not_double_count_other_spending(self):
        feed = Feed(left=80)
        self.read(feed, max_requests=2)
        report = self.read(feed)
        self.assertEqual((report["observed_other"], report["shared_used_estimate"]), (20, 25))
        self.assertEqual(report["requests"], 3)

    def test_header_hold_survives_the_hour_boundary_until_reset(self):
        def low(*args, **kw):
            status, data, headers = Feed(left=45)(*args, **kw)
            headers["x-ratelimit-reset"] = "2026-12-13T01:05:00Z"
            return status, data, headers
        self.read(low)
        feed = Feed()
        self.assertEqual(self.read(feed, NOW.replace(minute=55))["requests"], 0)
        self.assertEqual(self.read(feed, NOW.replace(hour=1, minute=0))["requests"], 0)
        self.assertEqual(self.read(feed, NOW.replace(hour=1, minute=5))["requests"], 6)

    def test_history_yields_if_a_run_crosses_into_another_utc_hour(self):
        feed = Feed()
        with patch("prop_price_history.time.monotonic", side_effect=[100, 100, 111]):
            result = self.read(feed, NOW.replace(minute=59, second=50))
        self.assertEqual((result["requests"], result["stopped"]), (1, "hour changed"))

    def test_no_untrusted_header_values_in_balance(self):
        fields = budget.balance({"X-RateLimit-Reset": "secret", "X-RateLimit-Limit": "private",
                                 "X-RateLimit-Remaining": "private", "authorization": "private"})
        self.assertEqual(fields, {"hourly_limit": None, "allowance_left": None, "reset_at": None})
