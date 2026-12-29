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
        "outcomes": [{"outcomeId": 91, "outcomeName": "1+"}]},
       {"marketId": 8, "marketType": "players-offsides", "playerProp": True, "period": "result", "handicap": 0,
        "outcomes": [{"outcomeId": 81, "outcomeName": "1+"}]},
       {"marketId": 7, "marketType": "totals-goals", "playerProp": False, "period": "result", "handicap": 2.5,
        "outcomes": [{"outcomeId": 71, "outcomeName": "over"}]}]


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
        self.asked, self.priced, self.refuse, self.left, self.said = [], True, False, 4946, []

    def web(self, url, params=None, **_):
        self.asked.append((url.rsplit("/", 1)[1], params.get("fixtureId"), params.get("bookmakers")))
        if url.endswith("/bookmakers"):
            return Reply(200, [{"slug": "williamhill"}, {"slug": "williamhill.it"}, {"slug": "snai.it"}])
        if self.refuse:
            return Reply(403, {})
        if url.endswith("/account"):
            return Reply(200, {"subscriptions": [{"is_active": True, "sport_ids": [bf.FOOTBALL_SPORT], "request_limit": 5000, "request_count": 5000 - self.left}]})
        if url.endswith("/fixtures"):
            if params["from"] == xb.SEASON:
                if params["tournamentId"] not in (18, 53):
                    return Reply(404, {})
                n = params["tournamentId"]
                return Reply(200, [{"statusId": 2, "tournamentId": n, "startTime": "2026-09-01T15:00:00Z", "fixtureId": f"new{n}"},
                                   {"statusId": 1, "tournamentId": n, "startTime": "2026-12-30T15:00:00Z", "fixtureId": f"later{n}"}])
            self.assertEqual(params["from"], "2026-12-22T00:00:00Z")
            if params["tournamentId"] != bf.FOOTBALL_LEAGUES["premier-league"][0]:
                return Reply(404, {})
            row = {"statusId": 2, "tournamentId": params["tournamentId"], "startTime": "2026-12-26T12:30:00Z"}
            return Reply(200, [dict(row, fixtureId="new1"), dict(row, fixtureId="new2", startTime="2026-12-26T15:00:00Z"),
                               dict(row, fixtureId="live", statusId=1), dict(row, fixtureId="old", startTime="2026-12-21T20:00:00Z")])
        day = params["fixtureId"][-1]
        if params["fixtureId"].startswith("new"):
            day = "9"
        people = {"77": [rec(f"2026-08-3{0}T10:00:00Z", 2.0, False), rec("2026-08-31T15:00:00Z", 2.1),
                         rec(f"2026-09-0{day}T15:05:00Z", 9.0)]} if self.priced else {}
        return Reply(200, {"fixtureId": params["fixtureId"], "bookmakers": {"williamhill": {"markets": {
            "1": {"outcomes": {"11": {"players": people}}}, "9": {"outcomes": {"91": {"players": people}}},
            "8": {"outcomes": {"81": {"players": people}}}, "7": {"outcomes": {"71": {"players": people}}}}}}})

    def run_main(self, mode, book="williamhill", what="main"):
        with mock.patch.object(xb.note, "send", lambda t, c, text: self.said.append(text) or True), mock.patch.dict(os.environ, {"ODDSPAPI_API_KEY": KEY, "OPS_ALERT_TELEGRAM_BOT_TOKEN": "t", "OPS_ALERT_TELEGRAM_CHAT_ID": "c"}), mock.patch.object(bf.requests, "get", self.web), \
                mock.patch.object(bf.time, "sleep"), mock.patch("builtins.print") as shown:
            try:
                xb.main(["--props", str(self.props), "--out", str(self.out), "--book", book, "--mode", mode, "--set", what])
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

    def test_scorer_cards_and_assists_go_to_their_own_folder(self):
        self.assertIsNone(self.run_main("check"))
        self.assertIsNone(self.run_main("auto", what="more"))
        root = self.out / "williamhill" / "more"
        self.assertEqual(list(json.loads((root / "check.json").read_text())["summary"]), ["players-goals (result)"])
        self.assertEqual({k: v["pending"] for k, v in json.loads((root / "progress.json").read_text())["batches"].items()}, dict.fromkeys(xb.BATCHES, 0))
        doc = bf.read_gz(next(root.glob("raw/top5-2026-27/*/id01.json.gz")))
        self.assertEqual(list(doc["bookmakers"]["williamhill"]["markets"]), ["9"])
        first = bf.read_gz(next((self.out / "williamhill" / "raw").glob("top5-2026-27/*/id01.json.gz")))
        self.assertEqual(list(first["bookmakers"]["williamhill"]["markets"]), ["1"])
        self.assertEqual(self.said, ["OddsPapi williamhill, 5-match check: 5 of 5 have odds. players-shots 5.",
                                     "OddsPapi williamhill scorer, cards, assists, 5-match check: 5 of 5 have odds. players-goals 5. Full run starts now."])
        asked = len(self.asked)
        self.assertIsNone(self.run_main("auto", what="more"))
        self.assertEqual((len(self.asked), len(self.said)), (asked, 2))

    def test_auto_stops_quietly_when_the_check_finds_nothing(self):
        self.priced = False
        self.assertIsNone(self.run_main("auto", what="more"))
        self.assertIn("0 of 5 have odds. No full run.", self.said[0])
        self.assertFalse((self.out / "williamhill" / "more" / "progress.json").exists())

    def test_top_up_reads_new_matches_once_a_day_and_all_player_markets(self):
        self.assertIsNone(self.run_main("auto", what="topup"))
        root = self.out / "williamhill" / "topup"
        progress = json.loads((root / "progress.json").read_text())
        self.assertEqual(progress["batches"], {"after-22-dec": {"listed": 2, "pulled": 2, "failed": 0, "pending": 0}})
        self.assertEqual(sorted(bf.read_gz(next(root.glob("raw/*/*/new1.json.gz")))["bookmakers"]["williamhill"]["markets"]), ["1", "9"])
        self.assertEqual(sum(a[0] == "fixtures" for a in self.asked), 6)
        self.assertIsNone(self.run_main("auto", what="topup"))
        self.assertEqual(sum(a[0] == "fixtures" for a in self.asked), 6)

    def test_more_leagues_championship_first_in_their_own_folder(self):
        self.assertIsNone(self.run_main("auto", what="leagues"))
        root = self.out / "williamhill" / "leagues"
        progress = json.loads((root / "progress.json").read_text())
        done = {"listed": 1, "pulled": 1, "failed": 0, "pending": 0}
        self.assertEqual(list(progress["batches"].items()), [("championship", done), ("serie-b", done)])
        self.assertEqual(sorted(bf.read_gz(next(root.glob("raw/championship/*/new18.json.gz")))["bookmakers"]["williamhill"]["markets"]), ["1", "9"])
        self.assertEqual(sum(a[0] == "fixtures" for a in self.asked), 5)
        self.assertIsNone(self.run_main("auto", what="leagues"))
        self.assertEqual(sum(a[0] == "fixtures" for a in self.asked), 5)
        self.assertTrue(set(xb.OTHERS) <= set(xb.LABELS))

    def test_a_later_top_up_can_say_done_again(self):
        self.assertIsNone(self.run_main("auto", what="topup"))
        root = self.out / "williamhill" / "topup"
        said = root / "notify.json"
        said.write_text(json.dumps({"done": [xb.NEW], "last_progress": None}))
        self.assertIsNone(self.run_main("auto", what="topup"))
        self.assertEqual(json.loads(said.read_text())["done"], [xb.NEW])
        next(root.glob("raw/*/*/new2.json.gz")).unlink()
        self.assertIsNone(self.run_main("auto", what="topup"))
        self.assertEqual(json.loads(said.read_text())["done"], [])

    def test_top_up_keeps_the_reserve_of_metered_calls(self):
        self.left = bf.KEEP + 3
        self.assertIn("metered calls", self.run_main("auto", what="topup"))
        self.assertEqual(sum(a[0] == "fixtures" for a in self.asked), 0)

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
