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

    def __init__(self, left=30, fixtures=None, refuse_at=None, retry_after=None, refusal=429):
        self.left, self.asked, self.refuse_at, self.retry_after, self.refusal = left, [], refuse_at, retry_after, refusal
        self.fixtures = fixtures if fixtures is not None else [
            {"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"},
            {"fixture_id": 502, "name": "Leeds v Everton", "kickoff": "2026-12-30T15:00:00Z", "status": "scheduled"},
            {"fixture_id": 503, "name": "Arsenal v Spurs", "kickoff": "2026-12-06T15:00:00Z", "status": "finished"}]

    def __call__(self, path, **params):
        self.asked.append((path, params))
        if self.refuse_at is not None and len(self.asked) >= self.refuse_at:
            return self.refusal, {"error": "rate limit"}, {"remaining": 0, "limit": 30, "retry_after": self.retry_after}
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
    """Once a day earlier in the week, then three saves in the last two days: the evening before, the morning, after line-ups."""

    def test_one_save_a_day_earlier_in_the_week(self):
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(5, 12)))           # more than seven days ahead
        self.assertEqual(capture.slot_due(KICKOFF, [], at(5, 15, 9)), "early")
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(8, 5, 30)))        # too early in the day
        self.assertEqual(capture.slot_due(KICKOFF, [], at(8, 6, 15)), "early")
        full = taken(at(8, 6, 15), "early", keys=("match_result", "player_shots"))
        self.assertIsNone(capture.slot_due(KICKOFF, [full], at(8, 18)))       # one a day
        self.assertEqual(capture.slot_due(KICKOFF, [full], at(9, 6, 15)), "early")   # and again the next day: the history is built by reading
        self.assertEqual(capture.slot_due(KICKOFF, [full], at(11, 6, 15)), "early")  # the day before, ahead of the evening save

    def test_one_save_the_evening_before_in_the_hours_a_model_scan_will_find_it_fresh(self):
        early = [taken(at(11, 6, 15), "early", keys=("player_shots",))]
        self.assertIsNone(capture.slot_due(KICKOFF, early, at(11, 16, 54)))
        self.assertEqual(capture.slot_due(KICKOFF, early, at(11, 17, 9)), "open")
        self.assertEqual(capture.slot_due(KICKOFF, early, at(11, 21, 54)), "open")
        self.assertIsNone(capture.slot_due(KICKOFF, early, at(11, 22, 9)))    # the model scans stop for the night
        self.assertIsNone(capture.slot_due(KICKOFF, early, at(12, 3, 9)))
        self.assertIsNone(capture.slot_due(KICKOFF, early + [taken(at(11, 17, 9), "open")], at(11, 19, 39)))

    def test_one_save_on_the_morning_of_the_match_whatever_was_saved_before(self):
        done = [taken(at(11, 17, 9), "open")]
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 7, 24)))
        self.assertEqual(capture.slot_due(KICKOFF, done, at(12, 7, 39)), "morning")
        self.assertEqual(capture.slot_due(KICKOFF, [], at(12, 11, 40)), "morning")
        self.assertIsNone(capture.slot_due(KICKOFF, done + [taken(at(12, 7, 39), "morning")], at(12, 11, 40)))
        self.assertIsNone(capture.slot_due(KICKOFF, [], at(12, 13, 35)))      # inside 90 minutes the morning save is no longer owed

    def test_the_five_leagues_get_three_more_reads_each_just_before_a_scan(self):
        late = datetime(2026, 12, 12, 20, tzinfo=timezone.utc)
        due = lambda moment, *done, kickoff=late: capture.slot_due(kickoff, [taken(when, slot) for when, slot in done], moment, extra=True)
        opened, morning = (at(11, 17, 9), "open"), (at(12, 7, 39), "morning")
        self.assertIsNone(due(at(11, 21, 9), opened))
        self.assertEqual(due(at(11, 21, 24), opened), "evening")
        self.assertIsNone(due(at(11, 21, 39), opened, (at(11, 21, 24), "evening")))
        self.assertIsNone(due(at(11, 22, 9), opened))                             # no scan is left to use it
        self.assertIsNone(due(at(12, 11, 24), morning))
        self.assertEqual(due(at(12, 11, 39), morning), "midday")
        self.assertIsNone(due(at(12, 11, 54), morning, (at(12, 11, 39), "midday")))
        self.assertEqual(due(at(12, 15, 39), morning, (at(12, 11, 39), "midday")), "afternoon")
        self.assertIsNone(due(at(12, 18, 31), morning))                           # the 90 minutes before kick-off
        self.assertEqual(due(at(12, 18, 54), morning), "lineups")
        self.assertIsNone(due(at(12, 11, 39), (at(12, 9, 54), "morning")))        # read under two hours ago
        self.assertEqual(due(at(12, 11, 39)), "morning")                          # the owed read comes first
        self.assertIsNone(due(at(12, 11, 39), morning, kickoff=datetime(2026, 12, 12, 13, tzinfo=timezone.utc)))
        self.assertIsNone(capture.slot_due(late, [taken(*morning)], at(12, 11, 39)))   # other competitions keep three reads

    def test_one_save_after_line_ups_and_no_closing_save(self):
        done = [taken(at(12, 7, 39), "morning")]
        self.assertEqual(capture.slot_due(KICKOFF, done, at(12, 13, 54)), "lineups")
        self.assertEqual(capture.slot_due(KICKOFF, done, at(12, 14, 24)), "lineups")
        self.assertIsNone(capture.slot_due(KICKOFF, done + [taken(at(12, 13, 54), "lineups")], at(12, 14, 9)))
        for minute in (39, 54, 59):                                           # the last half hour: closing prices are not collected
            self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 14, minute)))
        self.assertIsNone(capture.slot_due(KICKOFF, done, at(12, 15, 9)))
        night = datetime(2026, 12, 12, 2, 0, tzinfo=UTC)
        self.assertEqual(capture.slot_due(night, [], night - timedelta(minutes=66)), "lineups")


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
            self.assertEqual([f.relative_to(out).as_posix() for f in files], ["captures/epl/2026-12-12/501/20261208T063900Z.json.gz"])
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

    def test_the_allowance_count_is_only_noted_and_holds_nothing_back(self):
        with tempfile.TemporaryDirectory() as out:
            fixtures = [{"fixture_id": 500 + n, "name": f"Home{n} v Away{n}", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"} for n in range(5)]
            report = run(Feed(left=0, fixtures=fixtures), out, at(11, 19, 39))   # the count reads 0 before the first request
            self.assertEqual((report["stopped"], report["saved"], report["requests"]), ("finished", 5, 12))
            self.assertEqual((report["allowance_left"], report["allowance_limit"]), (-12, 30))   # written down, nothing more
            ledger = json.loads((Path(out) / "state" / "usage.json").read_text())
            self.assertEqual(ledger["runs"][-1]["allowance_left"], -12)

    def test_a_full_saturday_of_five_leagues_is_saved_on_time(self):
        with tempfile.TemporaryDirectory() as out:
            kickoffs = ["12:30"] * 4 + ["14:00"] * 3 + ["15:00"] * 12 + ["17:30"] * 4 + ["20:00"] * 2
            fixtures = [{"fixture_id": 600 + n, "name": f"Home{n} v Away{n}", "kickoff": f"2026-12-12T{hour}:00Z", "status": "scheduled"}
                        for n, hour in enumerate(kickoffs)]
            saved = {}
            for moment in (at(11, 17, 9), at(11, 17, 24), at(12, 7, 39), at(12, 7, 54), at(12, 8, 9)):
                report = run(ScorerFeed(left=0, fixtures=fixtures), out, moment, max_requests=40)   # scorer prices are up, as on a real Saturday
                for slot, number in report["slots"].items():
                    saved[slot] = saved.get(slot, 0) + number
            self.assertEqual(saved, {"open": 25, "morning": 25})                # every match, the evening before and by 08:10 on the day
            # Midday and afternoon reads of what is still 90 minutes away; every line-ups read is there as before.
            for hour, minute, owed in ((11, 24, {"lineups": 4}), (11, 39, {"midday": 21}), (12, 54, {"lineups": 3}), (13, 54, {"lineups": 12}),
                                       (15, 39, {"afternoon": 6}), (16, 24, {"lineups": 4}), (18, 54, {"lineups": 2})):
                self.assertEqual(run(ScorerFeed(left=0, fixtures=fixtures), out, at(12, hour, minute), max_requests=60)["slots"], owed)
            state = json.loads((Path(out) / "state" / "fixtures.json").read_text())
            slots = [[item["slot"] for item in fixture["captures"]] for fixture in state["fixtures"].values()]
            self.assertEqual({tuple(item) for item in slots}, {("open", "morning", "lineups"), ("open", "morning", "midday", "lineups"),
                                                               ("open", "morning", "midday", "afternoon", "lineups")})

    def test_a_refusal_is_remembered_until_the_time_the_provider_names(self):
        with tempfile.TemporaryDirectory() as out:
            report = run(Feed(refuse_at=1, retry_after=3600), out, at(8, 6, 39))
            self.assertEqual(report["stopped"], "refused by the provider (HTTP 429)")
            self.assertEqual(report["retry_after"], 3600)
            self.assertEqual(report["blocked_until"], "2026-12-08T07:39:00Z")
            feed = Feed()
            report = run(feed, out, at(8, 7, 24))
            self.assertEqual(feed.asked, [])
            self.assertEqual(report["stopped"], "waiting after a refusal")
            self.assertEqual(run(Feed(), out, at(8, 7, 54))["saved"], 1)

    def test_a_403_is_a_refusal_too_and_the_run_ends_there(self):
        with tempfile.TemporaryDirectory() as out:
            feed = Feed(refuse_at=3, refusal=403, retry_after="120")
            report = run(feed, out, at(8, 6, 39))
            self.assertEqual((report["stopped"], report["requests"], report["saved"]), ("refused by the provider (HTTP 403)", 3, 0))
            self.assertEqual(len(feed.asked), 3)                                 # nothing more is asked in that run
            self.assertEqual(report["blocked_until"], "2026-12-08T06:41:00Z")

    def test_refusals_with_no_wait_named_are_spaced_further_apart_each_time(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(run(Feed(refuse_at=1), out, at(8, 6, 39))["blocked_until"], "2026-12-08T06:54:00Z")    # a quarter of an hour
            self.assertEqual(run(Feed(refuse_at=1), out, at(8, 6, 54))["blocked_until"], "2026-12-08T07:24:00Z")    # then half an hour
            self.assertEqual(run(Feed(refuse_at=1), out, at(8, 7, 24))["blocked_until"], "2026-12-08T08:24:00Z")    # then an hour
            self.assertEqual(run(Feed(), out, at(8, 8, 24))["saved"], 1)
            self.assertEqual(run(Feed(refuse_at=1), out, at(9, 6, 39))["blocked_until"], "2026-12-09T06:54:00Z")    # served again: back to the start

    def test_daily_and_monthly_budgets_are_hard(self):
        with tempfile.TemporaryDirectory() as out:
            report = run(Feed(), out, at(8, 6, 39), daily_budget=3)
            self.assertEqual((report["stopped"], report["requests"], report["saved"]), ("daily budget", 3, 0))   # half an answer is not saved
            feed = Feed()
            self.assertEqual(run(feed, out, at(8, 9, 39), daily_budget=3)["stopped"], "daily budget")
            self.assertEqual(feed.asked, [])
            report = run(Feed(), out, at(9, 6, 39), daily_budget=50, monthly_budget=4)
            self.assertEqual((report["stopped"], report["requests"]), ("monthly budget", 1))

    def test_the_match_day_morning_save_comes_first(self):
        with tempfile.TemporaryDirectory() as out:
            fixtures = [{"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"},
                        {"fixture_id": 504, "name": "Leeds v Everton", "kickoff": "2026-12-12T09:15:00Z", "status": "unknown"}]
            self.assertEqual(run(Feed(fixtures=fixtures), out, at(11, 19, 39))["slots"], {"open": 2})
            feed = Feed(fixtures=fixtures)
            report = run(feed, out, at(12, 8, 9), max_requests=2)            # 501 owes its morning save, 504 its line-ups extra
            self.assertEqual([path for path, _ in feed.asked], ["/football/fixtures/501/odds"] * 2)
            self.assertEqual(report["slots"], {"morning": 1})
            self.assertEqual(report["stopped"], "cap")

    def test_daily_saves_leave_part_of_the_budgets_for_the_saves_of_the_last_two_days(self):
        with tempfile.TemporaryDirectory() as out:
            fixtures = [{"fixture_id": 500 + n, "name": f"Home{n} v Away{n}", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"} for n in range(4)]
            report = run(Feed(fixtures=fixtures), out, at(8, 6, 39), daily_budget=10)
            # the lists take two, each match two pages: daily saves stop at seven tenths of the day's budget
            self.assertEqual((report["saved"], report["requests"], report["stopped"]), (3, 8, "budget kept for the last two days"))
            report = run(Feed(fixtures=fixtures), out, at(9, 6, 39), daily_budget=100, monthly_budget=13)
            self.assertEqual((report["saved"], report["stopped"]), (1, "budget kept for the last two days"))        # 8 spent, two for the lists: 85% of 13 is 11
            report = run(Feed(fixtures=fixtures), out, at(11, 19, 39), daily_budget=10, monthly_budget=30)
            self.assertEqual((report["saved"], report["slots"]), (4, {"open": 4}))      # the evening save uses what was kept

    def test_the_added_reads_stop_early_enough_for_the_line_ups_read(self):
        with tempfile.TemporaryDirectory() as out:
            fixtures = [{"fixture_id": 700 + n, "name": f"H{n} v A{n}", "kickoff": "2026-12-12T17:30:00Z", "status": "scheduled"} for n in range(10)]
            ask = lambda *when, budget: run(ScorerFeed(left=0, fixtures=fixtures), out, at(12, *when), daily_budget=budget, max_requests=60)
            spent = lambda: json.loads((Path(out) / "state" / "usage.json").read_text())["days"]["2026-12-12"]
            ask(7, 24, budget=100)                                                  # the lists only
            self.assertEqual(ask(7, 39, budget=100)["slots"], {"morning": 10})
            budget = spent() + 10                                                   # little is left of the day
            midday = ask(11, 39, budget=budget)
            self.assertLess(midday["slots"].get("midday", 0), 10)
            self.assertLessEqual(spent(), 0.85 * budget + 2)                        # a read is two requests here
            self.assertEqual(midday["stopped"], "finished")                         # the run itself goes on
            self.assertEqual(ask(11, 39, budget=1000)["slots"].get("midday", 0) + midday["slots"].get("midday", 0), 10)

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


class LastHalfHour(unittest.TestCase):
    """Nothing is read or kept from the last half hour, however long the run itself takes."""

    class Slow(Feed):
        def __init__(self, clock, seconds, **more):
            super().__init__(**more)
            self.clock, self.seconds = clock, seconds

        def __call__(self, path, **params):
            self.clock[0] += timedelta(seconds=self.seconds)             # every answer takes this long to arrive
            return super().__call__(path, **params)

    def late_run(self, out, fixtures, start, seconds):
        run(Feed(fixtures=fixtures), out, at(12, 7, 39))                    # the first run only reads the lists
        clock = [start]
        feed = self.Slow(clock, seconds, fixtures=fixtures)
        return capture.run(feed, Path(out), lambda: clock[0]), feed

    def test_an_answer_that_arrives_inside_the_last_half_hour_is_not_saved(self):
        fixtures = [{"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"}]
        with tempfile.TemporaryDirectory() as out:
            report, feed = self.late_run(out, fixtures, datetime(2026, 12, 12, 14, 29, 0, tzinfo=UTC), 40)   # answers at 14:29:40, 14:30:20
            self.assertEqual(len(feed.asked), 2)
            self.assertEqual((report["saved"], report["late"]), (0, 1))
            state = json.loads((Path(out) / "state" / "fixtures.json").read_text())
            self.assertEqual(state["fixtures"]["501"]["captures"], [])
            self.assertEqual(list(Path(out).rglob("*.json.gz")), [])

    def test_a_match_is_not_asked_for_once_its_last_half_hour_has_begun(self):
        fixtures = [{"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"},
                    {"fixture_id": 504, "name": "Leeds v Everton", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"}]
        with tempfile.TemporaryDirectory() as out:
            report, feed = self.late_run(out, fixtures, datetime(2026, 12, 12, 14, 28, 30, tzinfo=UTC), 50)  # the first match ends at 14:30:10
            self.assertEqual([path for path, _ in feed.asked], ["/football/fixtures/501/odds"] * 2)
            self.assertEqual(report["saved"], 0)

    def test_a_save_just_before_the_last_half_hour_is_kept(self):
        fixtures = [{"fixture_id": 501, "name": "Fulham v Brentford", "kickoff": "2026-12-12T15:00:00Z", "status": "scheduled"}]
        with tempfile.TemporaryDirectory() as out:
            report, _ = self.late_run(out, fixtures, datetime(2026, 12, 12, 14, 28, 0, tzinfo=UTC), 40)      # answers at 14:28:40, 14:29:20
            self.assertEqual((report["saved"], report["late"], report["slots"]), (1, 0, {"lineups": 1}))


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


SCORERS = [
    {"market": "Anytime Goalscorer", "market_key": "player_goals", "period": "ft", "team": "home", "name": "Raul Jimenez", "line": None, "player": {"name": "Raul Jimenez"}, "odds": 2.6, "suspended": False},
    {"market": "Anytime Goalscorer", "market_key": "player_goals", "period": "ft", "team": "away", "name": "Igor Thiago", "line": None, "player": {"name": "Igor Thiago"}, "odds": 2.1, "suspended": False},
    {"market": "Anytime Goalscorer", "market_key": "player_goals", "period": "ft", "team": "away", "name": "Kevin Schade", "line": None, "player": {"name": "Kevin Schade"}, "odds": 3.4, "suspended": True},
    {"market": "Anytime Goalscorer", "market_key": "player_goals", "period": "ft", "team": None, "name": "No Goalscorer", "line": None, "player": None, "odds": 26.0, "suspended": False},
    {"market": "First Goalscorer", "market_key": "player_goals", "period": "ft", "team": "home", "name": "Raul Jimenez", "line": None, "player": {"name": "Raul Jimenez"}, "odds": 7.5, "suspended": False},
    {"market": "Last Goalscorer", "market_key": "player_goals", "period": "ft", "team": "home", "name": "Raul Jimenez", "line": None, "player": {"name": "Raul Jimenez"}, "odds": 7.5, "suspended": False},
]


class ScorerFeed(Feed):
    """The same provider, with scorer prices in the match answer (or none while `prices` is empty)."""

    def __init__(self, prices=SCORERS, **kwargs):
        super().__init__(**kwargs)
        self.prices = prices

    def __call__(self, path, **params):
        status, body, head = super().__call__(path, **params)
        if path.endswith("/odds") and params.get("cursor") == "page2":
            body = {"data": PRICES[2:] + self.prices, "meta": {}}
        return status, body, head


def scorers_file(out):
    return json.loads((Path(out) / "state" / "scorers.json").read_text())


class ScorerPrices(unittest.TestCase):
    """A small file with the latest Bet365 anytime scorer price of each player of each coming top-five-league match."""

    def test_only_live_anytime_prices_of_named_players_are_kept(self):
        self.assertEqual(capture.scorer_rows(PRICES + SCORERS),
                         [{"name": "Raul Jimenez", "team": "home", "odds": 2.6}, {"name": "Igor Thiago", "team": "away", "odds": 2.1}])

    def test_the_file_holds_the_latest_read_of_the_match_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as out:
            run(ScorerFeed(), out, at(8, 6, 39))
            saved = scorers_file(out)
            self.assertEqual((saved["bookmaker"], saved["market"]), ("Bet365", "anytime_goalscorer"))
            self.assertEqual(len(saved["fixtures"]), 1)
            entry = saved["fixtures"][0]
            self.assertEqual((entry["competition"], entry["home"], entry["away"], entry["kickoff"], entry["captured_at"]),
                             ("England Premier League", "Fulham", "Brentford", "2026-12-12T15:00:00Z", "2026-12-08T06:39:00Z"))
            self.assertEqual(entry["players"], [{"name": "Raul Jimenez", "team": "home", "odds": 2.6}, {"name": "Igor Thiago", "team": "away", "odds": 2.1}])
            text = (Path(out) / "state" / "scorers.json").read_text()
            self.assertNotIn("7.5", text)                                     # no first or last scorer price
            self.assertNotIn("rows", entry)                                   # and no other market
            run(ScorerFeed(prices=[dict(SCORERS[0], odds=2.75)]), out, at(9, 6, 39))
            entry = scorers_file(out)["fixtures"][0]                          # the next read replaces it: no history
            self.assertEqual((entry["captured_at"], entry["players"]), ("2026-12-09T06:39:00Z", [{"name": "Raul Jimenez", "team": "home", "odds": 2.75}]))

    def test_a_read_without_scorer_prices_keeps_the_last_ones(self):
        with tempfile.TemporaryDirectory() as out:
            run(ScorerFeed(), out, at(8, 6, 39))
            run(ScorerFeed(prices=[]), out, at(8, 12, 39))                    # nothing owed: over four days ahead
            run(ScorerFeed(prices=[]), out, at(9, 6, 39))
            entry = scorers_file(out)["fixtures"][0]
            self.assertEqual((entry["captured_at"], len(entry["players"])), ("2026-12-08T06:39:00Z", 2))

    def test_a_champions_league_match_is_not_in_the_file(self):
        self.assertFalse(capture.board_league("UEFA Champions League"))
        self.assertTrue(capture.board_league("Italy Serie A"))

    def test_a_match_the_board_can_show_with_no_scorer_prices_on_file_is_read_again_within_the_day(self):
        early = [taken(at(9, 6, 15), "early")]
        self.assertIsNone(capture.slot_due(KICKOFF, early, at(9, 12), scorers_missing=True))        # read under six hours ago
        self.assertIsNone(capture.slot_due(KICKOFF, early, at(9, 12, 30), scorers_missing=False))
        self.assertEqual(capture.slot_due(KICKOFF, early, at(9, 12, 30), scorers_missing=True), "scorers")
        self.assertIsNone(capture.slot_due(KICKOFF, [taken(at(8, 6, 15), "early")], at(8, 13), scorers_missing=True))   # over four days ahead: the daily save is enough
        self.assertEqual(capture.slot_due(KICKOFF, [], at(9, 6, 15), scorers_missing=True), "early")  # an owed save comes first and fills the file itself
        morning = [taken(at(12, 7, 40), "morning")]
        self.assertIsNone(capture.slot_due(KICKOFF, morning, at(12, 13, 40), scorers_missing=True))  # never in the last ninety minutes

    def test_the_extra_read_runs_once_and_stops_when_the_prices_are_on_file(self):
        with tempfile.TemporaryDirectory() as out:
            run(ScorerFeed(prices=[]), out, at(9, 6, 39))                     # the daily save: scorer prices not up yet
            self.assertEqual(scorers_file(out)["fixtures"], [])
            report = run(ScorerFeed(), out, at(9, 12, 54))
            self.assertEqual(report["slots"], {"scorers": 1})
            self.assertEqual(len(scorers_file(out)["fixtures"][0]["players"]), 2)
            feed = ScorerFeed()
            run(feed, out, at(9, 19, 9))
            self.assertEqual(feed.asked, [])


if __name__ == "__main__":
    unittest.main()
