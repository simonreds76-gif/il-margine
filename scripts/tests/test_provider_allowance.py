import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".github/actions/provider-allowance"))
from provider_allowance import Budget, Denied, Meter, SnapshotStore, StoreFailure, policy_for, provider_for, run, tier_for


class InMemory:
    def __init__(self, collide=False):
        self.days = {}
        self.collide = collide

    def read(self, key):
        return self.days.get(key)

    def write(self, key, old, new):
        if self.collide:
            self.collide = False
            return False
        self.days[key] = new
        return True


class ProviderBudgetTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemory(collide=True)
        self.warnings = []
        self.clock = datetime(2026, 12, 12, 18, 28, tzinfo=timezone.utc)
        self.meter = Meter(self.store, clock=lambda: self.clock, warn=self.warnings.append)
        self.policy = Budget(daily=10, gk=4, scorer=3, burst=10, interval=60, gk_burst=0)

    def take(self, actor, count):
        for _ in range(count):
            self.meter.take("moviodds", actor, actor, self.policy)


    def test_movi_uses_live_reserve_only_inside_actual_windows(self):
        import requests
        from datetime import timedelta
        def script(path, run_name, init_globals):
            call = init_globals["moviodds_request"]
            for minutes in (50, 10, 61, 39, 21, 0, -1, None):
                kickoff = self.clock + timedelta(minutes=minutes) if minutes is not None else None
                call(kickoff, requests.get, "https://moviodds.com/quotes")
        env = {"GITHUB_STEP_SUMMARY":"","PROVIDER_ALLOWANCE_COUNTS":""}
        with patch("provider_allowance.SnapshotStore",return_value=self.store), \
             patch("provider_allowance.utc_now",return_value=self.clock), \
             patch("provider_allowance.Meter",return_value=self.meter), \
             patch("requests.sessions.Session.send",return_value=SimpleNamespace(status_code=200,history=[])), \
             patch.dict(os.environ,env), patch("runpy.run_path",side_effect=script):
            self.assertEqual(run(Path("moviodds_scorer_prices.py"),[]),0)
        self.assertEqual(self.store.read("provider-budget-moviodds-2026-12-12")["tiers"],
                         {"scorer":2, "research":6})


    def test_tennis_board_reads_have_three_a_day_from_the_scorer_share(self):
        """16 to 21 Dec: 12 of 18 Bet365 tennis board reads were refused, because research runs only after the whole unused
        keeper and scorer share. Three reads a day now come out of the scorer share; keeper calls are never touched."""
        policy = Budget(daily=12, gk=4, scorer=5, burst=50, interval=60, gk_burst=0, board=3)
        take = lambda tier: self.meter.take("moviodds", tier, tier, policy)
        for _ in range(3):
            take("research")
        with self.assertRaisesRegex(Denied, "priority headroom"):
            take("research")
        for _ in range(3):
            take("board")
        with self.assertRaisesRegex(Denied, "priority headroom"):
            take("board")
        take("scorer"), take("scorer")
        with self.assertRaisesRegex(Denied, "priority headroom"):
            take("scorer")
        for _ in range(4):
            take("gk")

    def test_an_hourly_tennis_board_read_leaves_football_its_research_calls(self):
        """26 to 30 Dec: football's scorer prices used 14 to 22 calls a day, nearly all of the 16 outside the two shares, and were refused 10 to 14
        times a day. Tennis board reads come out of the scorer share (at most 22 of 72 used in December), not out of those 16."""
        policy, day, done = policy_for("moviodds"), datetime(2026, 12, 13, tzinfo=timezone.utc), {"board": 0, "research": 0}
        for minute in range(0, 24 * 60, 5):
            self.clock = day.replace(hour=minute // 60, minute=minute % 60)
            for tier, asks in (("board", minute % 60 == 15), ("research", minute >= 10 * 60)):      # football asks from 10:00, after ten tennis reads
                if asks:
                    try:
                        self.meter.take("moviodds", tier, tier); done[tier] += 1
                    except Denied:
                        pass
        self.assertEqual(done, {"board": 24, "research": 16})
        self.clock = day.replace(hour=23, minute=59)
        for tier, calls in (("scorer", 48), ("gk", 72)):           # and what is left of both shares is still there
            for _ in range(calls):
                self.clock = self.clock.replace(second=0); self.store.days["provider-budget-moviodds-2026-12-13"]["recent"] = []
                self.meter.take("moviodds", tier, tier)
        self.assertEqual(self.store.read("provider-budget-moviodds-2026-12-13")["used"], 160)

    def test_board_share_is_moviodds_only_and_daily_total_is_unchanged(self):
        self.assertEqual((policy_for("moviodds").board, policy_for("moviodds").daily, policy_for("moviodds").gk), (24, 160, 72))
        self.assertEqual(policy_for("odds-api-io").board, 0)
        from provider_allowance import tier_for
        self.assertEqual(tier_for(Path("scripts/tennis_softbook_capture.py")), "board")
        self.assertEqual(tier_for(Path("scripts/tennis_match_props_reads.py")), "tennis_props")
        self.assertEqual(tier_for(Path("scripts/anything_else.py")), "research")

    def test_tennis_capture_run_uses_the_board_share_for_moviodds_only(self):
        import requests
        def script(path, run_name, **_):
            requests.get("https://moviodds.com/odds")
            requests.get("https://api.odds-api.io/v3/events")
        env = {"GITHUB_STEP_SUMMARY": "", "PROVIDER_ALLOWANCE_COUNTS": ""}
        with patch("provider_allowance.SnapshotStore", return_value=self.store), \
             patch("provider_allowance.utc_now", return_value=self.clock), \
             patch("provider_allowance.Meter", return_value=self.meter), \
             patch("requests.sessions.Session.send", return_value=SimpleNamespace(status_code=200, history=[])), \
             patch.dict(os.environ, env), patch("runpy.run_path", side_effect=script):
            self.assertEqual(run(Path("tennis_softbook_capture.py"), []), 0)
        self.assertEqual(self.store.read("provider-budget-moviodds-2026-12-12")["tiers"], {"board": 1})
        self.assertEqual(self.store.read("provider-budget-odds-api-io-2026-12-12")["tiers"], {"research": 1})

    def test_tennis_player_price_reads_have_their_own_strict_share(self):
        """2 Jan 2027: Bet365 double faults and aces come one match at a time. They take at most 20 calls a day out of the
        scorer share (at most 22 of 72 used in December) and never one of football's 16 calls outside the shares."""
        policy, done = policy_for("moviodds"), {"props": 0, "board": 0, "research": 0}
        self.assertEqual((policy.props, policy.board, policy.scorer, policy.daily), (20, 24, 72, 160))
        for minute in range(24 * 60):
            self.clock = datetime(2027, 1, 2, minute // 60, minute % 60, tzinfo=timezone.utc)
            for tier, asks in (("props", minute % 5 == 0), ("board", minute % 60 == 15), ("research", minute >= 600 and minute % 5 == 0)):
                if asks:
                    try:
                        self.meter.take("moviodds", tier, tier); done[tier] += 1
                    except Denied as held:
                        self.assertTrue(held.deferred_by_budget)
        self.assertEqual(done, {"props": 20, "board": 24, "research": 16})
        for tier, calls in (("scorer", 28), ("gk", 72)):
            for _ in range(calls):
                self.store.days["provider-budget-moviodds-2027-01-02"]["recent"] = []
                self.meter.take("moviodds", tier, tier)
        self.assertEqual(self.store.read("provider-budget-moviodds-2027-01-02")["used"], 160)

    def test_tennis_props_job_uses_that_share_for_moviodds_only(self):
        import requests
        def script(path, run_name, **_):
            requests.get("https://moviodds.com/odds")
            requests.get("https://moviodds.com/quotes?fi=1")
            requests.get("https://api.odds-api.io/v3/events")
        with patch("provider_allowance.SnapshotStore", return_value=self.store), \
             patch("provider_allowance.utc_now", return_value=self.clock), \
             patch("provider_allowance.Meter", return_value=self.meter), \
             patch("requests.sessions.Session.send", return_value=SimpleNamespace(status_code=200, history=[])), \
             patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": "", "PROVIDER_ALLOWANCE_COUNTS": ""}), patch("runpy.run_path", side_effect=script):
            self.assertEqual(run(Path("tennis-props-scrape-bet365.py"), []), 0)
        self.assertEqual(self.store.read("provider-budget-moviodds-2026-12-12")["tiers"], {"props": 2})
        self.assertEqual(self.store.read("provider-budget-odds-api-io-2026-12-12")["tiers"], {"research": 1})

    def test_shared_slot_claim_survives_races(self):
        kwargs = dict(provider="moviodds", tier="scorer", actor="capture", policy=self.policy)
        self.meter.take(**kwargs, window_claim="fixture-a-T50")
        with self.assertRaises(Denied) as caught:
            self.meter.take(**kwargs, window_claim="fixture-a-T50")
        self.assertTrue(caught.exception.already_attempted)
        self.meter.take(**kwargs, window_claim="fixture-a-T10")
        self.assertEqual(next(iter(self.store.days.values()))["used"],2)

    def test_supplement_is_private_and_never_runs_a_normal_refresh(self):
        folder = Path(__file__).resolve().parents[2]/".github/workflows"
        body = (folder/"moviodds-live-windows.yml").read_text()
        self.assertIn('20,40,50 10-22 * * *',body)
        self.assertIn('python "$PROVIDER_ALLOWANCE_RUN" scripts/moviodds_scorer_prices.py --windows-only',body)
        self.assertIn('/data/goalscorer/confirmed-lineups.json',body)
        self.assertIn('contents: read',body)
        self.assertIn('il-margine-match-archive',body)
        self.assertNotIn('pull_request:',body)
        self.assertNotIn('golden-with-speed-insights-branch-writes',body)
        self.assertNotIn('goalscorer-live-hosted.py',body)

    def test_shared_store_reserves_keeper_then_scorer_and_warns_only_once(self):
        self.take("research", 3)
        with self.assertRaisesRegex(Denied, "priority headroom"):
            self.take("research", 1)
        self.take("scorer", 3)
        with self.assertRaisesRegex(Denied, "priority headroom"):
            self.take("scorer", 1)
        self.take("gk", 4)
        self.take("gk", 1)
        with self.assertRaisesRegex(Denied, "daily cap"):
            self.take("research", 1)
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("8/10", self.warnings[0])
        for count in ("research=3", "scorer=3", "gk=2"):
            self.assertIn(count, self.warnings[0])
        self.assertEqual(self.store.read("provider-budget-moviodds-2026-12-12")["used"], 11)

    def test_burst_headroom_and_utc_day_reset(self):
        burst = Budget(daily=20, gk=0, scorer=0, burst=4, interval=3600, gk_burst=1)
        for _ in range(3):
            self.meter.take("odds-api-io", "research", "prop-history", burst)
        with self.assertRaisesRegex(Denied, "rate headroom"):
            self.meter.take("odds-api-io", "research", "prop-history", burst)
        self.meter.take("odds-api-io", "gk", "keepers", burst)
        self.clock = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
        self.meter.take("odds-api-io", "research", "prop-history", burst)
        self.assertEqual(self.store.read("provider-budget-odds-api-io-2026-12-13")["used"], 1)

    def test_scope_and_policy_do_not_mix_other_odds_providers(self):
        self.assertEqual(provider_for("https://moviodds.com/quotes"), "moviodds")
        self.assertEqual(provider_for("https://api.odds-api.io/v3/odds"), "odds-api-io")
        self.assertIsNone(provider_for("https://api.the-odds-api.com/v4/sports"))
        self.assertIsNone(provider_for("https://api.odds-api.io.example.com/v3/odds"))
        self.assertLessEqual(policy_for("moviodds").daily * 31, 5000)

    def test_midnight_crosscheck_uses_history_share_and_leaves_morning_keeper_headroom(self):
        from prop_history_budget import CROSSCHECK_CAP, history_limit

        self.clock = datetime(2026, 12, 13, 0, 8, tzinfo=timezone.utc)
        dispatches = ["2026-12-13T00:01:00Z"]
        self.meter.import_crosschecks(dispatches, self.clock)
        self.meter.import_crosschecks(dispatches, self.clock)
        key = "provider-budget-odds-api-io-2026-12-13"
        record = self.store.read(key)
        self.assertEqual(record["used"], CROSSCHECK_CAP)
        self.assertEqual(record["users"]["History cross-check (reserved)"], CROSSCHECK_CAP)
        self.assertEqual(record["history"]["used"], CROSSCHECK_CAP)
        with self.assertRaisesRegex(Denied, "history hourly pacing"):
            self.meter.take("odds-api-io", "research", "Prop history", history_options=(135, 45))

        self.clock = datetime(2026, 12, 13, 8, 15, tzinfo=timezone.utc)
        self.assertEqual(history_limit(self.clock) - CROSSCHECK_CAP, 130)
        for _ in range(95):
            self.meter.take("odds-api-io", "scorer", "Hot poll")
        with self.assertRaisesRegex(Denied, "rate headroom"):
            self.meter.take("odds-api-io", "scorer", "Hot poll")
        for _ in range(5):
            self.meter.take("odds-api-io", "gk", "GK Saves v1")
        self.assertEqual(self.store.read(key)["users"]["GK Saves v1"], 5)

    def test_hot_poll_reports_captured_child_attempts_and_zero_for_unused_provider(self):
        import subprocess
        from provider_allowance import report_run

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            counts = root / "attempts.jsonl"
            child = root / "goalkeeper-saves-capture.py"
            child.write_text(
                "import requests\n"
                "def send(self, request, **kwargs):\n"
                "    return requests.Response()\n"
                "requests.adapters.HTTPAdapter.send = send\n"
                "requests.get('https://api.odds-api.io/v3/events', stream=True)\n",
                encoding="utf-8",
            )

            def launches_child(_path, run_name):
                result = subprocess.run([sys.executable, str(child)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

            env = {"PROVIDER_ALLOWANCE_COUNTS": str(counts), "PROVIDER_ALLOWANCE_URL": "",
                   "PROVIDER_ALLOWANCE_KEY": "", "NEXT_PUBLIC_SUPABASE_URL": "",
                   "SUPABASE_SERVICE_ROLE_KEY": "", "GITHUB_STEP_SUMMARY": ""}
            with patch.dict(os.environ, env), patch("runpy.run_path", side_effect=launches_child):
                self.assertEqual(run(root / "goalscorer-live-hosted.py", []), 0)
            with patch.dict(os.environ, env), patch("sys.stdout", new_callable=io.StringIO) as output:
                report_run(counts)
            self.assertIn("odds-api-io=1", output.getvalue())
            self.assertIn("moviodds=0", output.getvalue())


    def test_store_revision_guard_and_counter_update(self):
        import io
        import json
        from urllib.parse import parse_qs, urlsplit

        requests = []
        def wire(request, timeout):
            requests.append(request)
            return io.BytesIO(b'[{"payload": {"revision": 1, "used": 1}}]')

        store = SnapshotStore("https://test.invalid", "test-only-secret", wire)
        key = "provider-budget-moviodds-2026-12-12"
        self.assertEqual(store.read(key)["used"], 1)
        self.assertTrue(store.write(key, {"revision": 1}, {"revision": 2, "used": 2}))
        update = requests[-1]
        self.assertEqual(update.get_method(), "PATCH")
        self.assertEqual(parse_qs(urlsplit(update.full_url).query)["payload->>revision"], ["eq.1"])
        self.assertEqual(json.loads(update.data)["payload"]["used"], 2)
        self.assertNotIn("test-only-secret", update.full_url)

    def test_successful_script_that_caught_429_still_fails_at_runner(self):
        import requests

        def provider(_path, run_name):
            reply = requests.get("https://api.odds-api.io/v3/events?apiKey=test-only-secret")
            self.assertEqual(reply.status_code, 429)
            print("https://api.odds-api.io/v3/events?apiKey=test-only-secret")

        with patch("provider_allowance.SnapshotStore", return_value=self.store), \
                patch("runpy.run_path", side_effect=provider), \
                patch.object(requests.sessions.Session, "send", return_value=SimpleNamespace(status_code=429)), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            result = run(Path("history_timing.py"), [])
        self.assertEqual(result, 1)
        self.assertIn("odds-api-io HTTP 429", output.getvalue())
        self.assertNotIn("test-only-secret", output.getvalue())

    def test_keeper_capture_reaches_provider_when_budget_gate_fails(self):
        import requests

        def capture(_path, run_name):
            for _ in range(2):
                self.assertEqual(requests.get("https://moviodds.com/quotes").status_code, 200)

        problems = (StoreFailure("unreadable"), TimeoutError(), ValueError("invalid balance"),
                    Denied("moviodds", "daily cap", hard=True))
        for error in problems:
            with self.subTest(error=type(error).__name__), \
                    patch("provider_allowance.SnapshotStore", return_value=self.store), \
                    patch.object(Meter, "take", side_effect=error) as allowance, \
                    patch("runpy.run_path", side_effect=capture), \
                    patch.object(requests.sessions.Session, "send", return_value=SimpleNamespace(status_code=200)) as send, \
                    patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(run(Path("goalkeeper-saves-capture.py"), []), 0)
                self.assertEqual(allowance.call_count, 1)
                self.assertEqual(send.call_count, 2)
                self.assertEqual(output.getvalue().count("::warning::"), 1)
                self.assertIn("continuing capture", output.getvalue())

        with patch("provider_allowance.SnapshotStore", side_effect=StoreFailure("unconfigured")), \
                patch("runpy.run_path", side_effect=capture), \
                patch.object(requests.sessions.Session, "send", return_value=SimpleNamespace(status_code=200)) as send, \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(run(Path("goalkeeper-saves-capture.py"), []), 0)
            self.assertEqual(send.call_count, 2)
            self.assertIn("continuing capture", output.getvalue())

    def spend(self, tier, count):
        for _ in range(count):
            self.meter.take("odds-api-io", tier, tier)

    def refused(self, tier):
        with self.assertRaises(Denied) as stop:
            self.meter.take("odds-api-io", tier, tier)
        self.assertFalse(stop.exception.hard)

    def test_free_key_drops_to_100_a_day_on_5_january(self):
        self.assertEqual(policy_for("odds-api-io", datetime(2027, 1, 4, 23, 59, tzinfo=timezone.utc)).daily, 500)
        small = policy_for("odds-api-io", datetime(2027, 1, 5, tzinfo=timezone.utc))
        self.assertLess(small.daily, 100)
        self.assertLess(sum(count for _, count in small.shares), small.daily)
        self.assertEqual(policy_for("moviodds", datetime(2027, 1, 5, tzinfo=timezone.utc)).daily, 160)

    def test_scorer_and_research_reads_never_take_the_fixture_lists_other_jobs_need(self):
        # Team shots, corners, keeper saves and Bet365 tennis props all start from this provider's fixture list.
        self.clock = datetime(2027, 1, 9, 9, tzinfo=timezone.utc)
        shares = dict(policy_for("odds-api-io", self.clock).shares)
        free = policy_for("odds-api-io", self.clock).daily - sum(shares.values())
        self.spend("research", free)
        self.refused("research")
        self.spend("scorer", shares["scorer"])
        self.refused("scorer")
        self.spend("counts", shares["counts"])
        self.spend("tennis_props", shares["tennis_props"])
        self.spend("gk", shares["gk"])
        self.assertEqual(self.store.read("provider-budget-odds-api-io-2027-01-09")["used"], 95)

    def test_calls_left_late_in_the_evening_go_to_the_history_download(self):
        self.clock = datetime(2027, 1, 9, 21, 59, tzinfo=timezone.utc)
        self.spend("research", 9)
        self.refused("research")
        self.clock = datetime(2027, 1, 9, 22, 0, tzinfo=timezone.utc)
        self.spend("research", 5)

    def test_new_job_groups_still_count_as_research_before_5_january(self):
        key = "provider-budget-odds-api-io-2026-12-12"
        self.store.days[key] = {"revision": 1, "used": 270, "tiers": {}}
        for tier in ("counts", "tennis_props"):
            self.refused(tier)

    def test_tennis_props_protects_only_the_fixture_list(self):
        # One morning run must not spend the calls the 15:25 run needs for its Bet365 fixtures.
        import requests
        self.clock = datetime(2027, 1, 12, 8, 25, tzinfo=timezone.utc)

        def script(_path, run_name):
            for path in ("events", "odds/multi", "odds/multi"):
                requests.get("https://api.odds-api.io/v3/" + path)
        with patch("provider_allowance.SnapshotStore", return_value=self.store), \
                patch("provider_allowance.Meter", return_value=self.meter), \
                patch("requests.sessions.Session.send", return_value=SimpleNamespace(status_code=200, history=[])), \
                patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": "", "PROVIDER_ALLOWANCE_COUNTS": ""}), \
                patch("runpy.run_path", side_effect=script):
            self.assertEqual(run(Path("tennis-props-scrape-bet365.py"), []), 0)
        self.assertEqual(self.store.read("provider-budget-odds-api-io-2027-01-12")["tiers"],
                         {"tennis_props": 1, "research": 2})

    def test_jobs_are_filed_in_their_own_group(self):
        self.assertEqual(tier_for(Path("team-shots-scrape-odds.py")), "counts")
        self.assertEqual(tier_for(Path("tennis-props-scrape-bet365.py")), "tennis_props")
        self.assertEqual(tier_for(Path("prop_price_history.py")), "research")

    def test_odds_api_uses_published_daily_budget_and_warns_at_400(self):
        self.assertEqual(policy_for("odds-api-io").daily, 500)
        key = "provider-budget-odds-api-io-2026-12-12"
        self.store.days[key] = {"revision": 1, "used": 399}
        self.meter.take("odds-api-io", "gk", "keeper")
        self.assertIn("400/500", self.warnings[0])

    def test_keeper_budget_outage_does_not_hide_real_provider_refusal(self):
        import requests

        def capture(_path, run_name):
            self.assertEqual(requests.get("https://moviodds.com/quotes").status_code, 429)

        with patch("provider_allowance.SnapshotStore", side_effect=StoreFailure("unconfigured")), \
                patch("runpy.run_path", side_effect=capture), \
                patch.object(requests.sessions.Session, "send", return_value=SimpleNamespace(status_code=429)) as send, \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(run(Path("goalkeeper-saves-capture.py"), []), 1)
        self.assertEqual(send.call_count, 1)
        self.assertIn("continuing capture", output.getvalue())
        self.assertIn("::error::moviodds HTTP 429", output.getvalue())
