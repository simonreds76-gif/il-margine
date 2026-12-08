import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddsdirect_capture as capture

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)   # a Saturday, 15:00


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def taken(moment, slot, keys=("match_result", "total_corners", "total_shots")):
    return {"at": capture.stamp(moment), "slot": slot, "prices": 10, "keys": list(keys)}


PRICES = [
    {"market": "Corners", "market_key": "total_corners", "period": "ft", "team": None, "name": "Over", "line": 9.0, "player": None, "odds": 1.8, "suspended": False},
    {"market": "Fulham Total Shots", "market_key": "total_shots", "period": "ft", "team": "home", "name": "Over", "line": 13.5, "player": None, "odds": 1.9, "suspended": False},
    {"market": "Player Shots", "market_key": "player_shots", "period": "ft", "team": "home", "name": "Raul Jimenez", "line": 2.0, "player": {"name": "Raul Jimenez"}, "odds": 2.1, "suspended": False},
    {"market": "Full Time Result", "market_key": "match_result", "period": "ft", "team": None, "name": "Fulham", "line": None, "player": None, "odds": 2.3, "suspended": False},
]


class Feed:
    """A stand-in for the provider: scripted answers, and a record of what was asked."""

    def __init__(self, left=30, fixtures=None, refuse_at=None, retry_after=None):
        self.left, self.asked, self.refuse_at, self.retry_after = left, [], refuse_at, retry_after
        self.fixtures = fixtures if fixtures is not None else [
            {"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"},
            {"fixture_id": 502, "name": "Leeds v Everton", "kickoff": "2026-12-30T15:00:00Z", "status": "scheduled"},
            {"fixture_id": 503, "name": "Arsenal v Spurs", "kickoff": "2026-12-06T15:00:00Z", "status": "finished"}]

    def __call__(self, path, **params):
        self.asked.append((path, params))
        if self.refuse_at is not None and len(self.asked) >= self.refuse_at:
            return 429, {"error": "rate limit"}, {"remaining": 0, "limit": 30, "retry_after": self.retry_after}
        self.left -= 1
        head = {"remaining": self.left, "limit": 30, "retry_after": None}
        if path == "/football/competitions":
            return 200, {"data": [{"id": 11, "name": "England Premier League", "fixtures": 60},
                                  {"id": 12, "name": "England Northern Premier League", "fixtures": 41},
                                  {"id": 13, "name": "Uganda Premier League", "fixtures": 31}]}, head
        if path == "/football/fixtures":
            return 200, {"data": self.fixtures, "meta": {}}, head
        if params.get("cursor") == "page2":
            return 200, {"data": PRICES[2:], "meta": {}}, head
        return 200, {"data": PRICES[:2], "meta": {"next_cursor": "page2"}}, head


def run(feed, out, now, **limits):
    return capture.run(feed, Path(out), lambda: now, **limits)


