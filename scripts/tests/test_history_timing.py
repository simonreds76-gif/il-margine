import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history_timing as probe

BASE = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
END = BASE + timedelta(hours=2)
KEYS = {"ODDSPAPI_API_KEY": "private-a"}


def at(seconds):
    return BASE + timedelta(seconds=seconds)


def ticks(*pairs):
    return [(at(s), Decimal(str(p)) if p else None) for s, p in pairs]


BATCHES = ("singbet,pinnacle,sisal.it", "snai.it,goldbet.it,lottomatica.it", "eurobet.it")


def book(start, prices, offset=0):
    points = [{"createdAt": (start + timedelta(seconds=s)).isoformat(), "price": p, "active": True}
              for s, p in [(3600, 4), (120 + offset, prices[2]), (60 + offset, prices[1]),
                           (0, prices[0]), (120 + offset, prices[2])]]
    return {"markets": {"101": {"outcomes": {"101": {"players": {"0": points}}}}}}


class Timing(unittest.TestCase):
    def test_sort_deduplicate_and_exclude_kickoff(self):
        quotes = book(END - timedelta(hours=1), [2, 2.5, 2])
        data = probe.read_a({"bookmakers": {"sisal.it": quotes}}, END)
        self.assertEqual([float(p) for _, p in data["sisal.it"].legs[0]], [2, 2.5, 2])

    def test_unavailability_reasons_are_exclusive_and_keep_suspensions_separate(self):
        ref = ticks((0, 2), (10, 3))
        cases = [
            ([], set(), True, "no_book_history"),
            ([], set(), False, "no_outcome_history"),
            (ticks((20, 2)), set(), False, "no_prior_quote"),
            (ticks((0, 2), (5, None)), {at(5)}, False, "inactive_at_move"),
            (ticks((0, 2), (10, None)), {at(10)}, False, "inactive_at_move"),
            (ticks((0, 2), (30, None)), {at(30)}, False, "inactive_before_follow"),
            (ticks((0, 2), (12, None)), set(), False, "invalid_or_conflicting"),
        ]
        for target, inactive, empty, reason in cases:
            with self.subTest(reason=reason):
                counts = probe.Counter()
                self.assertEqual(probe.delays(ref, target, 2, counts, inactive, empty), ([], 0, 1))
                self.assertEqual(counts, {reason: 1})

    def test_gap_stats_exclude_openers_cross_fixture_and_suspended_intervals(self):
        def fixture(offset):
            quotes = book(BASE, [2, 3, 2])
            points = quotes["markets"]["101"]["outcomes"]["101"]["players"]["0"]
            points[:] = [{"createdAt": at(offset + t).isoformat(), "active": bool(p), "price": p}
                         for t, p in [(0, 2), (60, 3), (120, 2), (240, 3), (270, None),
                                      (300, 2), (360, 3), (540, 2)]]
            # A simultaneous change on a second outcome is one book update.
            quotes["markets"]["101"]["outcomes"]["102"] = {"players": {"0": points}}
            return probe.read_a({"bookmakers": {"sisal.it": quotes}}, END)
        data = probe.coverage([fixture(0), fixture(1800)], "sisal.it")
        self.assertEqual(data["reopenings"], 4)
        self.assertEqual(data["change_gaps"], {"n": 6, "median_minutes": 2, "p90_minutes": 3})
        self.assertEqual(data["outcome_gaps"]["n"], 12)
        self.assertEqual(probe.gap_summary([])["median_minutes"], None)
        self.assertEqual(probe.gap_summary([4])["p90_minutes"], 4)
        self.assertEqual(probe.gap_summary([1, 3])["p90_minutes"], 2.8)

    def test_raw_identity_checks_all_rows_and_samples_preserve_precision(self):
        quotes = book(BASE, [2, 3, 2])
        points = quotes["markets"]["101"]["outcomes"]["101"]["players"]["0"]
        points[:] = [{"createdAt": at(i+0.123456).isoformat(), "active": True, "price": 2}
                     for i in reversed(range(9))]
        other = json.loads(json.dumps(quotes))
        other["markets"]["101"]["outcomes"]["101"]["players"]["0"][1]["price"] = 4
        def fixture(x):
            return probe.read_a({"bookmakers": {"sisal.it": quotes, "snai.it": x}}, END)
        pair = probe.pair_counts([fixture(quotes), fixture(other), {}], "sisal.it", "snai.it")
        self.assertEqual(pair, {"comparable": 2, "identical": 1})
        self.assertEqual(probe.raw_sample(fixture(quotes)["sisal.it"]),
                         [at(i+0.123456).isoformat() for i in (0, 2, 4, 6, 8)])

    def test_exact_one_point_and_two_nested_views(self):
        ref = ticks((0, 20), (10, 25), (20, 20), (30, 10), (40, 10.01))
        other = ticks((0, 3), (12, 4), (70, 2))
        self.assertEqual(probe.delays(ref, other, 1), ([2/60, 50/60, 40/60], 0, 0))
        self.assertEqual(probe.delays(ref, other, 2), ([40/60], 0, 0))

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


