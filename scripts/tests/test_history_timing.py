import contextlib
import io
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history_timing as probe

BASE = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
END = BASE + timedelta(hours=2)
KEYS = {"ODDSPAPI_API_KEY": "private-a", "ODDS_API_KEY": "private-b"}


def at(seconds):
    return BASE + timedelta(seconds=seconds)


def ticks(*pairs):
    return [(at(s), Decimal(str(p)) if p else None) for s, p in pairs]


def book(stop=7200):
    points = [{"createdAt": at(s).isoformat(), "price": p, "active": p is not None}
              for s, p in [(stop, 4), (125, 2), (60, 2.5), (0, 2), (125, 2)]]
    return {"markets": {"101": {"outcomes": {"101": {"players": {"0": points}}}}}}


def movement(s, home):
    return {"timestamp": int(at(s).timestamp() * 1000), "home": str(home), "draw": 3, "away": 4}


def history(stop=7200):
    return {"bookmaker": "Sisal IT", "opening": movement(0, 2),
            "movements": [movement(125, 2), movement(60, 2.5), movement(0, 2)],
            "latest": movement(stop, 4)}


class Timing(unittest.TestCase):
    def test_sort_deduplicate_exclude_kickoff_and_match_same_leg(self):
        a = probe.read_a({"bookmakers": {"sisal.it": book()}}, END)
        b = probe.read_b(history(), END)
        self.assertEqual(a["sisal.it"][0], ticks((0, 2), (60, 2.5), (125, 2)))
        self.assertEqual(a["sisal.it"][0], b["sisal.it"][0])
        self.assertEqual(probe.compare([(a, b)], "sisal.it")["matched"], 2)
        b["sisal.it"][0], b["sisal.it"][1] = b["sisal.it"][1], b["sisal.it"][0]
        self.assertEqual(probe.compare([(a, b)], "sisal.it")["matched"], 0)

    def test_exact_two_points_both_directions_first_follow_same_time_and_absent(self):
        # 1/10 - 1/12.5 is exactly two percentage points.
        ref = ticks((0, 10), (10, 12.5), (30, 10), (50, 10.1), (60, 12.5), (80, 10))
        other = ticks((0, 2), (5, 2.2), (11, 2.1), (25, 2.2), (30, 2))
        self.assertEqual(probe.delays(ref, other), ([0.25, 0.0], 1, 0))
        self.assertEqual(probe.delays(ref, []), ([], 0, 3))

    def test_suspension_and_late_first_quote_are_unknown(self):
        ref = ticks((0, 2), (10, 3), (11, None), (50, 2), (60, 3))
        other = ticks((20, 2), (61, None), (70, 4))
        self.assertEqual(probe.delays(ref, other), ([], 0, 2))

    def test_same_direction_for_each_reference_event_and_quartiles(self):
        ref = ticks((0, 2), (60, 3), (120, 4), (180, 5))
        other = ticks((0, 2), (240, 2.1))
        self.assertEqual(probe.delays(ref, other), ([3, 2, 1], 0, 0))
        self.assertEqual(probe.quartiles([3, 2, 1]), [1.5, 2, 2.5])
        self.assertEqual(probe.quartiles([2]), [2, 2, 2])
        self.assertEqual(probe.quartiles([]), [None] * 3)

    def test_baseline_then_unfollowed_is_distinct_from_missing_comparison(self):
        ref = ticks((0, 2), (30, 3))
        self.assertEqual(probe.delays(ref, ticks((0, 3), (40, 2.9))), ([], 1, 0))
        self.assertEqual(probe.delays(ref, ticks((30, 3), (40, 3.1))), ([], 0, 1))

    def test_partial_provider_overlap_and_subsecond_flag(self):
        a = {"sisal.it": [ticks((0, 2), (20, 3)), [], []]}
        b = {"sisal.it": [ticks((0, 2), (140, 3)), [], []]}
        self.assertEqual(probe.compare([(a, b), (a, {})], "sisal.it")["paired_histories"], 1)
        late = {"sisal.it": [ticks((0, 2), (140.000001, 3)), [], []]}
        self.assertEqual(probe.compare([(a, late)], "sisal.it")["status"], "INVESTIGATE DATA")

    def test_absolute_gaps_repeats_ambiguity_no_cross_fixture_matching(self):
        def data(*points):
            return {"sisal.it": [ticks(*points), [], []]}
        a = data((0, 2), (2, 3), (5, 2), (8, 3))
        b = data((0, 2), (4, 3), (7, 2), (128, 3))
        result = probe.compare([(a, b)], "sisal.it")
        self.assertEqual((result["matched"], result["median_seconds"], result["max_seconds"]), (3, 2, 120))
        self.assertEqual(result["over_120_seconds"], 0)
        c = data((0, 2), (4, 3), (125.001, 2))
        result = probe.compare([(c, a), (a, {}), ({}, b)], "sisal.it")
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["over_120_seconds"], 1)
        self.assertEqual(result["status"], "INVESTIGATE DATA")
        self.assertEqual(result["max_seconds"], 120.001)
        self.assertEqual(probe.compare([({}, {})], "sisal.it")["status"], "INSUFFICIENT DATA")


def fixtures(provider, league):
    pairs = [("Cagliari", "Venezia", 14)] if league == 23 else [
        ("Ipswich Town", "Newcastle United", 15), ("Liverpool", "Leeds United", 15),
        ("Fulham", "Brentford", 15), ("Fulham", "Brentford", 16)]
    if provider == "A":
        return [dict(startTime=BASE.replace(hour=h).isoformat(), participant1Name=x+" FC",
                     participant2Name=y, statusId=2, fixtureId=f"f{league}-{i}") for i,(x,y,h) in enumerate(pairs)]
    return [dict(date=BASE.replace(hour=h).isoformat(), home=x, away=y,
                 id=league*100+i) for i,(x,y,h) in enumerate(pairs)]


