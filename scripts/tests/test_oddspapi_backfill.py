import gzip
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import oddspapi_backfill as bf

KEY = "secret-key-123"


def tennis_row(fid, tour="ATP Paris, France", cat="ATP", p1="Sinner, Jannik", p2="Alcaraz, Carlos", start="2026-11-01T13:00:00.000Z",
               true_start="2026-11-01T13:20:00.000Z", status=2, ext=None):
    return {"fixtureId": fid, "sportId": 12, "tournamentId": 99, "tournamentName": tour, "categoryName": cat,
            "categorySlug": cat.lower(), "participant1Id": 1, "participant1Name": p1, "participant2Id": 2,
            "participant2Name": p2, "startTime": start, "trueStartTime": true_start, "statusId": status,
            "externalProviders": ext or {"pinnacleId": 1601234567, "sofascoreId": 555}}


class Windows(unittest.TestCase):
    def test_windows_cover_every_day_and_stay_under_ten_days(self):
        wins = bf.tennis_windows(date(2026, 1, 1), date(2026, 3, 1))
        self.assertEqual(wins[0][0], date(2026, 1, 1))
        self.assertEqual(wins[-1][1], date(2026, 3, 1))
        for (a, b), (c, _) in zip(wins, wins[1:]):
            self.assertEqual(b, c)
        self.assertTrue(all(0 < (b - a).days <= 9 for a, b in wins))


class Classify(unittest.TestCase):
    def test_main_tour_challenger_and_the_rest(self):
        self.assertEqual(bf.tennis_class(tennis_row("a")), "atp")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="Australian Open", cat="ATP")), "atp")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="ATP Challenger Amersfoort, Netherlands", cat="Challenger")), "challenger")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="WTA Wuhan", cat="WTA")), "wta")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="Australian Open Women", cat="Grand Slam")), "other")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="ITF M25 Antalya", cat="ITF Men")), "other")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="Davis Cup", cat="Davis Cup")), "other")

    def test_womens_singles_by_the_providers_own_category(self):
        for tour, cat, want in (("Wimbledon Women Singles", "WTA", "wta"), ("WTA 125K Canberra, Australia Women Singles", "WTA 125K", "wta-125"),
                                ("Juniors Wimbledon, London, GB Women Singles", "Juniors", "other"), ("Simulated Women Singles", "Simulated Reality Women", "other"),
                                ("Monastir", "ITF Women", "other"), ("Wimbledon Women Doubles", "WTA", "other"), ("Wimbledon Mixed Doubles", "WTA", "other")):
            self.assertEqual(bf.tennis_class({**tennis_row("a", tour=tour, cat=cat), "categorySlug": cat.lower().replace(" ", "-")}), want, tour)

    def test_doubles_are_never_pulled(self):
        self.assertEqual(bf.tennis_class(tennis_row("a", p1="Bolelli / Vavassori")), "other")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="ATP Paris, France, Doubles")), "other")

    def test_slam_with_unclear_category_is_held_not_guessed(self):
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="Wimbledon", cat="Grand Slam")), "held")
        self.assertEqual(bf.tennis_class(tennis_row("a", tour="Wimbledon Men Singles", cat="Grand Slam")), "atp")

    def test_unfinished_fixtures_are_left_out(self):
        self.assertEqual(bf.tennis_class(tennis_row("a", status=3)), "other")


class Cutoff(unittest.TestCase):
    RAW = {"fixtureId": "x", "bookmakers": {"pinnacle": {"markets": {"10": {"outcomes": {"101": {"players": {"0": [
        {"createdAt": "2026-11-01T10:00:00.000Z", "price": 2.0, "limit": 500, "active": True, "exchangeMeta": None},
        {"createdAt": "2026-11-01T13:19:59.000Z", "price": 1.9, "limit": 800, "active": True, "exchangeMeta": None},
        {"createdAt": "2026-11-01T13:25:00.000Z", "price": 1.5, "limit": 100, "active": True, "exchangeMeta": None}]}}}},
        "20": {"outcomes": {"201": {"players": {"0": [{"createdAt": "2026-11-01T11:00:00.000Z", "price": 1.8}]}}}}}}}}

    def test_in_play_records_are_dropped_and_counted(self):
        kept, stats = bf.trim(self.RAW, "2026-11-01T13:20:00.000Z", None)
        quotes = kept["bookmakers"]["pinnacle"]["markets"]["10"]["outcomes"]["101"]["players"]["0"]
        self.assertEqual([q["price"] for q in quotes], [2.0, 1.9])
        self.assertEqual(stats["pinnacle"], {"kept": 3, "in_play_dropped": 1})

    def test_market_scope_keeps_only_listed_ids(self):
        kept, _ = bf.trim(self.RAW, "2026-11-01T13:20:00.000Z", {"20"})
        self.assertEqual(list(kept["bookmakers"]["pinnacle"]["markets"]), ["20"])

    def test_no_true_start_keeps_everything(self):
        kept, stats = bf.trim(self.RAW, None, None)
        self.assertEqual(stats["pinnacle"]["in_play_dropped"], 0)
        self.assertEqual(stats["pinnacle"]["kept"], 4)

    def test_football_scope_from_catalogue(self):
        cat = [{"marketId": 1, "marketType": "totals-corners"}, {"marketId": 2, "marketType": "1x2"},
               {"marketId": 3, "marketType": "teamtotals-shots-team1"}, {"marketId": 4, "marketType": "totals-bookings"},
               {"marketId": 5, "marketType": "playertotals-shots", "playerProp": True}, {"marketId": 6, "marketType": "totals"},
               {"marketId": 7, "marketType": "spreads"}, {"marketId": 8, "marketType": "bothteamsscore"}]
        self.assertEqual(bf.football_scope(cat), {"1", "2", "3", "4", "6"})