def fixtures(league):
    pairs = [("Cagliari", "Venezia", 14)] if league == 23 else [
        ("Ipswich Town", "Newcastle United", 15), ("Liverpool", "Leeds United", 15),
        ("Fulham", "Brentford", 15), ("Fulham", "Brentford", 16)]
    rows = [dict(startTime=BASE.replace(hour=h).isoformat(), participant1Name=x+" FC",
                 participant2Name=y, statusId=2, fixtureId=f"f{league}-{i}") for i, (x, y, h) in enumerate(pairs)]
    for day in (5, 9, 8, 7, 6, 10, 11):
        rows.append(dict(rows[0], startTime=BASE.replace(day=day, minute=30).isoformat(),
                         statusId=1 if day == 11 else 2, fixtureId=f"d{league}-{day}"))
    return rows


class Reply:
    def __init__(self, data, code=200):
        self.data, self.status_code = data, code

    def json(self):
        return self.data


def get(url, *, params, allow_redirects, timeout):
    assert not allow_redirects and timeout > 0 and params["apiKey"] == "private-a"
    assert url.startswith("https://api.oddspapi.io/v4/")
    if url.endswith("/account"):
        return Reply({"subscriptions": [{"sport_ids": [10], "is_active": True,
                                         "request_limit": 250, "request_count": 100}]})
    if url.endswith("/fixtures"):
        assert params["from"] == "2026-12-05T00:00:00Z" and params["statusId"] == 2
        return Reply(fixtures(params["tournamentId"]))
    assert url.endswith("/historical-odds")
    fid = params["fixtureId"]
    row = next(r for l in [17, 23] for r in fixtures(l) if r["fixtureId"] == fid)
    t = datetime.fromisoformat(row["startTime"]) - timedelta(hours=1)
    books = {}
    for name in params["bookmakers"].split(","):
        if name == "singbet":
            books[name] = book(t, [20, 25, 20])
        elif name == "pinnacle":
            books[name] = book(t, [10, 12.5, 10])
        else:
            books[name] = book(t, [2, 3, 2], offset=30)
    return Reply({"fixtureId": fid, "bookmakers": books})


