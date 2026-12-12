import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history_crosscheck as check
from prop_history_budget import Budget, apply_crosscheck_reservations

NOW = datetime(2026, 12, 13, 0, 1, tzinfo=timezone.utc)
BASE = NOW.replace(minute=0) - timedelta(hours=11)
TEAMS = [("Ipswich Town", "Newcastle United", 17), ("Liverpool FC", "Leeds United", 17),
         ("Fulham", "Brentford", 17), ("Cagliari Calcio", "Venezia FC", 23)]
KEYS = {"ODDSPAPI_API_KEY": "hidden-a", "ODDS_API_KEY": "hidden-b"}


def ledger(**kw):
    return {"days": {}, "runs": [], **kw}


def events():
    return [dict(id=i, home=h, away=a, date=BASE.replace(hour=14 if n == 23 else 15).isoformat(),
                 status="settled", league={"slug": "italy-serie-a" if n == 23 else "england-premier-league"})
            for i, (h, a, n) in enumerate(TEAMS, 1)]


def history(i):
    def book(prices):
        points = [dict(createdAt=(BASE + timedelta(seconds=t)).isoformat(), active=True, price=p)
                  for t, p in prices]
        return {"markets": {"101": {"outcomes": {"101": {"players": {"0": points}}}}}}
    return {"fixtureId": f"a{i}", "bookmakers": {
        "ladbrokes": book([(0, 2), (100, 3), (200, 4), (250, 5), (7200, 6)]),
        "singbet": book([(0, 20), (40, 25)]),  # exactly 1pp
        "pinnacle": book([(0, 10), (70, 12.5), (7200, 9)]),  # exactly 2pp before kickoff
    }}


def movements(i):
    def point(t, p):
        return {"timestamp": int(BASE.timestamp() * 1000 + t * 1000), "home": str(p), "draw": 3, "away": 4}
    return {"eventid": str(i), "bookmaker": "Ladbrokes", "opening": point(0, 2),
            "movements": [point(0, 2), point(110, 3), point(230, 4), point(300, 8)],
            "latest": point(300, 8)}


class Reply:
    def __init__(self, data, left="95", status=200):
        self.data, self.status_code = data, status
        self.headers = {"x-ratelimit-limit": "100", "x-ratelimit-remaining": left,
                        "x-ratelimit-reset": "2026-12-13T01:00:00Z", "other": "hidden"}

    def json(self):
        return self.data


def get(url, *, params, timeout, allow_redirects):
    assert timeout > 0 and not allow_redirects
    if url.startswith(check.source.BASE + "/"):
        assert params["apiKey"] == "hidden-a"
        if url.endswith("/account"):
            return Reply({"subscriptions": [dict(is_active=True, sport_ids=[10], request_limit=250, request_count=20)]})
        if url.endswith("/fixtures"):
            assert params["sportId"] == 10 and params["statusId"] == 2
            return Reply([dict(fixtureId=f"a{r['id']}", participant1Name=r["home"], participant2Name=r["away"],
                               statusId=2, tournamentId=TEAMS[r["id"]-1][2], startTime=r["date"]) for r in events()])
        assert url.endswith("/historical-odds") and params["bookmakers"] == "singbet,pinnacle,ladbrokes"
        return Reply(history(int(params["fixtureId"][1:])))
    assert url.startswith("https://api.odds-api.io/v3/") and params["apiKey"] == "hidden-b"
    if url.endswith("/events"):
        assert params["status"] == "settled" and params["sport"] == "football" and "league" not in params
        return Reply(events())
    assert url.endswith("/odds/movements") and params["market"] == "ML" and params["bookmaker"] == "Ladbrokes"
    return Reply(movements(params["eventId"]))


