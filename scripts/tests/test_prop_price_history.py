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

    def headers(self):
        return {"x-ratelimit-remaining": str(self.remaining), "x-ratelimit-limit": "100"}

    def __call__(self, path, **params):
        self.calls.append((path, dict(params)))
        self.remaining -= 1
        if path == "/historical/events":
            return 200, self.events.get(params["from"][:7], []), self.headers()
        books = params["bookmakers"].split(",")
        return 200, {"id": params["eventId"], "bookmakers": {
            book: [{"name": "Player Shots", "updatedAt": "x", "odds": [{"label": "P", "hdp": 0.5, "over": "1.8"}]}] for book in books}}, self.headers()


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
            again = run(provider, folder, now=NOW.replace(day=11))
            self.assertEqual([c[0] for c in provider.calls], ["/historical/events"])
            self.assertEqual(provider.calls[0][1]["from"][:7], "2026-02")
            self.assertEqual(again["matches_saved"], 0)

    def test_the_run_stops_when_the_shared_allowance_runs_low_and_carries_on_next_time(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider(remaining=48)
            report = run(provider, folder, reserve=10)
            self.assertEqual(report["stopped"], "allowance")
            self.assertLessEqual(report["requests"], 3)
            provider.remaining = 90
            run(provider, folder, now=NOW.replace(hour=13))
            self.assertEqual(len(saved(folder, "2026-01")["events"]["12"]["books"]), 2)
            self.assertEqual(len(saved(folder, "2026-02")["events"]["21"]["books"]), 2)

    def test_a_new_bookmaker_is_added_to_matches_already_saved_without_asking_the_old_ones_again(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            run(provider, folder)
            provider.calls.clear()
            run(provider, folder, books="Paddy Power,Ladbrokes", now=NOW.replace(hour=13))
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
                    return 403, {"error": "no"}, {"x-ratelimit-remaining": "50"}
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




class MissingMatch(Provider):
    """The provider has no history for match 11 and answers 404 for it."""
    def __call__(self, path, **params):
        if path == "/historical/odds" and params["eventId"] == 11:
            self.calls.append((path, dict(params)))
            self.remaining -= 1
            return 404, {"error": "not found"}, self.headers()
        return super().__call__(path, **params)


class NoHistoryForOneMatch(unittest.TestCase):
    def test_one_match_without_history_is_skipped_and_never_blocks_the_rest(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = MissingMatch()
            report = run(provider, folder)
            self.assertEqual(report["stopped"], "finished")
            self.assertEqual(report["matches_saved"], 2)
            self.assertEqual(report["matches_unavailable"], 1)
            january = saved(folder, "2026-01")
            self.assertEqual(january["events"]["11"]["books"], {})
            self.assertEqual(sorted(january["events"]["11"]["unavailable"]), ["Paddy Power", "Sisal IT"])
            self.assertEqual(sorted(january["events"]["12"]["books"]), ["Paddy Power", "Sisal IT"])
            provider.calls.clear()
            run(provider, folder)
            self.assertNotIn(11, [c[1].get("eventId") for c in provider.calls])

    def test_other_refusals_still_stop_the_run(self):
        class Refusing(Provider):
            def __call__(self, path, **params):
                if path == "/historical/odds":
                    self.calls.append((path, dict(params)))
                    return 429, None, self.headers()
                return super().__call__(path, **params)
        with tempfile.TemporaryDirectory() as folder:
            report = run(Refusing(), folder)
            self.assertEqual(report["stopped"], "refused (HTTP 429)")
            # The run starts with the newest month: its match is left to be asked again next time.
            self.assertEqual(saved(folder, "2026-02")["events"]["21"]["asked"], [])


class RecentMatchWaits(unittest.TestCase):
    def test_a_match_played_in_the_last_36_hours_is_not_asked_yet(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            provider.events["2026-02"].append({"id": 22, "home": "B", "away": "D", "date": "2026-02-09T20:00:00Z"})
            run(provider, folder)
            self.assertNotIn(22, [c[1].get("eventId") for c in provider.calls])
            february = saved(folder, "2026-02")["events"]["22"]
            self.assertEqual((february["asked"], february.get("unavailable")), ([], None))
            provider.calls.clear()
            run(provider, folder, now=datetime(2026, 2, 11, 12, 0, tzinfo=timezone.utc))
            self.assertIn(22, [c[1].get("eventId") for c in provider.calls])


class MissingListing(unittest.TestCase):
    """A league name the provider does not know answers 404 to the match list."""

    class Unknown(Provider):
        def __init__(self, unknown, **kw):
            super().__init__(**kw)
            self.unknown = set(unknown)

        def __call__(self, path, **params):
            if path == "/historical/events" and params["league"] in self.unknown:
                self.calls.append((path, dict(params)))
                self.remaining -= 1
                return 404, {"error": "not found"}, self.headers()
            return super().__call__(path, **params)

    def test_an_unknown_league_name_is_skipped_and_the_next_name_is_tried(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = self.Unknown({"spain-la-liga"})
            report = history.download(provider, Path(folder), ["la-liga"], "Paddy Power", start="2026-02", now=NOW,
                                      max_requests=50, reserve=10)
            self.assertEqual(report["stopped"], "finished")
            self.assertEqual([c[1]["league"] for c in provider.calls if c[0] == "/historical/events"],
                             ["spain-la-liga", "spain-laliga"])
            self.assertEqual(report["matches_saved"], 1)

    def test_a_missing_league_allows_progress_next_hour_and_is_checked_again_next_day(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = self.Unknown({"england-premier-league"})
            report = history.download(provider, Path(folder), ["epl", "serie-a"], "Paddy Power", start="2026-01", now=NOW,
                                      max_requests=50, reserve=10)
            self.assertEqual(report["stopped"], "hourly pacing")
            self.assertEqual(report["listings_missing"], 2)
            later = history.download(provider, Path(folder), ["epl", "serie-a"], "Paddy Power", start="2026-01",
                                     now=NOW.replace(hour=13))
            self.assertEqual(later["stopped"], "finished")
            self.assertEqual(later["listings_missing"], 0)
            self.assertEqual(report["matches_saved"] + later["matches_saved"], 3)
            next_day = history.download(provider, Path(folder), ["epl"], "Paddy Power", start="2026-01",
                                        now=NOW.replace(day=11))
            self.assertEqual(next_day["listings_missing"], 2)
            with gzip.open(Path(folder) / "epl" / "2026-01.json.gz", "rt", encoding="utf-8") as handle:
                self.assertFalse(json.load(handle).get("listed"))     # asked again on the next run


class StopWarning(unittest.TestCase):
    """A run stopped by a refusal prints a warning line, which the ops alerts send to Telegram."""

    def test_a_refusal_gives_a_warning_and_normal_stops_do_not(self):
        self.assertEqual(history.warning_for({"stopped": "refused (HTTP 404)"}),
                         "::warning::Prop price history stopped: refused (HTTP 404). Saved matches are safe.")
        for fine in ("finished", "allowance", "cap", "daily budget"):
            self.assertIsNone(history.warning_for({"stopped": fine}))


class WorkflowBooks(unittest.TestCase):
    """The hourly job reads the current odds-api.io pair: Paddy Power and Ladbrokes (10 Dec 2026)."""

    def test_the_default_books_are_paddy_power_and_ladbrokes(self):
        flow = (Path(__file__).resolve().parents[2] / ".github/workflows/prop-price-history.yml").read_text()
        self.assertIn("inputs.books || 'Paddy Power,Ladbrokes'", flow)

    def test_bundesliga_and_ligue_1_are_filled_before_the_ladbrokes_backfill(self):
        # Each Bundesliga or Ligue 1 match costs one request for both books; the other three leagues only
        # still need Ladbrokes, so the two missing leagues go first (10 Dec 2026).
        flow = (Path(__file__).resolve().parents[2] / ".github/workflows/prop-price-history.yml").read_text()
        order = "bundesliga ligue-1 epl serie-a la-liga"
        self.assertIn(f"inputs.leagues || '{order}'", flow)
        self.assertIn(f"default: '{order}'", flow)


if __name__ == "__main__":
    unittest.main()