class Slots(unittest.TestCase):
    def test_one_save_a_day_earlier_in_the_week_from_six_in_the_morning(self):
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(4, 12)))          # more than seven days ahead
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(8, 5, 30)))       # too early in the day
        self.assertEqual(capture.slot_due(KICKOFF, [], at(8, 6, 15)), "early")
        self.assertIsNone(capture.slot_due(KICKOFF, [taken(at(8, 6, 15), "early")], at(8, 18)))
        self.assertEqual(capture.slot_due(KICKOFF, [taken(at(8, 6, 15), "early")], at(9, 6, 15)), "early")

    def test_opening_save_from_the_evening_before_and_a_morning_one_only_if_the_count_markets_were_missing(self):
        self.assertEqual(capture.slot_due(KICKOFF, [taken(at(11, 6, 10), "early")], at(11, 19, 39)), "open")
        self.assertIsNone(capture.slot_due(KICKOFF, [taken(at(11, 19, 39), "open")], at(12, 9, 40)))
        thin = taken(at(11, 19, 39), "open", keys=("match_result", "player_shots"))
        self.assertIsNone(capture.slot_due(KICKOFF, [thin], at(12, 9, 10)))
        self.assertEqual(capture.slot_due(KICKOFF, [thin], at(12, 9, 40)), "morning")
        self.assertIsNone(capture.slot_due(KICKOFF, [thin, taken(at(12, 9, 40), "morning")], at(12, 11, 40)))
        self.assertEqual(capture.slot_due(KICKOFF, [], at(12, 11, 40)), "open")   # the evening was missed: still owed

    def test_opening_saves_wait_for_the_hours_when_a_model_scan_will_still_find_them_fresh(self):
        # The model scans run from about 09:54 to 21:54 UTC and take no price older than three hours.
        self.assertEqual(capture.slot_due(KICKOFF, [], at(11, 21, 54)), "open")
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(11, 22, 9)))
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(12, 3, 9)))
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(12, 6, 39)))
        self.assertEqual(capture.slot_due(KICKOFF, [], at(12, 6, 54)), "open")
        night = datetime(2026, 12, 12, 2, 0, tzinfo=UTC)                          # a kick-off in the night still gets its last saves
        self.assertEqual(capture.slot_due(night, [], night - timedelta(minutes=66)), "lineups")
        self.assertEqual(capture.slot_due(night, [], night - timedelta(minutes=6)), "final")

    def test_line_ups_and_last_minutes_saves_and_nothing_once_the_match_is_about_to_start(self):
        done = [taken(at(11, 19, 39), "open")]
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 13, 35)))
        self.assertEqual(capture.slot_due(KICKOFF, done, at(12, 13, 54)), "lineups")
        done.append(taken(at(12, 13, 54), "lineups"))
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 14, 9)))
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 14, 24)))
        self.assertEqual(capture.slot_due(KICKOFF, done, at(12, 14, 54)), "final")
        self.assertIsNone(capture.slot_due(KICKOFF, done + [taken(at(12, 14, 54), "final")], at(12, 14, 56)))
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 14, 59)))    # inside two minutes: could be in play
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 15, 9)))


