import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prop_price_history as history

NOW = datetime(2026, 2, 10, 12, 0, tzinfo=timezone.utc)


class Provider:
    """Stands in for the price provider: two January matches and one February match in one league."""
    def __init__(self, remaining=90):
        self.calls, self.remaining = [], remaining
        self.events = {"2026-01": [{"id": 11, "home": "A", "away": "B", "date": "2026-01-10T15:00:00Z"},
                                   {"id": 12, "home": "C", "away": "D", "date": "2026-01-17T15:00:00Z"}],
                       "2026-02": [{"id": 21, "home": "A", "away": "C", "date": "2026-02-07T15:00:00Z"}]}

    def __call__(self, path, **params):
        self.calls.append((path, dict(params)))
        self.remaining -= 1
        if path == "/historical/events":
            return 200, self.events.get(params["from"][:7], []), self.remaining
        books = params["bookmakers"].split(",")
        return 200, {"id": params["eventId"], "bookmakers": {
            book: [{"name": "Player Shots", "updatedAt": "x", "odds": [{"label": "P", "hdp": 0.5, "over": "1.8"}]}] for book in books}}, self.remaining


def run(provider, folder, books="Paddy Power,Sisal IT", limit=50, reserve=10, now=NOW):
    return history.download(provider, Path(folder), ["epl"], books, start="2026-01", now=now, max_requests=limit, reserve=reserve)


def saved(folder, month):
    with gzip.open(Path(folder) / "epl" / f"{month}.json.gz", "rt", encoding="utf-8") as handle:
        return json.load(handle)


class PriceHistory(unittest.TestCase):
    def test_each_match_is_read_once_and_a_finished_month_is_never_listed_again(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            report = run(provider, folder)
            self.assertEqual((report["requests"], report["matches_saved"]), (5, 3))
            january = saved(folder, "2026-01")
            self.assertEqual(sorted(january["events"]), ["11", "12"])
            self.assertEqual(sorted(january["events"]["11"]["books"]), ["Paddy Power", "Sisal IT"])
            provider.calls.clear()
            again = run(provider, folder)
            self.assertEqual([c[0] for c in provider.calls], ["/historical/events"])
            self.assertEqual(provider.calls[0][1]["from"][:7], "2026-02")
            self.assertEqual(again["matches_saved"], 0)

    def test_the_run_stops_when_the_shared_allowance_runs_low_and_carries_on_next_time(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider(remaining=13)
            report = run(provider, folder, reserve=10)
            self.assertEqual(report["stopped"], "allowance")
            self.assertLessEqual(report["requests"], 3)
            provider.remaining = 90
            run(provider, folder)
            self.assertEqual(len(saved(folder, "2026-01")["events"]["12"]["books"]), 2)
            self.assertEqual(len(saved(folder, "2026-02")["events"]["21"]["books"]), 2)

    def test_a_new_bookmaker_is_added_to_matches_already_saved_without_asking_the_old_ones_again(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            run(provider, folder)
            provider.calls.clear()
            run(provider, folder, books="Paddy Power,Ladbrokes")
            asked = [c[1]["bookmakers"] for c in provider.calls if c[0] == "/historical/odds"]
            self.assertEqual(asked, ["Ladbrokes", "Ladbrokes", "Ladbrokes"])
            self.assertEqual(sorted(saved(folder, "2026-01")["events"]["11"]["books"]), ["Ladbrokes", "Paddy Power", "Sisal IT"])

    def test_the_request_cap_is_respected(self):
        with tempfile.TemporaryDirectory() as folder:
            report = run(Provider(), folder, limit=2)
            self.assertEqual((report["requests"], report["stopped"]), (2, "cap"))

    def test_a_refused_request_stops_the_run_without_losing_what_was_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            original = provider.__call__

            def refusing(path, **params):
                if path == "/historical/odds" and params["eventId"] == 12:
                    provider.calls.append((path, dict(params)))
                    return 403, {"error": "no"}, 50
                return original(path, **params)

            report = history.download(refusing, Path(folder), ["epl"], "Paddy Power,Sisal IT", start="2026-01", now=NOW,
                                      max_requests=50, reserve=10)
            self.assertEqual(report["stopped"], "refused (HTTP 403)")
            self.assertTrue((Path(folder) / "epl" / "2026-02.json.gz").exists() or (Path(folder) / "epl" / "2026-01.json.gz").exists())

    def test_the_days_own_budget_is_never_exceeded_across_runs_and_starts_again_next_day(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            first = history.download(provider, Path(folder), ["epl"], "Paddy Power,Sisal IT", start="2026-01", now=NOW,
                                     max_requests=50, reserve=10, daily_budget=3)
            self.assertEqual((first["requests"], first["stopped"]), (3, "daily budget"))
            second = history.download(provider, Path(folder), ["epl"], "Paddy Power,Sisal IT", start="2026-01", now=NOW,
                                      max_requests=50, reserve=10, daily_budget=3)
            self.assertEqual((second["requests"], second["stopped"]), (0, "daily budget"))
            ledger = json.loads((Path(folder) / "_usage.json").read_text())
            self.assertEqual(ledger["days"]["2026-02-10"], 3)
            self.assertEqual(len(ledger["runs"]), 1)
            tomorrow = NOW.replace(day=11)
            third = history.download(provider, Path(folder), ["epl"], "Paddy Power,Sisal IT", start="2026-01", now=tomorrow,
                                     max_requests=50, reserve=10, daily_budget=3)
            self.assertEqual(third["requests"], 3)


if __name__ == "__main__":
    unittest.main()