class Reply:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def get(url, *, params, allow_redirects, timeout):
    assert not allow_redirects and timeout > 0
    if url.endswith("/account"):
        return Reply({"subscriptions": [{"sport_ids": [10], "is_active": True,
                                         "request_limit": 250, "request_count": 100}]})
    if url.endswith("/fixtures"):
        return Reply(fixtures("A", params["tournamentId"]))
    if url.endswith("/historical/events"):
        return Reply(fixtures("B", 23 if params["league"] == "italy-serie-a" else 17))
    if url.endswith("/historical-odds"):
        assert set(params["bookmakers"].split(",")) == {"singbet", "pinnacle", "sisal.it"}
        books = {s: book(10800) for s in ("singbet", "pinnacle", "sisal.it", "snai.it")}
        return Reply({"fixtureId": params["fixtureId"], "bookmakers": books})
    assert url.endswith("/odds/movements") and params["bookmaker"] == "Sisal IT" and params["market"] == "ML"
    return Reply(history(10800))


@patch.dict(os.environ, KEYS)
@patch("history_timing.time.sleep")
class Reads(unittest.TestCase):
    def test_fixed_sample_and_optional_coverage_no_added_calls(self, sleep):
        with patch("history_timing.requests.get", side_effect=get) as call:
            report = probe.collect(probe.Reader())
        self.assertEqual(call.call_count, 13)
        self.assertEqual(report["paired_fixtures"], 4)
        self.assertEqual(report["comparison_1"]["matched"], 8)
        for role in ("reference_1", "reference_2"):
            self.assertEqual(report[role]["comparison_1"]["followed"], 8)
            self.assertEqual(report[role]["comparison_2"]["followed"], 8)
            self.assertEqual(report[role]["comparison_3"]["unavailable"], 8)
        for token in ("private-", "http", "ipswich", "sisal", "pinnacle", "2026-", "2.5"):
            self.assertNotIn(token, json.dumps(report).lower())

    def test_missing_history_is_not_a_zero_delay_and_no_redirect_is_followed(self, sleep):
        denied = Reply({"message": "private-b"})
        denied.status_code = 302
        def partial(url, **kw):
            if url.endswith("/odds/movements"):
                return denied
            return get(url, **kw)
        with patch("history_timing.requests.get", side_effect=partial) as call:
            reader = probe.Reader()
            report = probe.collect(reader)
        self.assertEqual((call.call_count, reader.failed), (13, 4))
        self.assertIsNone(report["comparison_1"]["median_seconds"])
        self.assertEqual(report["comparison_1"]["status"], "INSUFFICIENT DATA")
        self.assertEqual(report["reference_1"]["comparison_1"]["followed"], 8)

    def test_bundled_comparisons_and_unrelated_names(self, sleep):
        body = {"bookmakers": {k: history() for k in [*probe.LABELS, "Other"]}}
        self.assertEqual(set(probe.read_b(body, END)), set(probe.COMPARISONS))

    def test_workflow_is_manual_read_only_and_main_only(self, sleep):
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/history-timing.yml"
        text = workflow.read_text(encoding="utf-8")
        self.assertIn("on:\n  workflow_dispatch:\n\npermissions:\n  contents: read", text)
        self.assertIn("if: github.ref == 'refs/heads/main'", text)
        self.assertIn("persist-credentials: false", text)
        self.assertNotIn("schedule:", text)
        self.assertNotIn("environment:", text)

    def test_wrong_kickoff_duplicate_reversed_and_unsettled_do_not_match(self, sleep):
        rows = fixtures("A", 17)
        target = ("fulham", "brentford", 15)
        self.assertEqual(probe.identify(rows, target, "A"), "f17-2")
        self.assertIsNone(probe.identify(rows + [rows[2]], target, "A"))
        self.assertIsNone(probe.identify(rows, ("brentford", "fulham", 15), "A"))
        rows[2]["statusId"] = 1
        self.assertIsNone(probe.identify(rows, target, "A"))
        rows = fixtures("B", 17)
        rows[2]["replacedBy"] = 123
        self.assertIsNone(probe.identify(rows, target, "B"))

    def test_failure_redacted_no_retry_and_budget_counts_failed_calls(self, sleep):
        with patch("history_timing.requests.get", side_effect=probe.requests.Timeout("private-a http")) as call:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertNotEqual(probe.main(), 0)
            self.assertEqual(call.call_count, 1)
            self.assertNotIn("private-a", out.getvalue())
            self.assertNotIn("http", out.getvalue())
        with patch("history_timing.requests.get", side_effect=probe.requests.Timeout()) as call:
            reader = probe.Reader()
            for _ in range(17):
                reader.get("A", "/account")
            self.assertEqual(reader.failed, 17)
            with self.assertRaises(RuntimeError):
                reader.get("A", "/account")
            self.assertEqual(call.call_count, 17)

    def test_reserve_stops_before_fixtures(self, sleep):
        response = get("/account", params={}, allow_redirects=False, timeout=1)
        response.data["subscriptions"][0]["request_count"] = 204
        with patch("history_timing.requests.get", return_value=response) as call:
            with self.assertRaises(ValueError):
                probe.collect(probe.Reader())
            self.assertEqual(call.call_count, 1)


if __name__ == "__main__":
    unittest.main()