@patch.dict(os.environ, KEYS, clear=True)
@patch("time.sleep")
class CrossCheck(unittest.TestCase):
    def run_check(self, provider=get, data=None, now=NOW):
        with patch("requests.get", side_effect=provider) as calls:
            report = check.run(data if data is not None else ledger(), lambda: now)
        return report, calls

    def test_exact_counts_and_call_caps(self, sleep):
        report, calls = self.run_check()
        self.assertEqual(calls.call_count, 11)
        self.assertEqual(report["calls"], {"a": 6, "b_list": 1, "b_movements": 4})
        self.assertEqual(report["fixtures"], 4)
        self.assertIsNone(report["stopped"])
        self.assertEqual(report["changes_a"], 12)
        self.assertEqual(report["changes_b"], 12)
        self.assertEqual((report["matched"], report["a_only"], report["b_only"]), (8, 4, 4))
        self.assertEqual((report["median_seconds"], report["max_seconds"]), (20, 30))
        for token in ("hidden", "http", "ladbrokes", "ipswich", "2026-12-12"):
            self.assertNotIn(token, json.dumps(report).lower())

    def test_lag_both_feeds_same_calls_from_midnight_uk(self, sleep):
        for minute in (0, 10):
            result, calls = self.run_check(now=NOW.replace(minute=minute))
            self.assertEqual((calls.call_count, result["quota_a"]), (11, 1))
            for feed, crown, pinnacle in (("a", 1, 0.5), ("b", 1.1667, 0.6667)):
                lag = result["lag"][feed]
                self.assertEqual(lag["reference_1"]["1pp"]["median_minutes"], crown)
                self.assertEqual(lag["reference_1"]["2pp"]["moves"], 0)
                for threshold in ("1pp", "2pp"):
                    view = lag["reference_2"][threshold]
                    self.assertEqual((view["moves"], view["followed"]), (4, 4))
                    self.assertEqual(view["median_minutes"], pinnacle)

    def test_missing_second_history_keeps_first_feed_lag(self, sleep):
        def missing(url, **kw):
            if url.endswith("/odds/movements"):
                return Reply({}, status=404)
            return get(url, **kw)
        report, calls = self.run_check(missing)
        self.assertEqual((calls.call_count, report["fixtures"]), (11, 0))
        self.assertEqual(report["lag"]["a"]["reference_2"]["2pp"]["followed"], 4)
        self.assertEqual(report["lag"]["b"]["reference_2"]["2pp"]["unavailable"], 4)
        self.assertEqual(report["a_only"], 0)

    def test_one_side_only_does_not_match_other_fixture_or_outcome(self, sleep):
        first = check.read_b(movements(1), BASE + timedelta(hours=1)).legs
        other = [first[1], first[0], first[2]]
        result = check.compare([(first, other), (first, [[], [], []]), ([[], [], []], first)])
        self.assertEqual((result["matched"], result["a_only"], result["b_only"]), (0, 6, 6))
        self.assertIsNone(result["median_seconds"])

    def test_unequal_repeats_are_ambiguous_and_not_claimed_as_unique(self, sleep):
        a = [[(BASE + timedelta(seconds=i), v) for i, v in enumerate([2, 3, 2, 3])], [], []]
        b = [a[0][:2], [], []]
        result = check.compare([(a, b)])
        self.assertEqual((result["matched"], result["ambiguous_a"], result["ambiguous_b"]), (0, 2, 1))
        self.assertEqual((result["a_only"], result["b_only"]), (1, 0))

    def test_date_and_budget_preflight(self, sleep):
        for at in (NOW - timedelta(minutes=2), NOW + timedelta(days=1), NOW.replace(hour=23, minute=59, second=59)):
            self.assertEqual(self.run_check(now=at)[1].call_count, 0)
        self.assertEqual(self.run_check(data=ledger(days={"2026-12-13": 35}), now=NOW.replace(hour=23))[1].call_count, 0)
        for record in ({"at": NOW.isoformat(), "requests": 2, "allowance_left": 95},
                       {"at": NOW.isoformat(), "requests": 1, "allowance_left": 44},
                       {"at": NOW.isoformat(), "requests": 1, "stopped": "refused (HTTP 429)"}):
            self.assertEqual(self.run_check(data=ledger(runs=[record]))[1].call_count, 0)
        self.assertEqual(self.run_check(data=ledger(days={"2026-12-13": 134}))[1].call_count, 0)

    def test_low_missing_and_refused_response_stop_without_retry(self, sleep):
        for value, status in [("45", 200), ("44", 200), ("", 200), ("88", 429), ("80", 403)]:
            def denied(url, **kw):
                if url.endswith("/events"):
                    return Reply(events(), left=value, status=status)
                return get(url, **kw)
            report, calls = self.run_check(denied)
            self.assertEqual(report["calls"]["b_list"], 1)
            self.assertEqual(report["calls"]["b_movements"], 0)
            self.assertEqual(sum(c.args[0].endswith("/events") for c in calls.call_args_list), 1)
            self.assertNotEqual(report["status"], "OK")

    def test_cap_guards_extra_calls_and_duplicate_ids(self, sleep):
        reader = check.SharedReader(ledger(), lambda: NOW)
        with patch("requests.get", side_effect=get) as calls:
            reader.get()
            with self.assertRaises(RuntimeError):
                reader.get()
            for i in range(1, 5):
                reader.get(i)
            for extra in (4, 5):
                with self.assertRaises(RuntimeError):
                    reader.get(extra)
        self.assertEqual(calls.call_count, 5)

    def test_rate_limit_midway_keeps_prior_pairs_without_retry(self, sleep):
        def partial(url, **kw):
            if kw["params"].get("eventId") == 2:
                return Reply({"message": "hidden"}, "0", 429)
            return get(url, **kw)
        result, _ = self.run_check(partial)
        self.assertEqual(result["status"], "ERROR")
        self.assertEqual((result["matched"], result["fixtures"]), (2, 1))
        self.assertEqual(result["codes_b"]["b_movements"], {"200": 1, "429": 1})
        self.assertNotIn("hidden", json.dumps(result))

    def test_transport_failure_stops_without_exposing_address(self, sleep):
        def timeout(url, **kw):
            if url.endswith("/events"):
                raise check.requests.Timeout("hidden-b")
            return get(url, **kw)
        result, calls = self.run_check(timeout)
        self.assertEqual((calls.call_count, result["status"]), (3, "ERROR"))
        self.assertNotIn("hidden", json.dumps(result))

    def test_identical_repeats_are_chronological_and_strict_two_minute_warning(self, sleep):
        def series(delay):
            return [[(BASE + timedelta(seconds=i+delay), v) for i, v in enumerate([2, 3, 2, 3])], [], []]
        self.assertEqual(check.compare([(series(0), series(120))])["over_120_seconds"], 0)
        self.assertEqual(check.compare([(series(0), series(121))])["over_120_seconds"], 3)

    def test_earlier_dispatch_and_prior_archive_usage_charge_same_hour(self, sleep):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "reservations.json"
            path.write_text(json.dumps({"earlier": [NOW.isoformat()]}))
            with patch.dict(os.environ, {"HISTORY_RESERVATIONS": str(path)}):
                self.assertEqual(self.run_check()[1].call_count, 0)
                budget = Budget(NOW.replace(hour=1), ledger(days={"2026-12-13": 130}), 135, 45)
                self.assertEqual(budget.stop(), "daily budget")
                self.assertEqual(budget.spent, 130)
                self.assertEqual(budget.crosscheck, 5)

    def test_balance_rechecked_after_every_read_and_missing_games_are_not_one_sided(self, sleep):
        def partial(url, **kw):
            if url.endswith("/odds/movements"):
                return Reply(movements(kw["params"]["eventId"]), "45")
            return get(url, **kw)
        report, _ = self.run_check(partial)
        self.assertEqual((report["calls"]["b_movements"], report["fixtures"]), (1, 1))
        self.assertEqual((report["a_only"], report["b_only"]), (1, 1))

    def test_duplicate_wrong_kickoff_and_replaced_events_not_substituted(self, sleep):
        def partial(url, **kw):
            if url.endswith("/events"):
                rows = events()
                rows[0]["replacedBy"] = 123
                rows[1]["date"] = BASE.isoformat()
                return Reply(rows + [dict(rows[2], id=25)])
            return get(url, **kw)
        report, _ = self.run_check(partial)
        self.assertEqual(report["fixtures"], 1)
        self.assertEqual(report["calls"]["b_movements"], 1)

    def test_budget_debit_is_shared_without_editing_the_archive(self, sleep):
        original = ledger()
        b = Budget(NOW, original, 135, 45)
        apply_crosscheck_reservations(b, [NOW.isoformat()])
        self.assertEqual(b.stop(), "cross-check window")
        self.assertEqual((b.estimated(), b.spent), (5, 0))
        self.assertEqual(original, ledger())
        later = Budget(NOW.replace(hour=1), original, 135, 45)
        apply_crosscheck_reservations(later, [NOW.isoformat()])
        self.assertIsNone(later.stop())
        self.assertEqual(later.estimated(), 5)
        # An hour with a share of six must not spend its last call on a stale balance.
        apply_crosscheck_reservations(later, [NOW.replace(hour=1).isoformat()])
        self.assertIsNotNone(later.stop())

    def test_prior_low_known_balance_cannot_prompt_a_probe(self, sleep):
        previous = {"at": NOW.isoformat(), "requests": 1, "allowance_left": 45,
                    "reset_at": "2026-12-13T01:05:00Z"}
        report, calls = self.run_check(data=ledger(runs=[previous]), now=NOW.replace(hour=1))
        self.assertEqual(calls.call_count, 0)
        self.assertEqual(report["stopped"], "allowance")

    def test_workflow_is_read_only_manual_and_shares_lock(self, sleep):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/history-crosscheck.yml"
        text = path.read_text(encoding="utf-8")
        for required in ("workflow_dispatch:", "github.ref == 'refs/heads/main'", "contents: read",
                         "group: prop-price-history", "persist-credentials: false"):
            self.assertIn(required, text)
        for forbidden in ("schedule:", "workflow_run:", "git push", ": write", "ODDS_API_IO_KEY"):
            self.assertNotIn(forbidden, text)
        history = path.with_name("prop-price-history.yml").read_text(encoding="utf-8")
        for flow in (text, history):
            self.assertIn("group: prop-price-history", flow)
            self.assertIn("python scripts/history_reservations.py", flow)
            self.assertIn("HISTORY_RESERVATIONS:", flow)