class Budget(unittest.TestCase):
    def test_left_and_reserve(self):
        acct = {"api_key": KEY, "subscriptions": [{"is_active": True, "sport_ids": [10, 12], "request_limit": 300, "request_count": 156}]}
        self.assertEqual(bf.allowance(acct), 144)
        self.assertTrue(bf.can_spend(144, 10))
        self.assertFalse(bf.can_spend(50, 10))


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class Pulling(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.calls = []
        bf.GAP_HISTORY = bf.GAP_LIST = bf.RETRY_WAIT = 0

    def tearDown(self):
        self.tmp.cleanup()

    def fake_get(self, url, params=None, **kw):
        self.calls.append((url, dict(params or {})))
        if url.endswith("/historical-odds"):
            books = params["bookmakers"].split(",")
            return FakeResponse(200, {"fixtureId": params["fixtureId"], "bookmakers": {
                b: {"markets": {"10": {"outcomes": {"101": {"players": {"0": [
                    {"createdAt": "2026-11-01T10:00:00.000Z", "price": 2.0, "limit": None, "active": True, "exchangeMeta": None}]}}}}}}
                for b in books if b != "sbobet"}})
        return FakeResponse(404, {})

    def test_pull_writes_one_gzip_per_fixture_and_skips_it_next_time(self):
        row = tennis_row("id1")
        with mock.patch.object(bf.requests, "get", side_effect=self.fake_get):
            client = bf.Client(KEY)
            first = bf.pull(client, self.root, "atp", row, bf.TENNIS_BOOKS, None)
            again = bf.pull(client, self.root, "atp", row, bf.TENNIS_BOOKS, None)
        path = self.root / "raw" / "atp" / "2026-11" / "id1.json.gz"
        self.assertTrue(path.exists())
        self.assertEqual(first["status"], "pulled")
        self.assertEqual(again["status"], "already")
        saved = json.loads(gzip.decompress(path.read_bytes()))
        self.assertEqual(sorted(saved["bookmakers"]), ["bet365", "pinnacle", "sisal.it", "snai.it"])
        self.assertEqual(saved["books_requested"], ["pinnacle", "sbobet", "bet365", "sisal.it", "snai.it"])
        self.assertEqual(len([c for c in self.calls if c[0].endswith("/historical-odds")]), 2)
        self.assertTrue(all(len(c[1]["bookmakers"].split(",")) <= 3 for c in self.calls))

    def test_a_failed_call_writes_nothing_and_is_recorded(self):
        row = tennis_row("id2")
        with mock.patch.object(bf.requests, "get", return_value=FakeResponse(500, {})):
            out = bf.pull(bf.Client(KEY), self.root, "atp", row, bf.TENNIS_BOOKS, None)
        self.assertEqual(out["status"], "failed")
        self.assertFalse(list(self.root.rglob("*.json.gz")))

    def test_auth_refusal_stops_the_run(self):
        with mock.patch.object(bf.requests, "get", return_value=FakeResponse(403, {})):
            with self.assertRaises(bf.Stop):
                bf.pull(bf.Client(KEY), self.root, "atp", tennis_row("id3"), bf.TENNIS_BOOKS, None)

    def test_key_never_reaches_files_or_messages(self):
        def boom(url, params=None, **kw):
            raise bf.requests.ConnectionError(f"failed {url}?apiKey={params['apiKey']}")
        with mock.patch.object(bf.requests, "get", side_effect=boom):
            out = bf.pull(bf.Client(KEY), self.root, "atp", tennis_row("id4"), bf.TENNIS_BOOKS, None)
        self.assertNotIn(KEY, json.dumps(out))
        for p in self.root.rglob("*"):
            if p.is_file():
                self.assertNotIn(KEY.encode(), p.read_bytes())


class Queue(unittest.TestCase):
    def test_newest_first_and_dedup(self):
        rows = [tennis_row("a", start="2026-01-05T10:00:00Z"), tennis_row("b", start="2026-11-05T10:00:00Z"),
                tennis_row("a", start="2026-01-05T10:00:00Z")]
        self.assertEqual([r["fixtureId"] for r in bf.order(rows)], ["b", "a"])



class Catalogues(unittest.TestCase):
    def test_both_market_catalogues_are_read_so_tennis_ids_can_be_named(self):
        asked = []

        class FakeLists:
            def catalogue(self, sport):
                asked.append(sport)
                return [{"marketId": 1010, "marketType": "corners"}] if sport == bf.FOOTBALL_SPORT else []

        scope = bf.read_catalogues(FakeLists())
        self.assertEqual(sorted(asked), sorted([bf.FOOTBALL_SPORT, bf.TENNIS_SPORT]))
        self.assertEqual(scope, bf.football_scope([{"marketId": 1010, "marketType": "corners"}]))

if __name__ == "__main__":
    unittest.main()


class SavedLists(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        bf.GAP_HISTORY = bf.GAP_LIST = bf.RETRY_WAIT = 0

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_saved_list_is_never_read_again_and_the_reserve_is_kept(self):
        calls = []

        def fake(url, params=None, **kw):
            calls.append(url)
            return FakeResponse(200, [tennis_row("z")])
        with mock.patch.object(bf.requests, "get", side_effect=fake):
            lists = bf.Lists(bf.Client(KEY), self.root, left=60)
            self.assertIsNotNone(lists.fetch("tennis/a.json.gz", "/fixtures", sportId=12))
            self.assertIsNotNone(lists.fetch("tennis/a.json.gz", "/fixtures", sportId=12))
            self.assertEqual(len(calls), 1)
            low = bf.Lists(bf.Client(KEY), self.root, left=bf.KEEP + 1)
            self.assertIsNone(low.fetch("tennis/b.json.gz", "/fixtures", sportId=12))
            self.assertEqual(len(calls), 1)

    def test_queue_splits_main_tour_and_challenger(self):
        rows = [tennis_row("a"), tennis_row("b", tour="ATP Challenger Lyon", cat="Challenger"), tennis_row("c", tour="WTA Rome", cat="WTA")]

        class FakeLists:
            def tennis(self, today):
                return rows, 0

            def football(self, today):
                return {}, {"serie-a": "tournament id not listed"}
        queue, held, health = bf.build_queue(FakeLists(), date(2026, 12, 16))
        self.assertEqual([r["fixtureId"] for _, r in queue["atp"]], ["a"])
        self.assertEqual([r["fixtureId"] for _, r in queue["challenger"]], ["b"])
        self.assertEqual([r["fixtureId"] for _, r in queue["wta"]], ["c"])
        self.assertEqual(bf.BATCHES[-2:], ("wta", "wta-125"))
        self.assertEqual(health["football_leagues_held"], {"serie-a": "tournament id not listed"})


class FailedLists(unittest.TestCase):
    def test_a_refused_list_is_asked_at_most_twice_across_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bf.GAP_LIST = bf.RETRY_WAIT = 0
            calls = []

            def fake(url, params=None, **kw):
                calls.append(url)
                return FakeResponse(404, {})
            with mock.patch.object(bf.requests, "get", side_effect=fake):
                for _ in range(4):
                    self.assertIsNone(bf.Lists(bf.Client(KEY), Path(tmp), left=100).fetch("x.json.gz", "/fixtures"))
            self.assertEqual(len(calls), 2)


class NoHistoryForAGroup(unittest.TestCase):
    """A 404 on one book group means none of those books priced the match: keep the other books' prices."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        bf.GAP_HISTORY = bf.GAP_LIST = bf.RETRY_WAIT = 0

    def tearDown(self):
        self.tmp.cleanup()

    def test_404_group_is_saved_as_empty_and_other_books_kept(self):
        def fake(url, params=None, **kw):
            if "sisal.it" in params["bookmakers"]:
                return FakeResponse(404, {})
            return FakeResponse(200, {"bookmakers": {"pinnacle": {"markets": {"10": {"outcomes": {"101": {"players": {"0": [
                {"createdAt": "2026-11-01T10:00:00.000Z", "price": 2.0, "active": True}]}}}}}}}})
        with mock.patch.object(bf.requests, "get", side_effect=fake):
            out = bf.pull(bf.Client(KEY), self.root, "atp", tennis_row("n1"), bf.TENNIS_BOOKS, None)
        self.assertEqual(out["status"], "pulled")
        saved = json.loads(gzip.decompress((self.root / "raw/atp/2026-11/n1.json.gz").read_bytes()))
        self.assertEqual(list(saved["bookmakers"]), ["pinnacle"])
        self.assertEqual(saved["no_history_groups"], [["sisal.it", "snai.it"]])

    def test_earlier_404_failures_are_tried_again(self):
        self.assertTrue(bf.retry_allowed({"status": "failed", "attempts": 3, "http": "404"}))
        self.assertFalse(bf.retry_allowed({"status": "failed", "attempts": 3, "http": "500"}))
        self.assertTrue(bf.retry_allowed({"status": "failed", "attempts": 1, "http": "500"}))
        self.assertTrue(bf.retry_allowed({}))