class Run(unittest.TestCase):
    def test_first_run_lists_the_exact_competitions_and_saves_the_whole_answer_with_its_time(self):
        with tempfile.TemporaryDirectory() as out:
            now = at(8, 6, 39)
            feed = Feed()
            report = run(feed, out, now)
            self.assertEqual([path for path, _ in feed.asked], ["/football/competitions", "/football/fixtures",
                                                                "/football/fixtures/501/odds", "/football/fixtures/501/odds"])
            self.assertEqual(feed.asked[1][1], {"competition_id": 11, "limit": 100})      # the look-alike leagues are not asked for
            files = sorted(Path(out).glob("captures/*/*/*/*.json.gz"))
            self.assertEqual([str(f.relative_to(out)) for f in files], ["captures/epl/2026-12-12/501/20261208T063900Z.json.gz"])
            saved = json.loads(gzip.decompress(files[0].read_bytes()))
            self.assertEqual(saved["captured_at"], "2026-12-08T06:39:00Z")
            self.assertEqual(saved["slot"], "early")
            self.assertEqual(saved["rows"], PRICES)                                       # both pages, players included
            self.assertEqual(saved["fixture"]["home"], "Fulham")
            self.assertEqual(saved["fixture"]["away"], "Brentford")
            self.assertEqual(report["requests"], 4)
            self.assertEqual(report["saved"], 1)
            self.assertEqual(report["prices"], 4)
            self.assertEqual(report["market_keys"], ["match_result", "player_shots", "total_corners", "total_shots"])
            self.assertEqual(report["stopped"], "finished")
            self.assertNotIn("Raul", json.dumps(report))                                  # totals and market types only

    def test_the_shared_counts_file_holds_no_player_prices(self):
        with tempfile.TemporaryDirectory() as out:
            run(Feed(), out, at(8, 6, 39))
            counts = json.loads((Path(out) / "state" / "counts.json").read_text())
            self.assertEqual(len(counts["fixtures"]), 1)
            entry = counts["fixtures"][0]
            self.assertEqual((entry["competition"], entry["home"], entry["away"], entry["kickoff"], entry["captured_at"]),
                             ("England Premier League", "Fulham", "Brentford", "2026-12-12T15:00:00Z", "2026-12-08T06:39:00Z"))
            self.assertEqual([row["market_key"] for row in entry["rows"]], ["total_corners", "total_shots"])
            self.assertNotIn("Raul", (Path(out) / "state" / "counts.json").read_text())

    def test_a_second_run_the_same_day_asks_for_nothing(self):
        with tempfile.TemporaryDirectory() as out:
            run(Feed(), out, at(8, 6, 39))
            feed = Feed()
            report = run(feed, out, at(8, 9, 39))
            self.assertEqual(feed.asked, [])
            self.assertEqual(report["requests"], 0)
            self.assertEqual(report["spent_today"], 4)
            self.assertEqual(report["spent_month"], 4)

    def test_it_stops_when_the_allowance_is_low_and_takes_the_rest_next_time(self):
        with tempfile.TemporaryDirectory() as out:
            feed = Feed(left=3)                      # competitions, fixtures, then one page leaves 0
            report = run(feed, out, at(11, 19, 39), reserve=1)
            self.assertEqual(report["stopped"], "allowance")
            self.assertEqual(report["requests"], 2)
            self.assertEqual(report["allowance_left"], 1)
            self.assertEqual(report["saved"], 0)
            report = run(Feed(), out, at(11, 19, 54))
            self.assertEqual(report["saved"], 1)     # the lists were kept, only the prices are asked for
            self.assertEqual(report["requests"], 2)

    def test_a_refusal_is_remembered_until_the_time_the_provider_names(self):
        with tempfile.TemporaryDirectory() as out:
            report = run(Feed(refuse_at=1, retry_after=3600), out, at(8, 6, 39))
            self.assertEqual(report["stopped"], "refused: allowance used up")
            self.assertEqual(report["retry_after"], 3600)
            self.assertEqual(report["blocked_until"], "2026-12-08T07:39:00Z")
            feed = Feed()
            report = run(feed, out, at(8, 7, 24))
            self.assertEqual(feed.asked, [])
            self.assertEqual(report["stopped"], "waiting for the allowance")
            self.assertEqual(run(Feed(), out, at(8, 7, 54))["saved"], 1)

    def test_daily_and_monthly_budgets_are_hard(self):
        with tempfile.TemporaryDirectory() as out:
            report = run(Feed(), out, at(8, 6, 39), daily_budget=3)
            self.assertEqual((report["stopped"], report["requests"], report["saved"]), ("daily budget", 3, 0))   # half an answer is not saved
            feed = Feed()
            self.assertEqual(run(feed, out, at(8, 9, 39), daily_budget=3)["stopped"], "daily budget")
            self.assertEqual(feed.asked, [])
            report = run(Feed(), out, at(9, 6, 39), daily_budget=50, monthly_budget=4)
            self.assertEqual((report["stopped"], report["requests"]), ("monthly budget", 1))

    def test_line_ups_and_last_minutes_come_before_everything_else(self):
        with tempfile.TemporaryDirectory() as out:
            fixtures = [{"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"},
                        {"fixture_id": 504, "name": "Leeds v Everton", "kickoff": "2026-12-13T14:00:00Z", "status": "unknown"}]
            run(Feed(fixtures=fixtures), out, at(11, 19, 39))                # the first its opening save, the second its daily one
            feed = Feed(fixtures=fixtures)
            report = run(feed, out, at(12, 13, 54), max_requests=2)
            self.assertEqual([path for path, _ in feed.asked], ["/football/fixtures/501/odds"] * 2)
            self.assertEqual(report["slots"], {"lineups": 1})
            self.assertEqual(report["stopped"], "cap")                       # the other match's daily save waits for a later run

    def test_daily_saves_leave_part_of_the_allowance_for_match_day_saves(self):
        with tempfile.TemporaryDirectory() as out:
            fixtures = [{"fixture_id": 500 + n, "name": f"Home{n} v Away{n}", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"} for n in range(4)]
            report = run(Feed(left=18, fixtures=fixtures), out, at(8, 6, 39), early_floor=12)
            # competitions and the list leave 16; each match takes two pages: two matches leave 12, and the daily saves stop there
            self.assertEqual((report["saved"], report["allowance_left"], report["stopped"]), (2, 12, "allowance kept for match-day saves"))
            report = run(Feed(left=13, fixtures=fixtures), out, at(11, 19, 39), early_floor=12)
            self.assertEqual((report["saved"], report["slots"]), (4, {"open": 4}))      # match-day saves use it all

    def test_a_competition_that_is_not_listed_is_looked_for_again_a_day_later_not_every_run(self):
        class Bare(Feed):
            def __call__(self, path, **params):
                self.asked.append((path, params))
                return 200, {"data": [{"id": 13, "name": "Uganda Premier League"}]}, {"remaining": 20, "limit": 30, "retry_after": None}
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(run(Bare(), out, at(8, 6, 39))["requests"], 1)
            self.assertEqual(run(Bare(), out, at(8, 6, 54))["requests"], 0)
            self.assertEqual(run(Bare(), out, at(9, 6, 54))["requests"], 1)

    def test_a_list_that_is_not_found_ends_the_run_without_a_crash(self):
        class NoList(Feed):
            def __call__(self, path, **params):
                if path == "/football/fixtures":
                    self.asked.append((path, params))
                    return 404, None, {"remaining": 20, "limit": 30, "retry_after": None}
                return super().__call__(path, **params)
        with tempfile.TemporaryDirectory() as out:
            report = run(NoList(), out, at(8, 6, 39))
            self.assertEqual((report["requests"], report["stopped"]), (2, "a page was not found"))
            self.assertEqual(report["spent_today"], 2)

    def test_a_match_with_no_prices_page_is_noted_and_not_asked_again_in_that_slot(self):
        class Gone(Feed):
            def __call__(self, path, **params):
                if path.endswith("/odds"):
                    self.asked.append((path, params))
                    return 404, {"error": "not found"}, {"remaining": 20, "limit": 30, "retry_after": None}
                return super().__call__(path, **params)
        with tempfile.TemporaryDirectory() as out:
            report = run(Gone(), out, at(8, 6, 39))
            self.assertEqual((report["saved"], report["missed"], report["stopped"]), (0, 1, "finished"))
            feed = Gone()
            run(feed, out, at(8, 7, 39))
            self.assertEqual(feed.asked, [])


class Parts(unittest.TestCase):
    def test_team_names_come_from_the_fixture_fields_or_its_name(self):
        self.assertEqual(capture.sides({"name": "Viking FK v Feyenoord"}), ("Viking FK", "Feyenoord"))
        self.assertEqual(capture.sides({"name": "x", "home": {"name": "Lazio"}, "away": "Roma"}), ("Lazio", "Roma"))
        self.assertEqual(capture.sides({"name": "Unreadable"}), ("", ""))

    def test_wait_time_is_read_as_seconds_or_a_date(self):
        now = at(8, 6, 0)
        self.assertEqual(capture.wait_seconds("120", now), 120)
        self.assertEqual(capture.wait_seconds("Tue, 08 Dec 2026 07:00:00 GMT", now), 3600)
        self.assertIsNone(capture.wait_seconds("", now))
        self.assertIsNone(capture.wait_seconds("soon", now))


if __name__ == "__main__":
    unittest.main()
