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
from test_provider_allowance import InMemory
from provider_allowance import Meter, policy_for, run

NOW = datetime(2026, 12, 13, 0, 8, tzinfo=timezone.utc)
ACTOR = "Prop price history / prop_price_history"
PROVIDER = "odds-api-io"


class Feed:
    def __init__(self, left=95):
        self.calls = 0
        self.left = left

    def __call__(self, path, **params):
        self.calls += 1
        data = [{"id": i, "date": "2026-12-01T10:00:00Z"} for i in range(1, 200)] if path.endswith("events") else {}
        return 200, data, {"x-ratelimit-limit": "100", "x-ratelimit-remaining": str(self.left - self.calls),
                           "other": "sensitive"}


class Budget(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "_usage.json"
        self.store = InMemory()
        self.clock = NOW
        self.warnings = []
        self.meter = Meter(self.store, clock=lambda: self.clock, warn=self.warnings.append)

    def snapshot(self):
        return self.store.days[f"provider-budget-odds-api-io-{self.clock.date().isoformat()}"]

    def read(self, feed, at=NOW, *, daily_budget=135, reserve=45, leagues=("epl",), start="2026-12", **kw):
        self.clock = at
        self.meter.import_history(ACTOR, budget.legacy_usage(self.root, at), at)

        def metered(path, **params):
            admitted = self.meter.take(PROVIDER, "research", ACTOR, history_options=(daily_budget, reserve))
            try:
                status, body, headers = feed(path, **params)
            except history.requests.RequestException:
                self.meter.observe_history(admitted, None, {})
                raise
            self.meter.observe_history(admitted, status, headers)
            return status, body, headers

        return history.download(metered, self.root, leagues, "Test", start, at,
                                reserve=reserve, daily_budget=daily_budget, **kw)

    def test_order_and_utc_hour_shares(self):
        self.assertEqual(policy_for(PROVIDER).daily, budget.DAILY_LIMIT)
        self.assertEqual(list(budget.reservations(NOW).items()), [
            ("gk_saves", 40), ("goalscorer_hot", 195), ("tennis_props", 0), ("other_scheduled", 130)])
        shares = [budget.hour_share(NOW, h) for h in range(24)]
        self.assertEqual(sum(shares), 135)
        self.assertEqual(set(shares), {5, 6})
        self.assertEqual(budget.hour_floor(NOW), 45)
        january = datetime(2027, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(budget.history_limit(january), 54)
        self.assertEqual(budget.hour_floor(january), 47)
        self.assertEqual(budget.DAILY_STOP, 400)

    def test_100_a_day_leaves_history_only_the_late_evening_leftovers(self):
        day = datetime(2027, 1, 5, tzinfo=timezone.utc)
        shares = [budget.hour_share(day, h) for h in range(24)]
        self.assertEqual(sum(shares[:22]), 0)
        self.assertEqual(sum(shares), budget.history_limit(day))
        late = day.replace(hour=22, minute=8)
        # The provider's own counter now covers the day, so a balance under 45 is normal by the evening.
        self.assertEqual(self.read(Feed(left=30), late, start="2027-01")["requests"], 6)
        self.assertEqual(self.read(Feed(left=5), day.replace(hour=23, minute=8), start="2027-01")["requests"], 1)
        self.assertEqual(self.read(Feed(), day.replace(day=6, hour=9), start="2027-01")["requests"], 0)

    def test_repeat_manual_and_scheduled_calls_share_one_ledger_without_borrowing_hours(self):
        for h in (0, 1, 3, 11):
            at = NOW.replace(hour=h)
            first = self.read(Feed(), at, daily_budget=5000, reserve=0, max_requests=5000)
            self.assertEqual(first["requests"], budget.hour_share(NOW, h))
            self.assertEqual(self.read(Feed(), at)["requests"], 0)
        self.assertEqual(self.snapshot()["used"], 23)
        self.assertEqual(self.snapshot()["users"][ACTOR], 23)
        self.assertFalse(self.path.exists())
        tomorrow = NOW.replace(day=14)
        self.assertEqual(self.read(Feed(), tomorrow, daily_budget=1)["requests"], 1)
        self.assertEqual(self.read(Feed(), tomorrow, daily_budget=1)["requests"], 0)

    def test_legacy_same_day_spend_is_carried_once_without_rewriting_archive(self):
        original = json.dumps({"days": {"2026-12-13": 250}, "runs": []})
        self.path.write_text(original, encoding="utf-8")
        feed = Feed()
        self.meter.take(PROVIDER, "gk", "keeper")
        for _ in range(2):
            self.assertEqual(self.read(feed, daily_budget=5000)["requests"], 0)
        self.assertEqual(feed.calls, 0)
        self.assertEqual(self.snapshot()["used"], 251)
        self.assertEqual(self.snapshot()["users"], {"keeper": 1, ACTOR: 250})
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
        self.assertEqual(self.read(Feed(), NOW.replace(day=14), daily_budget=1)["requests"], 1)

    def test_daily_cutoff_uses_shared_actual_spend_and_warning_fires_once(self):
        at = NOW.replace(hour=18)
        key = "provider-budget-odds-api-io-2026-12-13"
        self.store.days[key] = {
            "revision": 1, "used": 399, "users": {"keeper": 40, "scorer": 195, "other": 164},
            "tiers": {"gk": 40, "scorer": 195, "research": 164},
        }
        result = self.read(Feed(), at)
        self.assertEqual(result["requests"], 1)
        self.assertEqual(self.snapshot()["used"], 400)
        self.assertIn("daily cutoff", result["stopped"])
        self.assertEqual(self.read(Feed(), at.replace(hour=19))["requests"], 0)
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("400/500", self.warnings[0])
        self.assertIn(f"{ACTOR}=1", self.warnings[0])

    def test_low_balance_holds_across_the_hour_until_provider_reset(self):
        def low(*args, **kw):
            status, data, headers = Feed(left=46)(*args, **kw)
            return status, data, {**headers, "X-RateLimit-Reset": "2026-12-13T01:05:00Z"}
        report = self.read(low, reserve=1)
        self.assertEqual((report["requests"], report["allowance_left"]), (1, 45))
        self.assertEqual(self.snapshot()["history"]["balance"]["reset_at"], "2026-12-13T01:05:00Z")
        self.assertNotIn("sensitive", json.dumps(self.snapshot()))
        feed = Feed()
        self.assertEqual(self.read(feed, NOW.replace(minute=55))["requests"], 0)
        self.assertEqual(self.read(feed, NOW.replace(hour=1, minute=0))["requests"], 0)
        self.assertEqual(self.read(feed, NOW.replace(hour=1, minute=5))["requests"], 6)

    def test_missing_headers_timeout_and_rate_refusal_count_attempts(self):
        def timeout(*args, **kw):
            raise history.requests.Timeout("sensitive")
        cases = (lambda *a, **kw: (200, [], {}), timeout, lambda *a, **kw: (429, {}, {}))
        for i, feed in enumerate(cases):
            at = NOW.replace(day=14+i)
            self.assertEqual(self.read(feed, at)["requests"], 1)
            self.assertEqual(self.read(Feed(), at)["requests"], 0)
            self.assertEqual(self.snapshot()["used"], 1)
            self.assertNotIn("sensitive", json.dumps(self.snapshot()))
        self.assertEqual(self.read(Feed(), at.replace(hour=7))["requests"], 0)

    def test_hourly_pacing_preserves_progress_through_open_month_leagues(self):
        def empty(path, **params):
            return 200, [], {"x-ratelimit-limit": "100", "x-ratelimit-remaining": "96"}
        for hour in range(4):
            self.read(empty, datetime(2027, 1, 3, hour, tzinfo=timezone.utc), leagues=list(history.LEAGUES), start="2027-01")
        self.assertEqual(len(list(self.root.glob("*/2027-01.json.gz"))), len(history.LEAGUES))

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

    def test_history_yields_if_a_run_crosses_into_another_utc_hour(self):
        with patch("prop_price_history.time.monotonic", side_effect=[100, 100, 111]):
            result = self.read(Feed(), NOW.replace(minute=59, second=50))
        self.assertEqual((result["requests"], result["stopped"]), (1, "hour changed"))

    def test_no_untrusted_header_values_in_balance(self):
        fields = budget.balance({"X-RateLimit-Reset": "secret", "X-RateLimit-Limit": "private",
                                 "X-RateLimit-Remaining": "private", "authorization": "private"})
        self.assertEqual(fields, {"hourly_limit": None, "allowance_left": None, "reset_at": None})

    def test_reset_hold_survives_utc_midnight(self):
        prior = NOW.replace(day=12, hour=23, minute=45)
        def low(*args, **kw):
            status, data, headers = Feed(left=46)(*args, **kw)
            return status, data, {**headers, "X-RateLimit-Reset": "2026-12-13T00:05:00Z"}

        self.assertEqual(self.read(low, prior)["requests"], 1)
        self.assertEqual(self.read(Feed(), NOW.replace(minute=1))["requests"], 0)
        self.assertEqual(self.read(Feed(), NOW.replace(minute=5))["requests"], 5)

    def test_real_entrypoint_uses_shared_reservation_and_never_updates_archive_ledger(self):
        import io
        from types import SimpleNamespace

        original = json.dumps({"days": {"2026-12-13": 1}, "runs": []})
        self.path.write_text(original, encoding="utf-8")
        reply = SimpleNamespace(status_code=200, headers={"x-ratelimit-remaining": "45"}, json=lambda: [])
        real_provider = history.provider

        def entry(_path, run_name, init_globals):
            self.assertEqual(run_name, "__main__")
            history.main(init_globals["configure_provider_history"])

        with patch.dict("os.environ", {"ODDS_API_KEY": "test-only"}), \
                patch("provider_allowance.SnapshotStore", return_value=self.store), \
                patch("provider_allowance.Meter", return_value=self.meter), \
                patch("provider_allowance.utc_now", return_value=NOW), \
                patch("runpy.run_path", side_effect=entry), \
                patch("prop_price_history.datetime", wraps=datetime, side_effect=datetime) as clock, \
                patch("prop_price_history.provider", side_effect=lambda key: real_provider(key, pause=lambda _: None)), \
                patch.object(history.requests.sessions.Session, "send", return_value=reply) as send, \
                patch("sys.stdout", new_callable=io.StringIO):
            clock.now.return_value = NOW
            self.assertEqual(run(Path("prop_price_history.py"), ["--out", str(self.root), "--books", "Test",
                                                               "--start", "2026-12", "--league", "epl"]), 0)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(self.snapshot()["used"], 2)
        self.assertEqual(self.snapshot()["history"]["used"], 2)
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