@patch.dict(os.environ, KEYS, clear=True)
@patch("history_timing.time.sleep")
class Reads(unittest.TestCase):
    def test_exact_batches_and_both_thresholds_share_the_same_39_reads(self, sleep):
        with patch("history_timing.requests.get", side_effect=get) as call:
            reader = probe.Reader()
            report = probe.collect(reader)
        self.assertEqual((call.call_count, reader.counted, report["fixtures"]), (39, 2, 12))
        histories = [c.kwargs["params"] for c in call.call_args_list if c.args[0].endswith("/historical-odds")]
        self.assertEqual([h["bookmakers"] for h in histories], list(BATCHES) * 12)
        ids = [h["fixtureId"] for h in histories[::3]]
        self.assertEqual(len(set(ids)), 12)
        self.assertEqual(ids[3:7], ["d17-10", "d17-9", "d17-8", "d17-7"])
        for i in (1, 2):
            row = report[f"reference_{i}"]
            self.assertEqual(row["changes"], 24)
            for j in range(1, 6):
                label = f"comparison_{j}"
                self.assertEqual(report[label]["fixtures"], 12)
                self.assertEqual(row["1pp"][label]["median_minutes"], 0.5)
                self.assertEqual(row["1pp"][label]["followed"], 24)
                self.assertEqual(row["2pp"][label]["moves"], 0 if i == 1 else 24)
                self.assertEqual(row["2pp"][label]["q3_minutes"], None if i == 1 else 0.5)

    def test_fixture_list_limit_counts_failures_and_unknown_endpoint_is_rejected(self, sleep):
        with patch("history_timing.requests.get", side_effect=probe.requests.Timeout("private-a")) as call:
            reader = probe.Reader()
            for _ in range(2):
                reader.get("/fixtures")
            with self.assertRaises(RuntimeError):
                reader.get("/fixtures")
            with self.assertRaises(ValueError):
                reader.get("/other")
            self.assertEqual((call.call_count, reader.counted, reader.failed), (2, 2, 2))
            self.assertEqual(reader.codes["list"]["no_status"], 2)

    def test_total_limit_includes_failed_requests(self, sleep):
        with patch("history_timing.requests.get", return_value=Reply({}, 503)) as call:
            reader = probe.Reader()
            for _ in range(39):
                reader.get("/historical-odds")
            with self.assertRaises(RuntimeError):
                reader.get("/historical-odds")
            self.assertEqual((call.call_count, reader.failed, reader.counted), (39, 39, 0))

    def test_one_missing_batch_does_not_erase_other_batches_or_count_as_never(self, sleep):
        def partial(url, **kw):
            if kw["params"].get("bookmakers") == BATCHES[1]:
                return Reply({"error": "private-a"}, 404)
            return get(url, **kw)
        with patch("history_timing.requests.get", side_effect=partial) as call:
            reader = probe.Reader()
            report = probe.collect(reader)
        self.assertEqual((call.call_count, reader.failed), (39, 12))
        self.assertEqual(reader.codes["history_2"]["404"], 12)
        row = report["reference_2"]["2pp"]
        self.assertEqual(row["comparison_2"]["unavailable"], 24)
        self.assertEqual(row["comparison_2"]["never_followed"], 0)
        self.assertEqual(row["comparison_5"]["followed"], 24)

    def test_stop_on_failure_and_redact(self, sleep):
        for status in (401, 403, 429):
            out = io.StringIO()
            with patch("history_timing.requests.get", return_value=Reply({"error": "private-a"}, status)) as call:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    self.assertEqual(probe.main(), 1)
                self.assertEqual(call.call_count, 1)
            self.assertIn(f'"{status}": 1', out.getvalue())
            self.assertNotIn("private-a", out.getvalue())

    def test_stop_after_mid_sample_rate_limit_and_keep_earlier_data(self, sleep):
        def limited(url, **kw):
            if kw["params"].get("bookmakers") == BATCHES[1]:
                return Reply({}, 429)
            return get(url, **kw)
        with patch("history_timing.requests.get", side_effect=limited) as call:
            reader = probe.Reader()
            report = probe.collect(reader)
        self.assertEqual(call.call_count, 5)
        self.assertEqual(reader.codes["history_2"], {"429": 1})
        self.assertEqual(report["reference_1"]["fixtures"], 1)
        self.assertEqual(report["comparison_2"]["fixtures"], 0)
        self.assertEqual(report["incomplete_books"], 7)

    def test_http_200_parse_error_count_and_fixture_mismatch(self, sleep):
        def mismatched(url, **kw):
            if kw["params"].get("bookmakers") == BATCHES[1]:
                return Reply({"fixtureId": "other", "bookmakers": {"snai.it": book(BASE, [2, 3, 2])}})
            if kw["params"].get("bookmakers") == BATCHES[2]:
                reply = Reply({})
                reply.json = lambda: json.loads("invalid")
                return reply
            return get(url, **kw)
        with patch("history_timing.requests.get", side_effect=mismatched):
            reader = probe.Reader()
            report = probe.collect(reader)
        self.assertEqual(reader.decode_failures, {"history_3": 12})
        self.assertEqual(reader.codes["history_3"], {"200": 12})
        self.assertEqual(report["incomplete_books"], 4)
        self.assertEqual(report["comparison_2"]["fixtures"], 0)

    def test_reserve_and_missing_configuration(self, sleep):
        response = get(probe.BASE + "/account", params={"apiKey": "private-a"}, allow_redirects=False, timeout=1)
        response.data["subscriptions"][0]["request_count"] = 204
        with patch("history_timing.requests.get", return_value=response) as call:
            with self.assertRaises(ValueError):
                probe.collect(probe.Reader())
            with patch.dict(os.environ, {"ODDSPAPI_API_KEY": ""}), self.assertRaises(ValueError):
                probe.Reader()
            self.assertEqual(call.call_count, 1)

    def test_no_ambiguous_or_unsettled_games(self, sleep):
        rows = fixtures(17)
        target = ("fulham", "brentford", BASE.replace(hour=15))
        self.assertEqual(probe.identify(rows, target), "f17-2")
        self.assertIsNone(probe.identify(rows + [rows[2]], target))
        self.assertIsNone(probe.identify(rows, ("brentford", "fulham", BASE.replace(hour=15))))
        rows[2]["statusId"] = 1
        self.assertIsNone(probe.identify(rows, target))

    def test_aggregate_only_and_no_second_source(self, sleep):
        out = io.StringIO()
        with patch("history_timing.requests.get", side_effect=get), contextlib.redirect_stdout(out):
            self.assertEqual(probe.main(), 0)
        for token in ("private-", "http", "2026-", "ipswich", "sisal", "singbet", "pinnacle", "apikey"):
            self.assertNotIn(token, out.getvalue().lower())
        summary = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual((summary["requests"], summary["quota_calls"]), (39, 2))

    def test_suspension_in_raw_quotes_contributes_one_unavailable_reason(self, sleep):
        quotes = book(BASE, [2, 3, 2])
        points = quotes["markets"]["101"]["outcomes"]["101"]["players"]["0"]
        points.append(dict(createdAt=at(30).isoformat(), price=2, active=False))
        data = probe.read_a({"bookmakers": {"sisal.it": quotes, "pinnacle": book(BASE, [2, 3, 2])}}, at(3600))
        row = probe.reactions([data], "pinnacle", "sisal.it", 2)
        self.assertEqual(row["unavailable_reasons"], {"inactive_at_move": 1})
        self.assertEqual(row["unavailable"], sum(row["unavailable_reasons"].values()))
        self.assertEqual(row["followed"], 1)

    def test_empty_and_incomplete_success_real_errors_fail(self, sleep):
        def empty(url, **kw):
            if url.endswith("/historical-odds"):
                return Reply({"bookmakers": {}})
            return get(url, **kw)
        for fn, exit_code, flag in [(empty, 0, "INSUFFICIENT DATA"),
                                    (lambda *a, **kw: Reply({"error": "private-a"}), 1, "ERROR"),
                                    (lambda *a, **kw: Reply({}, 500), 1, "ERROR")]:
            out = io.StringIO()
            with patch("history_timing.requests.get", side_effect=fn), contextlib.redirect_stdout(out):
                self.assertEqual(probe.main(), exit_code)
            self.assertIn(flag, out.getvalue())

    def test_only_artifact_has_timestamp_samples_and_slugs_no_prices_or_secrets(self, sleep):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "samples.json"
            summary = Path(folder) / "summary.md"
            out = io.StringIO()
            with patch.dict(os.environ, {"TIMING_REPORT": str(path), "GITHUB_STEP_SUMMARY": str(summary)}), contextlib.redirect_stdout(out):
                with patch("history_timing.requests.get", side_effect=get) as call:
                    self.assertEqual(probe.main(), 0)
                    self.assertEqual(call.call_count, 39)
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(report["matches"]), 12)
            self.assertEqual(report["summary"]["pair_1"]["identical"], 12)
            self.assertEqual(report["summary"]["pair_2"]["identical"], 12)
            self.assertIn("INVESTIGATE DATA", out.getvalue())
            self.assertIn("INSUFFICIENT DATA", summary.read_text(encoding="utf-8"))
            self.assertIn("INVESTIGATE DATA", summary.read_text(encoding="utf-8"))
            for match in report["matches"]:
                self.assertEqual(set(match["createdAt"]), set(",".join(BATCHES).split(",")))
                self.assertTrue(all(len(times) == 3 for times in match["createdAt"].values()))
            for token in ("private-a", "apiKey", "http", '"price"'):
                self.assertNotIn(token, path.read_text(encoding="utf-8"))
            self.assertNotIn("createdAt", out.getvalue())
            self.assertNotIn("sisal.it", out.getvalue())

    def test_main_only_manual_read_only_workflow(self, sleep):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/history-timing.yml"
        text = path.read_text(encoding="utf-8")
        self.assertIn("on:\n  workflow_dispatch:\n\npermissions:\n  contents: read", text)
        self.assertIn("if: github.ref == 'refs/heads/main'", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("actions/upload-artifact@", text)
        self.assertIn("TIMING_REPORT:", text)
        self.assertEqual(text.count("secrets."), 1)
        self.assertIn("secrets.ODDSPAPI_API_KEY", text)
        for token in ("schedule:", "environment:", "ODDS_API_KEY", "ODDS_API_IO_KEY"):
            self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
