"""One more bookmaker for the matches already listed: right name, small check first, nothing overwritten, no key shown."""
import csv
import gzip
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import oddspapi_backfill as bf  # noqa: E402
import oddspapi_extra_book as xb  # noqa: E402

KEY = "secret-key-123"
CAT = [{"marketId": 1, "marketType": "players-shots", "playerProp": True, "period": "result", "handicap": 0,
        "outcomes": [{"outcomeId": 11, "outcomeName": "1+"}]},
       {"marketId": 9, "marketType": "players-goals", "playerProp": True, "period": "result", "handicap": 0,
        "outcomes": [{"outcomeId": 91, "outcomeName": "1+"}]}]


def rec(t, price, active=True):
    return {"createdAt": t, "price": price, "active": active}


class Reply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class ExtraBook(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.props = Path(self.tmp.name) / "oddspapi-props"
        self.out = Path(self.tmp.name) / "oddspapi-extra"
        (self.props / "fixtures").mkdir(parents=True)
        bf.write_gz(self.props / "lists" / "markets-10.json.gz", {"body": CAT})
        for n, batch in enumerate(xb.BATCHES):
            with (self.props / "fixtures" / f"{batch}.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["fixtureId", "league", "startTime", "trueStartTime", "status"])
                for d in range(1, 8 if n == 0 else 2):
                    w.writerow([f"id{n}{d}", "serie-a", f"2026-09-0{d}T15:00:00Z", "", "pulled"])
        self.asked, self.priced, self.refuse = [], True, False

    def web(self, url, params=None, **_):
        self.asked.append((url.rsplit("/", 1)[1], params.get("fixtureId"), params.get("bookmakers")))
        if url.endswith("/bookmakers"):
            return Reply(200, [{"slug": "williamhill"}, {"slug": "williamhill.it"}, {"slug": "snai.it"}])
        if self.refuse:
            return Reply(403, {})
        day = params["fixtureId"][-1]
        people = {"77": [rec(f"2026-08-3{0}T10:00:00Z", 2.0, False), rec("2026-08-31T15:00:00Z", 2.1),
                         rec(f"2026-09-0{day}T15:05:00Z", 9.0)]} if self.priced else {}
        return Reply(200, {"fixtureId": params["fixtureId"], "bookmakers": {"williamhill": {"markets": {
            "1": {"outcomes": {"11": {"players": people}}}, "9": {"outcomes": {"91": {"players": people}}}}}}})

    def run_main(self, mode, book="williamhill"):
        with mock.patch.dict(os.environ, {"ODDSPAPI_API_KEY": KEY}), mock.patch.object(bf.requests, "get", self.web), \
                mock.patch.object(bf.time, "sleep"), mock.patch("builtins.print") as shown:
            try:
                xb.main(["--props", str(self.props), "--out", str(self.out), "--book", book, "--mode", mode])
                code = None
            except SystemExit as stop:
                code = str(stop.code)
        self.assertNotIn(KEY, f"{shown.mock_calls} {code}")
        return code

    def test_check_then_full(self):
        self.assertIsNone(self.run_main("check"))
        report = json.loads((self.out / "williamhill" / "check.json").read_text())
        self.assertEqual(report["with_player_prices"], 5)
        self.assertEqual(list(report["summary"]), ["players-shots (result)"])
        self.assertEqual(report["matches"][0]["markets"]["players-shots (result)"],
                         {"players": 1, "records": 2, "first_active_hours_before": 24.0})
        self.assertEqual({a[2] for a in self.asked if a[0] == "historical-odds"}, {"williamhill"})
        before = len(self.asked)
        self.assertIsNone(self.run_main("full"))
        self.assertEqual(len(self.asked) - before, 9 - 5)
        progress = json.loads((self.out / "williamhill" / "progress.json").read_text())
        self.assertEqual({k: v["pending"] for k, v in progress["batches"].items()}, dict.fromkeys(xb.BATCHES, 0))
        import oddspapi_backfill_notify as note
        self.assertIn("7/7", note.line(progress))
        self.assertEqual(list(self.props.glob("raw/**/*.gz")), [])

    def test_full_needs_a_check_with_prices(self):
        self.assertIn("refused", self.run_main("full"))
        self.priced = False
        self.assertIsNone(self.run_main("check"))
        self.assertIn("refused", self.run_main("full"))

    def test_a_book_outside_the_plan_stops_and_says_so(self):
        self.refuse = True
        self.assertIn("HTTP 403", self.run_main("check"))

    def test_matches_that_keep_failing_end_the_run(self):
        self.assertIsNone(self.run_main("check"))
        with mock.patch.object(bf.Client, "get", return_value=("bad_json", None)):
            self.assertIn("keep failing", self.run_main("full"))

    def test_names(self):
        rows = [{"slug": "williamhill"}, {"slug": "williamhill.it"}, {"slug": "snai.it"}, {"slug": "sisal.it"}]
        self.assertEqual(xb.slug_for("williamhill", rows), "williamhill")
        self.assertEqual(xb.slug_for("william-hill", rows), "williamhill")
        self.assertEqual(xb.slug_for("sisal", rows), "sisal.it")
        for bad in ("betway", "i"):
            with self.assertRaises(bf.Stop):
                xb.slug_for(bad, rows)
        self.assertIn("not accepted", self.run_main("check", "../x"))

    def test_runs_as_a_script_without_a_key(self):
        done = subprocess.run([sys.executable, str(HERE / "oddspapi_extra_book.py"), "--props", "a", "--out", "b", "--book", "snai.it",
                               "--mode", "check"], capture_output=True, text=True, env={**os.environ, "ODDSPAPI_API_KEY": ""})
        self.assertEqual(done.returncode, 1)
        self.assertIn("Missing configuration", done.stderr)


if __name__ == "__main__":
    unittest.main()
