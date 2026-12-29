"""The private lab scores consensus moves from the archive and never leaks a match (23 Dec 2026)."""
import json
import sys
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as d
import odds_drop_lab as lab
import odds_drop_steam as steam
import odds_drop_worker as worker

ROOT = Path(__file__).resolve().parents[2]
T0 = 1798020000.0  # before the test cut-off
KICKOFF = T0 + 7200
EVENT = "evt_secret_1"


def quotes(*rows):
    return [{"book": b, "odds": o, "margin": m, "fair": {k: p for k in lab.METHODS}} for b, o, m, p in rows]


class FairTests(unittest.TestCase):
    def test_every_method_adds_up_to_one(self):
        for method in lab.METHODS:
            for prices in ([1.30, 5.0, 9.0], [1.93, 1.93], [2.2, 3.3, 3.4], [1.05, 12.0]):
                self.assertAlmostEqual(sum(lab.fair(prices, method)), 1, places=9)

    def test_power_and_shin_take_more_margin_off_the_outsider(self):
        plain = lab.fair([1.30, 5.0, 9.0], "proportional")
        for method in ("power", "shin"):
            found = lab.fair([1.30, 5.0, 9.0], method)
            self.assertLess(found[2], plain[2])
            self.assertGreater(found[0], plain[0])

    def test_an_even_two_way_line_is_a_coin_toss_by_every_method(self):
        for method in lab.METHODS:
            self.assertAlmostEqual(lab.fair([1.93, 1.93], method)[0], 0.5)


class BoardTests(unittest.TestCase):
    def test_odds_stand_until_the_book_stops_quoting(self):
        runs = [(100, 200, {"home": 2.0}), (260, 300, {"home": 1.9})]
        self.assertIsNone(lab.standing(runs, 99))
        self.assertEqual(lab.standing(runs, 230)["home"], 2.0)
        self.assertEqual(lab.standing(runs, 300 + lab.GRACE)["home"], 1.9)
        self.assertIsNone(lab.standing(runs, 301 + lab.GRACE))

    def test_a_book_missing_a_side_is_left_out(self):
        books = {
            "crown": [(0, 100, {"home": 2.0, "draw": 3.4, "away": 3.9})],
            "macau": [(0, 100, {"home": 2.1, "away": 3.5})],
        }
        self.assertEqual([q["book"] for q in lab.market_at(books, "1x2", "home", 50)], ["crown"])

    def test_fair_odds_come_from_the_other_books_only(self):
        opp = lab.opportunity(quotes(("hkjc", 2.20, 0.10, 0.60), ("crown", 2.00, 0.04, 0.50), ("sbobet", 2.02, 0.05, 0.52)))
        self.assertEqual((opp["book"], opp["odds"], opp["books"]), ("hkjc", 2.20, 3))
        self.assertAlmostEqual(opp["p"]["power"], 0.51)
        self.assertAlmostEqual(opp["edge"]["power"], 2.20 * 0.51 - 1)

    def test_two_books_are_not_enough(self):
        self.assertIsNone(lab.opportunity(quotes(("hkjc", 2.2, 0.1, 0.5), ("crown", 2.0, 0.04, 0.5))))


class VerdictTests(unittest.TestCase):
    def opp(self, odds, p, margin=0.05, book="crown"):
        return {"book": book, "odds": odds, "margin": margin, "books": 5,
                "p": {m: p for m in lab.METHODS}, "edge": {m: odds * p - 1 for m in lab.METHODS}}

    def test_bet_needs_one_percent_above_fair(self):
        self.assertEqual(lab.verdict(self.opp(2.05, 0.5), "full_time", 3600, 4)["verdict"], "Bet")
        self.assertEqual(lab.verdict(self.opp(2.01, 0.5), "full_time", 3600, 4)["verdict"], "Watch")
        self.assertEqual(lab.verdict(self.opp(1.97, 0.5), "full_time", 3600, 4)["verdict"], "Skip")

    def test_it_gives_fair_odds_and_the_minimum_to_take(self):
        call = lab.verdict(self.opp(2.05, 0.5), "full_time", 3600, 4)
        self.assertEqual((call["fair"], call["minimum"], call["edge"]), (2.0, 2.02, 2.5))
        self.assertIn("2.05", call["reason"])
        self.assertNotIn("quote", call["reason"].lower())

    def test_rule_v3_needs_two_percent_and_changes_nothing_else(self):
        # Registered 24 Dec 2026: the one change to v2 is the bar. Between 1 and 2% above fair is Watch.
        self.assertEqual(lab.V3_EDGE, 0.02)
        thin, clear = self.opp(2.03, 0.5), self.opp(2.05, 0.5)
        self.assertEqual(lab.verdict(thin, "full_time", 3600, 4)["verdict"], "Bet")
        call = lab.verdict(thin, "full_time", 3600, 4, lab.V3_EDGE)
        self.assertEqual((call["verdict"], call["grade"], call["fair"], call["minimum"]), ("Watch", "C", 2.0, 2.04))
        self.assertIn("under 2% above fair", call["reason"])
        both = [lab.verdict(clear, "full_time", 3600, 4, bar) for bar in (lab.MIN_EDGE, lab.V3_EDGE)]
        self.assertEqual([(c["verdict"], c["grade"]) for c in both], [("Bet", "A"), ("Bet", "A")])
        self.assertEqual(lab.verdict(self.opp(1.97, 0.5), "full_time", 3600, 4, lab.V3_EDGE)["verdict"], "Skip")
        self.assertEqual(lab.verdict(self.opp(2.01, 0.5), "full_time", 3600, 4, lab.V3_EDGE)["reason"][:36], "Best odds are within 1% of fair. Bet")

    def test_rule_v3_starts_with_matches_from_christmas_morning(self):
        self.assertEqual(datetime.fromtimestamp(lab.V3_FROM, worker.UK).strftime("%Y-%m-%d %H:%M"), "2026-12-25 05:00")

    def test_grade_a_needs_a_low_margin_and_four_books(self):
        self.assertEqual(lab.verdict(self.opp(2.05, 0.5, 0.05), "full_time", 3600, 4)["grade"], "A")
        self.assertEqual(lab.verdict(self.opp(2.05, 0.5, 0.07), "full_time", 3600, 4)["grade"], "B")
        self.assertEqual(lab.verdict(self.opp(2.05, 0.5, 0.05), "full_time", 3600, 3)["grade"], "B")

    def test_half_time_is_watch_at_most(self):
        self.assertEqual(lab.verdict(self.opp(2.05, 0.5), "half_time", 3600, 4)["verdict"], "Watch")

    def test_outside_the_odds_band_or_at_kick_off_is_skip(self):
        self.assertEqual(lab.verdict(self.opp(6.0, 0.2), "full_time", 3600, 4)["verdict"], "Skip")
        self.assertEqual(lab.verdict(self.opp(2.05, 0.5), "full_time", 60, 4)["verdict"], "Skip")


def board(left_line=False):
    """Three books cut the home side from 2.10 to 2.00. A fourth is still at 2.12.
    With left_line, that fourth book was last seen on the line 5 seconds before the move was complete."""
    db = d.connect(":memory:")
    steam.connect(db)
    key = ("football", EVENT, KICKOFF)
    old = {"home": "2.10", "draw": "3.40", "away": "3.60"}
    new = {"home": "2.00", "draw": "3.45", "away": "3.85"}
    slow = {"home": "2.12", "draw": "3.40", "away": "3.55"}
    last = {"home": "1.95", "draw": "3.50", "away": "4.00"}
    with db:
        db.execute("INSERT INTO events VALUES('football',?,'lg','Secret League','Home FC','Away FC',?,NULL)", (EVENT, KICKOFF))
        for n, book in enumerate(("crown", "sbobet", "nova88")):
            at = T0 + 10 * n
            db.execute(
                "INSERT INTO moves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (at, *key, book, "1x2", "full_time", "", "home", "price", "2.10", "2.00", 100 * 0.10 / 2.10, at - 5, at),
            )
            series = json.dumps([*key, book, "1x2", "full_time", ""], separators=(",", ":"))
            db.execute("INSERT INTO chart_runs VALUES(?,?,?,?,1)", (series, T0 - 5000, at - 40, json.dumps(old)))
            db.execute("INSERT INTO chart_runs VALUES(?,?,?,?,1)", (series, at, T0 + 3000, json.dumps(new)))
            db.execute("INSERT INTO chart_runs VALUES(?,?,?,?,1)", (series, T0 + 3040, KICKOFF - 60, json.dumps(last)))
        series = json.dumps([*key, "hkjc", "1x2", "full_time", ""], separators=(",", ":"))
        db.execute("INSERT INTO chart_runs VALUES(?,?,?,?,1)", (series, T0 - 5000, T0 + 15 if left_line else T0 + 200, json.dumps(slow)))
        if not left_line:
            db.execute("INSERT INTO chart_runs VALUES(?,?,?,?,1)", (series, T0 + 240, KICKOFF - 60, json.dumps(last)))
        db.execute("INSERT INTO steam_results VALUES('football',?,'final',2,0,?)", (EVENT, KICKOFF + 9000))
    return db


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.db = board()
        self.addCleanup(self.db.close)
        self.now = KICKOFF + 20000

    def rows(self):
        moves, runs, events = lab.gather(self.db, [])
        found = lab.waves_of(moves, "football")
        self.assertEqual(len(found), 1)
        wanted = {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}
        return lab.score(found, lab.timeline(runs, wanted), {EVENT: (2, 0)}, events, self.now)

    def test_the_slow_book_is_a_bet_at_the_move_and_gone_five_minutes_later(self):
        rows, missed = self.rows()
        at = {r["delay"]: r for r in rows}
        self.assertEqual(sorted(at), [0, 60, 300])
        self.assertEqual((at[0]["odds"], at[0]["verdict"]), (2.12, "Bet"))
        self.assertEqual((at[60]["odds"], at[60]["verdict"]), (2.12, "Bet"))
        self.assertEqual(at[300]["odds"], 2.0)
        self.assertNotEqual(at[300]["verdict"], "Bet")
        self.assertEqual(sum(missed.values()), 0)

    def test_the_close_and_the_result_are_scored_at_the_odds_taken(self):
        row = self.rows()[0][0]
        close = lab.fair([4.00, 3.50, 1.95], "power")[2]
        self.assertAlmostEqual(row["clv"]["power"], 2.12 * close - 1)
        self.assertGreater(row["clv"]["power"], 0)
        self.assertAlmostEqual(row["profit"], 1.12)
        self.assertEqual((row["league"], row["test"], row["shape"]), ("Secret League", False, "fresh low"))
        self.assertEqual(row["speed"], "under 1 min")

    def test_an_unplayed_match_has_no_close(self):
        self.now = KICKOFF - 100
        rows, missed = self.rows()
        self.assertTrue(all(r["clv"] is None for r in rows))
        self.assertEqual(missed["no close on that line"], 0)

    def test_the_report_never_names_a_match_or_a_team(self):
        text, counts = lab.report(self.db, [], [lab.inventory("2026-12-23", None)], self.now)
        for private in (EVENT, "Home FC", "Away FC", "evt_"):
            self.assertNotIn(private, text)
        self.assertIn("2026-12-23: no file yet.", text)
        self.assertIn("| Bet", text)
        self.assertEqual(counts["football"], (1, 3))
        self.assertNotIn("quote", text.lower())

    def test_archive_days_and_the_working_store_are_joined_once(self):
        packed = lambda sql: {"columns": [c[0] for c in self.db.execute(sql).description], "rows": [list(r) for r in self.db.execute(sql)]}
        day = {"moves": packed("SELECT * FROM moves"), "chart_runs": packed("SELECT * FROM chart_runs"), "events": packed("SELECT * FROM events")}
        moves, runs, _ = lab.gather(self.db, [day, None])
        self.assertEqual((len(moves), len(runs)), (3, 11))
        item = lab.inventory("2026-12-23", day)
        self.assertEqual((item["moves"], item["runs"], item["fixtures"]), (3, 11, 1))
        self.assertNotIn(EVENT, lab.describe(item))


def soft_row(book, odds, at, outcome="HOME", market="1x2", line=None, event=77):
    return {"bookmaker_slug": book, "event_id": event, "market": market, "line": line, "outcome": outcome,
            "decimal_odds": odds, "updated_at": lab.datetime.fromtimestamp(at, lab.timezone.utc).isoformat()}


class LinkTests(unittest.TestCase):
    def link(self, home, away, other_home, other_away, shift=0):
        ours = {"e1": {"home": home, "away": away, "kickoff": KICKOFF, "league": "x"}}
        return lab.link(ours, {77: (other_home, other_away, KICKOFF + shift)})

    def test_the_same_match_is_joined_on_both_teams_and_kick_off(self):
        self.assertEqual(self.link("Brighton", "Everton FC", "Brighton & Hove Albion", "Everton"), {"e1": 77})
        self.assertEqual(self.link("Atlético Madrid", "Real Betis", "Atletico Madrid", "Real Betis Balompié"), {"e1": 77})

    def test_a_different_club_or_kick_off_is_never_joined(self):
        self.assertEqual(self.link("Manchester United", "Everton", "Manchester City", "Everton"), {})
        self.assertEqual(self.link("Real Madrid", "Getafe", "Real Sociedad", "Getafe"), {})
        self.assertEqual(self.link("Brighton", "Everton", "Brighton", "Everton", shift=3600), {})

    def test_women_and_youth_sides_are_other_teams(self):
        self.assertEqual(self.link("Arsenal", "Chelsea", "Arsenal W", "Chelsea W"), {})
        self.assertEqual(self.link("Arsenal U21", "Chelsea U21", "Arsenal", "Chelsea"), {})

    def test_two_possible_matches_are_left_unjoined(self):
        ours = {"e1": {"home": "Inter", "away": "Roma", "kickoff": KICKOFF, "league": "x"}}
        theirs = {77: ("Inter", "Roma", KICKOFF), 78: ("Inter", "AS Roma", KICKOFF)}
        self.assertEqual(lab.link(ours, theirs), {})


class SoftBookTests(unittest.TestCase):
    def test_lines_and_sides_are_read_like_the_asian_books(self):
        rows = [
            soft_row("bet365", 2.2, T0 - 500),
            soft_row("bet365", 1.9, T0, "AWAY", "asian_handicap", -1.0),
            soft_row("bet365", 1.8, T0, "over", "over_under_25", 2.5),
            soft_row("bet365", 9.0, T0, "over", "total_corners", 9.5),
        ]
        found = lab.soft_lines(rows)
        self.assertEqual(sorted(k[2:] for k in found), [("1x2", ""), ("asian_handicap", "-1"), ("totals", "2.5")])
        self.assertEqual(found[77, "bet365", "asian_handicap", "-1"]["away"][0][1], 1.9)

    def test_odds_stand_from_the_book_s_own_change_time(self):
        series = lab.soft_lines([soft_row("bet365", 2.2, T0 - 500), soft_row("bet365", 2.0, T0 + 400)])[77, "bet365", "1x2", ""]["home"]
        self.assertIsNone(lab.soft_at(series, T0 - 501))
        self.assertEqual(lab.soft_at(series, T0 + 399), 2.2)
        self.assertEqual(lab.soft_at(series, T0 + 400), 2.0)

    def test_a_slow_uk_book_is_above_fair_until_it_moves(self):
        db = board()
        self.addCleanup(db.close)
        moves, runs, events = lab.gather(db, [])
        found = lab.waves_of(moves, "football")
        wanted = {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}
        soft = lab.soft_lines([soft_row("bet365", 2.2, T0 - 500), soft_row("bet365", 1.98, T0 + 400), soft_row("sisal", 1.9, T0 - 500)])
        rows, joined, left = lab.score_soft(found, lab.timeline(runs, wanted), soft, {EVENT: 77}, {EVENT: (2, 0)}, KICKOFF + 20000)
        at = {(r["book"], r["lag"]): r for r in rows}
        self.assertEqual((joined, left), (1, 0))
        self.assertTrue(at["bet365", 0]["above"] and at["bet365", 300]["above"])
        self.assertFalse(at["bet365", 900]["above"])
        self.assertFalse(at["sisal", 0]["above"])
        self.assertEqual((at["bet365", 0]["group"], at["sisal", 0]["group"]), ("UK", "Italy"))
        self.assertAlmostEqual(at["bet365", 0]["profit"], 1.2)
        self.assertGreater(at["bet365", 0]["clv"]["power"], 0)

    def test_odds_not_provably_on_offer_are_left_out(self):
        dead = {"home": [(T0 - 9000, 2.4)]}
        self.assertIsNone(lab.live_odds(dead, "home", T0, KICKOFF))
        self.assertEqual(lab.live_odds({"home": [(T0 - 9000, 2.4)], "away": [(T0 + 50, 1.6)]}, "home", T0, KICKOFF), 2.4)
        self.assertEqual(lab.live_odds({"home": [(T0 - 900, 2.4)]}, "home", T0, KICKOFF), 2.4)
        self.assertIsNone(lab.live_odds({"home": [(T0 - 9000, 2.4), (KICKOFF + 5, 2.0)]}, "home", T0, KICKOFF))

    def test_only_a_book_s_main_handicap_line_is_compared(self):
        lines = {
            "-0.5": {"home": [(T0 - 60, 1.95)], "away": [(T0 - 60, 1.93)]},
            "-1": {"home": [(T0 - 60, 2.60)], "away": [(T0 - 60, 1.50)]},
            "-0.25": {"home": [(T0 - 60, 1.70)]},
        }
        self.assertEqual(lab.main_line(lines, T0, KICKOFF), "-0.5")
        self.assertIsNone(lab.main_line({"-1": {"home": [(T0 - 9000, 2.6)], "away": [(T0 - 9000, 1.5)]}}, T0, KICKOFF))

    def test_the_soft_book_section_names_books_but_never_a_match(self):
        db = board()
        self.addCleanup(db.close)
        soft = [soft_row("bet365", 2.2, T0 - 500), soft_row("sbo", 2.0, T0 - 500)]
        text, counts = lab.report(db, [], [], KICKOFF + 20000, books=(soft, {77: ("Home FC", "Away FC", KICKOFF)}))
        self.assertEqual(counts["_join"], ["- Home FC v Away FC = Home FC v Away FC"])
        self.assertIn("bet365", text)
        self.assertIn("Matches joined to the book feed: 1 of 1", text)
        self.assertIn("SBO is in both feeds", text)
        self.assertIn("this feed's SBO against the desk's: at the move +0.0%", text)
        for private in (EVENT, "Home FC", "Away FC"):
            self.assertNotIn(private, text)


CATALOGUE = [
    {"marketId": 101, "marketType": "1x2", "period": "fulltime", "statType": "score", "marketLength": 3, "handicap": 0.0, "playerProp": False,
     "outcomes": '[{"outcomeId": 101, "outcomeName": "1"}, {"outcomeId": 102, "outcomeName": "X"}, {"outcomeId": 103, "outcomeName": "2"}]'},
    {"marketId": 1010, "marketType": "totals", "period": "fulltime", "statType": "score", "marketLength": 2, "handicap": 2.5, "playerProp": False,
     "outcomes": [{"outcomeId": 1010, "outcomeName": "Over"}, {"outcomeId": 1011, "outcomeName": "Under"}]},
    {"marketId": 1068, "marketType": "spreads", "period": "fulltime", "statType": "score", "marketLength": 2, "handicap": -0.75, "playerProp": False,
     "outcomes": [{"outcomeId": 1068, "outcomeName": "1"}, {"outcomeId": 1069, "outcomeName": "2"}]},
    {"marketId": 2000, "marketType": "1x2", "period": "p1", "statType": "score", "marketLength": 3, "handicap": 0.0, "playerProp": False, "outcomes": []},
    {"marketId": 3000, "marketType": "totals-corners", "period": "fulltime", "statType": "corners", "marketLength": 2, "handicap": 9.5, "playerProp": False, "outcomes": []},
]


def tick(at, price, active=True, limit=None):
    return {"createdAt": lab.datetime.fromtimestamp(at, lab.timezone.utc).isoformat().replace("+00:00", "Z"), "price": price, "active": active, "limit": limit}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.known = lab.catalogue_of(CATALOGUE)

    def test_only_full_time_result_totals_and_handicap_are_read(self):
        self.assertEqual(sorted(self.known), ["101", "1010", "1068"])
        self.assertEqual(self.known["1068"], {"market": "asian_handicap", "line": -0.75, "sides": {"1068": "home", "1069": "away"}})
        self.assertEqual(self.known["101"]["sides"], {"101": "home", "102": "draw", "103": "away"})

    def test_history_becomes_the_same_lines_as_the_other_feed(self):
        doc = {"fixtureId": "id9", "bookmakers": {"bet365": {"markets": {
            "101": {"outcomes": {"101": {"players": {"0": [tick(T0 - 500, 2.2), tick(T0 + 400, 1.98)]}}}},
            "1068": {"outcomes": {"1069": {"players": {"0": [tick(T0, 1.9)]}}}},
            "3000": {"outcomes": {"1": {"players": {"0": [tick(T0, 1.9)]}}}},
        }}}}
        found = lab.soft_lines(lab.history_rows(doc, self.known))
        self.assertEqual(sorted(found), [("id9", "bet365", "1x2", ""), ("id9", "bet365", "asian_handicap", "-0.75")])
        self.assertEqual(lab.soft_at(found["id9", "bet365", "1x2", ""]["home"], T0), 2.2)

    def test_a_suspended_price_is_not_on_offer(self):
        doc = {"fixtureId": "id9", "bookmakers": {"bet365": {"markets": {"101": {"outcomes": {"101": {"players": {"0": [
            tick(T0 - 500, 2.2), tick(T0 - 100, 2.2, active=False), tick(T0 + 300, 2.0)]}}}}}}}}
        sides = lab.soft_lines(lab.history_rows(doc, self.known))["id9", "bet365", "1x2", ""]
        self.assertEqual(lab.live_odds(sides, "home", T0 - 200, KICKOFF, flagged=True), 2.2)
        self.assertIsNone(lab.live_odds(sides, "home", T0, KICKOFF, flagged=True))
        self.assertEqual(lab.live_odds(sides, "home", T0 + 300, KICKOFF, flagged=True), 2.0)

    def test_a_flagged_feed_needs_no_later_change_to_count(self):
        self.assertEqual(lab.live_odds({"home": [(T0 - 9000, 2.4)]}, "home", T0, KICKOFF, flagged=True), 2.4)

    def test_stake_limits_are_counted_per_book(self):
        doc = {"fixtureId": "id9", "bookmakers": {"pinnacle": {"markets": {"101": {"outcomes": {"101": {"players": {"0": [
            tick(T0 - 500, 2.2, limit=1500.0), tick(T0, 2.1)]}}}}}}}}
        self.assertEqual(lab.limits(lab.history_rows(doc, self.known)), {"pinnacle": (1, 2)})

    def test_fixture_lists_wait_until_the_day_is_over(self):
        day = lab.date(2026, 12, 22)
        end = lab.datetime(2026, 12, 23, tzinfo=lab.timezone.utc).timestamp()
        self.assertFalse(lab.day_done(day, end + 3 * 3600))
        self.assertTrue(lab.day_done(day, end + 4 * 3600 + 1))

    def test_a_second_feed_gets_its_own_section_and_no_match_names(self):
        db = board()
        self.addCleanup(db.close)
        doc = {"fixtureId": "id9", "bookmakers": {"bet365": {"markets": {"101": {"outcomes": {"101": {"players": {"0": [tick(T0 - 500, 2.2)]}}}}}}}}
        history = (lab.history_rows(doc, self.known), {"id9": ("Home FC", "Away FC", KICKOFF)})
        text, counts = lab.report(db, [], [], KICKOFF + 20000, history=history)
        self.assertIn("# Bet365 and other books from the timed odds history", text)
        self.assertIn("bet365 (UK): 1 of 1 above fair", text)
        self.assertEqual(counts["timed history"][0], 1)
        for private in (EVENT, "Home FC", "id9"):
            self.assertNotIn(private, text)


class OnTheLineTests(unittest.TestCase):
    """v2 (23 Dec 2026): a book counts only if it was on that line at the match's latest scan."""

    def test_a_book_that_left_the_line_stops_counting_at_the_next_scan(self):
        runs = [(100, 200, {"home": 2.0})]
        self.assertEqual(lab.standing(runs, 260)["home"], 2.0)             # v1: still inside the 420 seconds
        self.assertEqual(lab.standing(runs, 260, last_scan=200)["home"], 2.0)  # no scan since its last receipt
        self.assertIsNone(lab.standing(runs, 260, last_scan=247))          # a later scan did not have it

    def test_the_latest_scan_is_the_last_receipt_of_any_line_of_the_match(self):
        self.assertEqual(lab.last_scan([100, 147, 194, 241], 200), 194)
        self.assertEqual(lab.last_scan([100, 147], 147), 147)
        self.assertIsNone(lab.last_scan([100], 50))
        self.assertIsNone(lab.last_scan(None, 50))

    def test_only_books_on_the_line_now_make_the_market(self):
        full = {"home": 2.0, "draw": 3.4, "away": 3.9}
        books = {"crown": [(0, 300, full)], "sbobet": [(0, 300, full)], "hkjc": [(0, 200, dict(full, home=2.3))]}
        scans = [0, 47, 100, 153, 200, 253, 300]
        self.assertEqual(len(lab.market_at(books, "1x2", "home", 260)), 3)
        self.assertEqual([q["book"] for q in lab.market_at(books, "1x2", "home", 260, scans=scans)], ["crown", "sbobet"])
        self.assertEqual(len(lab.market_at(books, "1x2", "home", 210, scans=scans)), 3)

    def test_every_receipt_of_the_match_is_a_scan(self):
        key = ("football", EVENT, KICKOFF)
        rows = [
            (json.dumps([*key, "crown", "1x2", "full_time", ""]), 100.0, 200.0, '{"home":"2.0"}'),
            (json.dumps([*key, "crown", "totals", "half_time", "1"]), 247.0, 247.0, '{"over":"2.0"}'),
            (json.dumps(["football", "other", KICKOFF, "crown", "1x2", "full_time", ""]), 900.0, 900.0, '{"home":"2.0"}'),
        ]
        scans = {}
        lab.timeline(rows, {(EVENT, round(KICKOFF), "1x2", "full_time", "")}, scans)
        self.assertEqual(scans, {EVENT: [100.0, 200.0, 247.0]})

    def scored(self, strict):
        db = board(left_line=True)
        self.addCleanup(db.close)
        moves, runs, events = lab.gather(db, [])
        found = lab.waves_of(moves, "football")
        wanted = {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}
        scans = {}
        lines = lab.timeline(runs, wanted, scans)
        rows, _ = lab.score(found, lines, {EVENT: (2, 0)}, events, KICKOFF + 20000, scans, strict)
        return {r["delay"]: r for r in rows}

    def test_v1_calls_bet_on_odds_that_are_gone_and_says_so(self):
        at = self.scored(strict=False)
        self.assertEqual((at[0]["odds"], at[0]["verdict"], at[0]["gone"]), (2.12, "Bet", True))

    def test_v2_does_not(self):
        at = self.scored(strict=True)
        self.assertEqual((at[0]["odds"], at[0]["gone"]), (2.0, False))
        self.assertNotEqual(at[0]["verdict"], "Bet")

    def test_the_report_shows_both_rules_and_the_count_of_gone_odds(self):
        db = board(left_line=True)
        self.addCleanup(db.close)
        text, _ = lab.report(db, [], [], KICKOFF + 20000)
        self.assertIn("rule v2", text)
        self.assertIn("rule v1", text)
        self.assertIn("the best book had already left the line in 1", text)


class PaperRecordTests(unittest.TestCase):
    """The desk shows every v2 Bet with what became of it (23 Dec 2026)."""

    def record(self, now=KICKOFF + 20000, left_line=False):
        db = board(left_line)
        self.addCleanup(db.close)
        _, counts = lab.report(db, [], [], now)
        return counts["_record"]

    def test_a_settled_bet_carries_the_odds_the_close_the_score_and_the_profit(self):
        found = self.record()
        self.assertEqual((found["rule"], len(found["bets"])), ("v2", 1))
        bet = found["bets"][0]
        self.assertEqual((bet["home"], bet["away"], bet["league"]), ("Home FC", "Away FC", "Secret League"))
        self.assertEqual((bet["market"], bet["period"], bet["line"], bet["side"]), ("1x2", "full_time", "", "home"))
        self.assertEqual((bet["book"], bet["odds"], bet["grade"]), ("hkjc", 2.12, "B"))
        self.assertEqual(bet["taken"], T0 + 20 + 60)
        self.assertEqual((bet["score"], bet["profit"], bet["test"]), ("2-0", 1.12, False))
        self.assertGreater(bet["clv"], 0)
        self.assertAlmostEqual(bet["close"], 1 / lab.fair([4.00, 3.50, 1.95], "power")[2], places=3)
        self.assertAlmostEqual(bet["minimum"], 1.01 * bet["fair"], delta=0.002)

    def test_bets_on_both_teams_of_a_match_are_marked_as_a_pair(self):
        leg = lambda match, way, taken: ("football", {"match": match, "way": way, "taken": taken})  # noqa: E731
        picked = [leg(1, "home", T0), leg(1, "away", T0 + 3000), leg(2, "home", T0), leg(2, "home", T0 + 900), leg(3, None, T0)]
        self.assertEqual(lab.pairs(picked), ["turned", "turn", None, None, None])
        self.assertIsNone(self.record()["bets"][0]["pair"])

    def test_totals_are_kept_apart_for_test_and_earlier_matches(self):
        found = self.record()
        self.assertEqual(found["totals"]["test"], [])
        every = found["totals"]["earlier"][0]
        self.assertEqual((every["group"], every["bets"], every["settled"], every["units"]), ("All", 1, 1, 1.12))
        self.assertEqual(every["roi"], 112.0)
        self.assertEqual([g["group"] for g in found["totals"]["earlier"]], ["All", "Grade B", "football", "1x2", "Secret League"])

    def test_each_bet_says_whether_rule_v3_also_calls_it(self):
        found = self.record()
        self.assertEqual((found["bets"][0]["v3"], found["v3_from"]), (True, lab.V3_FROM))
        # The board's match kicked off before rule v3 started, so it is no part of the v3 test.
        self.assertNotIn("Rule v3", " ".join(g["group"] for g in found["totals"]["test"] + found["totals"]["earlier"]))
        with unittest.mock.patch.object(lab, "V3_FROM", KICKOFF - 1), unittest.mock.patch.object(lab, "TEST_FROM", KICKOFF - 1):
            groups = [g["group"] for g in self.record()["totals"]["test"]]
        self.assertEqual(groups[-1], "Rule v3: 2% or more above fair, matches from 25 Dec")
        with unittest.mock.patch.object(lab, "V3_EDGE", 0.03):
            self.assertFalse(self.record()["bets"][0]["v3"])

    def test_an_unplayed_bet_waits_without_a_result(self):
        bet = self.record(now=KICKOFF - 100)["bets"][0]
        self.assertEqual((bet["score"], bet["profit"], bet["clv"], bet["close"]), (None, None, None, None))

    def test_no_bet_no_row(self):
        self.assertEqual(self.record(left_line=True)["bets"], [])

    def test_the_record_can_be_saved_as_it_is(self):
        json.dumps(self.record())


class BetAlertTests(unittest.TestCase):
    """A paper Bet goes to the private ops chat once, about a minute after the move (23 Dec 2026)."""

    def setUp(self):
        self.db = board()
        self.addCleanup(self.db.close)
        self.seen = T0 + 20  # the third book moved here

    def test_nothing_in_the_first_minute(self):
        self.assertEqual(lab.bet_alerts(self.db, "football", self.seen + 59), [])

    def test_a_far_match_waits_for_a_scan_after_the_move(self):
        # 100 seconds on, but the match has not been read again since the move: its odds are the move's own.
        self.assertEqual(lab.bet_alerts(self.db, "football", self.seen + 100), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_calls").fetchone()[0], 0)

    def text(self, now=None):
        # A later scan of the match: one more receipt on another line.
        key = ("football", EVENT, KICKOFF)
        with self.db:
            self.db.execute(
                "INSERT INTO chart_runs VALUES(?,?,?,?,1)",
                (json.dumps([*key, "crown", "totals", "full_time", "2.5"], separators=(",", ":")), self.seen + 47, self.seen + 94, '{"over":"1.9","under":"1.9"}'),
            )
        return lab.bet_alerts(self.db, "football", now or self.seen + 95)

    def test_a_bet_is_announced_once_with_what_to_take(self):
        found = self.text()
        self.assertEqual(len(found), 1)
        text = found[0]
        for part in ("PAPER BET B", "Football", "Home FC v Away FC", "Secret League", "Home win", "HKJC 2.12", "fair", "or better", "3 books", "Paper only. Not proven."):
            self.assertIn(part, text)
        self.assertNotIn("quote", text.lower())
        self.assertEqual(lab.bet_alerts(self.db, "football", self.seen + 142), [])
        self.assertEqual(self.db.execute("SELECT verdict FROM paper_calls").fetchall()[0][0], "Bet")

    def earlier_bet(self, side):
        lab.bet_alerts(self.db, "football", self.seen + 59)  # nothing yet, but the store is ready
        with self.db:
            self.db.execute("INSERT INTO paper_bets VALUES('football',?,?,'asian_handicap','0.5',?)", (EVENT, self.seen - 3000, side))

    def test_a_bet_against_an_earlier_bet_on_the_other_team_says_turn(self):
        self.earlier_bet("away")
        lines = self.text()[0].splitlines()
        at = datetime.fromtimestamp(self.seen - 3000, worker.UK).strftime("%H:%M")
        self.assertEqual(lines[:2], ["PAPER TURN B · Football", f"Market now against the {at} paper Bet: AH Away -0.5"])
        self.assertEqual(lines[-1], "Paper only. Not proven.")

    def test_a_bet_the_same_way_as_an_earlier_bet_stays_a_plain_bet(self):
        self.earlier_bet("home")
        self.assertEqual(self.text()[0].splitlines()[0], "PAPER BET B · Football")

    def test_a_bet_on_a_team_is_remembered_for_the_match(self):
        self.text()
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT event,market,side FROM paper_bets")], [(EVENT, "1x2", "home")])

    def test_alerts_follow_rule_v3(self):
        # The board's Bet is 2.5% above fair. With a higher bar it is a Watch and nothing is sent.
        with unittest.mock.patch.object(lab, "V3_EDGE", 0.03):
            self.assertEqual(self.text(), [])
        self.assertEqual(self.db.execute("SELECT verdict FROM paper_calls").fetchall()[0][0], "Watch")

    def test_the_alert_gives_the_v3_minimum_to_take(self):
        text = self.text()[0]
        fair = float(text.split("fair ")[1].split(" ")[0])
        self.assertAlmostEqual(float(text.split("take ")[1].split(" ")[0]), 1.02 * fair, delta=0.002)

    def test_a_book_that_left_the_line_is_not_announced(self):
        self.db.close()
        self.db = board(left_line=True)
        self.addCleanup(self.db.close)
        self.assertEqual(self.text(), [])
        self.assertNotEqual(self.db.execute("SELECT verdict FROM paper_calls").fetchall()[0][0], "Bet")

    def test_an_old_move_or_a_started_match_is_never_announced(self):
        self.assertEqual(self.text(now=self.seen + 601), [])
        self.assertEqual(lab.bet_alerts(self.db, "football", KICKOFF + 5), [])

    def test_the_away_handicap_takes_the_opposite_sign(self):
        self.assertEqual(lab.selection_text("football", "asian_handicap", "full_time", "-0.75", "away"), "AH Away +0.75")
        self.assertEqual(lab.selection_text("football", "asian_handicap", "full_time", "-0.75", "home"), "AH Home -0.75")
        self.assertEqual(lab.selection_text("football", "asian_handicap", "half_time", "0", "away"), "HT AH Away 0")
        self.assertEqual(lab.selection_text("basketball", "asian_handicap", "full_time", "7.5", "away"), "Spread Away -7.5")
        self.assertEqual(lab.selection_text("football", "totals", "full_time", "2.5", "under"), "Under 2.5")
        self.assertEqual(lab.selection_text("football", "1x2", "full_time", "", "draw"), "Draw")

    def test_sending_needs_the_private_chat_and_never_raises(self):
        with unittest.mock.patch.dict(lab.os.environ, {}, clear=True):
            self.assertFalse(lab.send_ops("x"))
        env = {"OPS_ALERT_TELEGRAM_BOT_TOKEN": "tok-secret", "OPS_ALERT_TELEGRAM_CHAT_ID": "-100"}
        with unittest.mock.patch.dict(lab.os.environ, env, clear=True), unittest.mock.patch.object(lab.requests, "post", side_effect=OSError("tok-secret")) as post:
            self.assertFalse(lab.send_ops("x"))
            self.assertEqual(post.call_args.kwargs["json"], {"chat_id": "-100", "text": "x", "disable_web_page_preview": True})


class AnnounceTests(unittest.TestCase):
    """The collector's hook: alerts go out after a scan and can never disturb it."""

    def setUp(self):
        self.db = board()
        self.addCleanup(self.db.close)
        worker.GREETED.clear()
        worker.GREETED.add(True)  # as in a worker that has already said it is on
        self.addCleanup(worker.GREETED.clear)

    def said(self, **patch):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with unittest.mock.patch.object(lab, "send_ops", **patch) as sent, redirect_stdout(out):
            worker.announce(self.db, T0)
            worker.announce(self.db, T0 + 47)
        return [c.args[0] for c in sent.call_args_list], out.getvalue().splitlines()

    def test_a_worker_says_once_that_alerts_are_on(self):
        worker.GREETED.clear()
        sent, log = self.said(return_value=True)
        at = datetime.fromtimestamp(T0, worker.UK).strftime("%H:%M")
        self.assertEqual(sent, [f"Odds Drop Desk: paper alerts are on (worker scanning from {at} UK). Football: money moves in the last 100 minutes, one per match. Paper only."])
        self.assertEqual(log, ["Paper Bet alerts: start message sent."])

    def test_a_start_message_that_does_not_arrive_shows_in_the_log_and_is_not_repeated(self):
        worker.GREETED.clear()
        sent, log = self.said(return_value=False)
        self.assertEqual((len(sent), log), (1, ["Paper Bet alerts: start message not delivered."]))

    def test_a_bet_that_does_not_arrive_is_counted_in_the_log(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with unittest.mock.patch.object(lab, "money_alerts", return_value=["a", "b"]), unittest.mock.patch.object(lab, "bet_alerts", return_value=["c"]), \
                unittest.mock.patch.object(lab, "send_ops", side_effect=[True, False, False]), redirect_stdout(out):
            worker.announce(self.db, T0)
        self.assertEqual(out.getvalue().splitlines(), ["Paper Bet alerts sent: 1.", "Paper Bet alerts not delivered: 2."])

    def test_football_follows_the_money_and_basketball_stays_on_v3(self):
        with unittest.mock.patch.object(lab, "money_alerts", return_value=["a", "b"]), unittest.mock.patch.object(lab, "bet_alerts", return_value=["c"]) as found, \
                unittest.mock.patch.object(lab, "send_ops", return_value=True) as sent:
            worker.announce(self.db, T0)
        self.assertEqual([c.args[1] for c in found.call_args_list], ["basketball"])
        self.assertEqual([c.args[0] for c in sent.call_args_list], ["a", "b", "c"])

    def test_a_failure_is_swallowed_and_names_no_match(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with unittest.mock.patch.object(lab, "bet_alerts", side_effect=ValueError("Home FC secret")), redirect_stdout(out):
            worker.announce(self.db, T0)
        self.assertEqual(out.getvalue().strip(), "Paper Bet alert skipped (ValueError).")

    def test_nothing_to_send_says_nothing(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with unittest.mock.patch.object(lab, "send_ops") as sent, redirect_stdout(out):
            worker.announce(self.db, T0)
        self.assertEqual((sent.call_count, out.getvalue()), (0, ""))


def move(event, at, market, side, period="full_time"):
    return {"sel": (event, KICKOFF, market, period, "", side), "detected": at}


class TurnTests(unittest.TestCase):
    """Does a move go against the last one on the same match? Asked after two alerts backed both teams."""

    def test_a_move_is_first_the_same_way_or_against_the_last_one(self):
        found = lab.turns([
            move(1, T0, "1x2", "home"),
            move(1, T0 + 20, "asian_handicap", "home"),  # the same burst, not a turn
            move(1, T0 + 1200, "asian_handicap", "home"),
            move(1, T0 + 3000, "asian_handicap", "away"),
            move(2, T0 + 3000, "1x2", "away"),
        ])
        self.assertEqual([found[n]["turn"][3:] for n in range(5)], [
            "first move on the match", "first move on the match", "same way as the last move",
            "against the last move", "first move on the match",
        ])
        self.assertEqual([found[n]["way"] for n in range(5)], ["home", "home", "home", "away", "away"])

    def test_hindsight_marks_the_moves_a_later_one_went_against(self):
        found = lab.turns([move(1, T0, "1x2", "home"), move(1, T0 + 3000, "asian_handicap", "away")])
        self.assertEqual([found[n]["later"][3:] for n in range(2)], ["a later move went the other way", "no later move the other way"])

    def test_a_move_the_other_way_in_the_last_hour_is_a_swing(self):
        found = lab.turns([
            move(1, T0, "1x2", "home"),
            move(1, T0 + 3000, "asian_handicap", "away"),  # 50 minutes after a home move
            move(1, T0 + 3000 + 4000, "asian_handicap", "away"),  # the home move is now over an hour old
        ])
        self.assertEqual([found[n]["swing"][3:] for n in range(3)], [
            "no move the other way in the last hour", "a move the other way in the last hour", "no move the other way in the last hour",
        ])

    def test_draws_totals_and_half_time_back_no_team(self):
        found = lab.turns([
            move(1, T0, "1x2", "draw"), move(1, T0, "totals", "under"), move(1, T0, "1x2", "home", "half_time"),
            move(1, T0 + 900, "1x2", "away"),
        ])
        self.assertEqual(sorted(found), [3])
        self.assertEqual(found[3]["turn"][3:], "first move on the match")

    def test_matches_with_bets_on_both_teams_are_counted(self):
        rows = [
            {"match": 1, "verdict": "Bet", "way": "home"}, {"match": 1, "verdict": "Bet", "way": "away"},
            {"match": 2, "verdict": "Bet", "way": "home"}, {"match": 2, "verdict": "Skip", "way": "away"},
            {"match": 3, "verdict": "Bet", "way": None},
        ]
        self.assertEqual(lab.both_sides(rows), (1, 2))

    def test_the_report_lists_both_bets_of_a_match_backed_both_ways(self):
        leg = dict(delay=60, verdict="Bet", grade="B", match=7, band="1.50 to 4.00", edge={m: 0.02 for m in lab.METHODS}, clv=None, profit=None)
        rows = [
            dict(leg, way="home", turn="1) first move on the match", taken=T0, sel=("1x2", "full_time", "", "home"), book="hkjc", odds=3.65, fair=3.585),
            dict(leg, way="away", turn="3) against the last move", taken=T0 + 3000, sel=("asian_handicap", "full_time", "0.75", "away"), book="sbobet", odds=2.12, fair=2.057),
        ]
        text = lab.section("Test", rows, False)
        self.assertIn("Matches with a Bet on a team: 1. With Bets on both teams: 1.", text)
        listed = [x for x in text if x.startswith("- match 7")]
        self.assertEqual(len(listed), 2)
        self.assertIn("asian_handicap 0.75 away at sbobet 2.12, fair 2.057, against the last move, against the close n/a", listed[1])

    def test_scored_moves_carry_the_turn(self):
        db = board()
        self.addCleanup(db.close)
        moves, runs, events = lab.gather(db, [])
        found = lab.waves_of(moves, "football")
        wanted = {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}
        rows, _ = lab.score(found, lab.timeline(runs, wanted), {EVENT: (2, 0)}, events, KICKOFF + 20000)
        self.assertEqual({(r["way"], r["turn"][3:], r["later"][3:]) for r in rows}, {("home", "first move on the match", "no later move the other way")})
        text = "\n".join(lab.section("Earlier", rows, True))
        self.assertIn("Against the last move on the match", text)
        self.assertIn("Matches with a Bet on a team: 1. With Bets on both teams: 0.", text)


class RangeTests(unittest.TestCase):
    def test_no_range_from_a_handful_of_matches(self):
        self.assertIsNone(lab.interval([("m%d" % i, 0.01) for i in range(7)]))

    def test_a_range_draws_whole_matches_and_repeats_exactly(self):
        pairs = [("m%d" % (i % 20), (i % 5 - 2) / 100) for i in range(200)]
        low, high = lab.interval(pairs)
        self.assertLess(low, high)
        self.assertEqual((low, high), lab.interval(pairs))


MONEY_BOOKS = ("crown", "sbobet", "nova88", "m8bet", "hkjc")


def money_store(steps, movers=4, kickoff=None, more=()):
    """A store with one football match. steps: (time, home goals better by, goals expected), the first a day's start.
    One reading brings every book. Only at T0, the move under test, do the first `movers` books follow 10 seconds apart, the others stay where they were."""
    kickoff = kickoff or T0 + 3600
    db = d.connect(":memory:")
    steam.connect(db)
    db.execute("INSERT INTO events(sport,event,league,home,away,kickoff,competition) VALUES('football',?,'lg','Home FC','Away FC',?,'Secret League')", (EVENT, kickoff))
    lines = [("asian_handicap", "-0.5"), ("asian_handicap", "-0.25"), ("totals", "2.5"), ("totals", "2.75"), ("1x2", "")]

    def prices(market, line, sup, total):
        sides = {"asian_handicap": ("home", "away"), "totals": ("over", "under"), "1x2": ("home", "draw", "away")}[market]
        p = [lab.chance_of(market, line, side, sup, total) if side != "draw" else None for side in sides]
        if market == "1x2":
            p[1] = 1 - p[0] - p[2]
        return {side: str(round(1 / (1.02 * x), 3)) for side, x in zip(sides, p)}

    with db:
        for n, book in enumerate(MONEY_BOOKS):
            for market, line in lines:
                series = json.dumps(["football", EVENT, kickoff, book, market, "full_time", line], separators=(",", ":"))
                mine = [(at + (10 * n if at == T0 else 0), prices(market, line, sup, total)) for i, (at, sup, total) in enumerate(steps) if i == 0 or n < movers]
                for i, (at, now_at) in enumerate(mine):
                    end = mine[i + 1][0] - 45 if i + 1 < len(mine) else kickoff - 30
                    db.execute("INSERT INTO chart_runs VALUES(?,?,?,?,1)", (series, at, end, json.dumps(now_at)))
                    if i:
                        for side, new in now_at.items():
                            old = mine[i - 1][1][side]
                            if old != new:
                                drop = 100 * (float(old) - float(new)) / float(old)
                                db.execute(
                                    "INSERT INTO moves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                    (at, "football", EVENT, kickoff, book, market, "full_time", line, side, "price", old, new, drop, at, at),
                                )
    return db


def tables(db):
    names = [r[1] for r in db.execute("PRAGMA table_info(moves)")]
    moves = [dict(zip(names, tuple(r))) for r in db.execute("SELECT * FROM moves")]
    return moves, [tuple(r) for r in db.execute("SELECT series,start,end_at,prices FROM chart_runs")]


class MoneyTests(unittest.TestCase):
    """Rule v4 (26 Dec 2026): one alert per match for the teams and one for the goals, on a new best of the day only."""

    START = (T0 - 9 * 3600, 0.4, 2.5)
    UP = (T0, 0.75, 2.5)

    def found(self, steps, now=T0 + 120, done=(), **kw):
        kickoff = kw.get("kickoff") or T0 + 3600
        db = money_store(steps, **kw)
        self.addCleanup(db.close)
        moves, runs = tables(db)
        # Judged at a time the match was read: one more receipt then.
        runs.append((json.dumps(["football", EVENT, kickoff, "macau", "totals", "half_time", "1"], separators=(",", ":")), now - 47, now, '{"over":"1.9","under":"1.9"}'))
        return lab.money_moves(moves, runs, kickoff, now, done)

    def test_neighbouring_lines_read_as_the_same_goals(self):
        for total in (2.2, 2.65, 3.1):
            for line in ("2.25", "2.5", "2.75"):
                self.assertAlmostEqual(lab.read_off(lab.total_curve(line), lab.TOTALS, lab.chance_of("totals", line, "over", 0, total)), total, delta=0.02)
        for sup in (-1.2, 0.0, 0.7):
            for line in ("-0.75", "0", "0.5"):
                self.assertAlmostEqual(lab.read_off(lab.handicap_curve(line, 2.5), lab.SUPS, lab.chance_of("asian_handicap", line, "home", sup, 2.5)), sup, delta=0.02)

    def test_the_path_follows_the_goals_through_a_change_of_line(self):
        books = {}
        for book in ("crown", "sbobet", "m8bet"):
            books["totals", book] = {"2.5": [(0.0, 100.0, lab.chance_of("totals", "2.5", "over", 0, 2.5))], "2.75": [(150.0, 400.0, lab.chance_of("totals", "2.75", "over", 0, 2.8))]}
            books["asian_handicap", book] = {"-0.5": [(0.0, 400.0, lab.chance_of("asian_handicap", "-0.5", "home", 0.4, 2.5))]}
        path = lab.match_path(books, [0, 50, 100, 150, 200, 400], [50, 200])
        self.assertAlmostEqual(path[0][2], 2.5, delta=0.02)
        self.assertAlmostEqual(path[1][2], 2.8, delta=0.02)

    def test_a_new_best_of_the_day_is_one_alert_not_one_per_line(self):
        found = self.found([self.START, self.UP])
        self.assertEqual([(s["subject"], s["sel"][5]) for s in found], [("team", "home")])
        self.assertGreater(found[0]["opened"], found[0]["fair"])
        self.assertAlmostEqual(found[0]["minimum"], 1.02 * found[0]["fair"], delta=0.002)

    def test_over_on_two_lines_is_one_alert(self):
        found = self.found([self.START, (T0, 0.4, 2.95)])
        self.assertEqual([(s["subject"], s["sel"][5]) for s in found], [("goals", "over")])

    def test_teams_and_goals_are_two_subjects(self):
        both = [self.START, (T0, 0.8, 3.0)]
        self.assertEqual({s["subject"] for s in self.found(both)}, {"team", "goals"})
        self.assertEqual({s["subject"] for s in self.found(both, done={"team"})}, {"goals"})

    def test_winning_back_a_drift_is_no_alert(self):
        # Home drifted from 0.4 to 0.1 in the morning and only comes back to where it was.
        self.assertEqual(self.found([self.START, (T0 - 5 * 3600, 0.1, 2.5), (T0, 0.4, 2.5)]), [])

    def test_a_drift_that_goes_on_past_the_start_is_still_no_alert(self):
        self.assertEqual(self.found([self.START, (T0 - 5 * 3600, 0.1, 2.5), (T0, 0.75, 2.5)]), [])

    def test_money_that_went_the_other_way_first_is_no_alert(self):
        # Away was backed in the morning, little enough to pass the drift check on its own.
        steps = [self.START, (T0 - 5 * 3600, 0.75, 2.5), (T0, 0.35, 2.5)]
        self.assertEqual(self.found(steps), [])

    @staticmethod
    def slide(start, first, last, steps=24):
        """Odds that creep, too slowly to count as a move themselves."""
        return [(start + 1200 * i, first + (last - first) * i / steps, 2.5) for i in range(1, steps + 1)]

    def test_each_reason_to_stay_quiet_works_on_its_own(self):
        begin = (T0 - 12 * 3600, 0.4, 2.5)
        morning = T0 - 11 * 3600
        # Home creeps down, then jumps past where the day began: a new best, no money the other way, but it had drifted.
        self.assertEqual(self.found([begin, *self.slide(morning, 0.4, 0.1), (T0, 0.75, 2.5)]), [])
        # Home creeps up, slides back a little and jumps, but not to a new best.
        up_and_back = [*self.slide(morning, 0.4, 0.75, 20), *self.slide(morning + 20 * 1200, 0.75, 0.6, 10)]
        self.assertEqual(self.found([begin, *up_and_back, (T0, 0.73, 2.5)]), [])
        # Home creeps up, away is backed in one go, then home jumps to a new best.
        self.assertEqual(self.found([begin, *self.slide(morning, 0.4, 0.8, 15), (T0 - 3 * 3600, 0.55, 2.5), (T0, 1.0, 2.5)]), [])
        # The same day without any of that is an alert.
        self.assertEqual(len(self.found([begin, *self.slide(morning, 0.4, 0.8, 15), (T0, 1.05, 2.5)])), 1)

    def test_three_books_are_not_enough(self):
        self.assertEqual(self.found([self.START, self.UP], movers=3), [])
        self.assertEqual(len(self.found([self.START, self.UP], movers=4)), 1)

    def test_only_the_last_hundred_minutes(self):
        for left, count in ((101 * 60, 0), (99 * 60, 1), (6 * 60, 1), (4 * 60, 0)):
            self.assertEqual(len(self.found([self.START, self.UP], kickoff=T0 + 120 + left)), count, left)

    def test_too_early_or_too_old_a_move(self):
        self.assertEqual(self.found([self.START, self.UP], now=T0 + 40), [])
        self.assertEqual(self.found([self.START, self.UP], now=T0 + 20 + 601), [])

    def test_an_hour_of_history_is_needed(self):
        self.assertEqual(self.found([(T0 - 3000, 0.4, 2.5), self.UP]), [])

    def live(self, steps, **kw):
        db = money_store(steps, **kw)
        self.addCleanup(db.close)
        return db

    def read_again(self, db, at):
        """The store as it is right after a reading at `at`: nothing later is known."""
        with db:
            db.execute("DELETE FROM chart_runs WHERE start>?", (at,))
            db.execute("DELETE FROM moves WHERE received>?", (at,))
            db.execute("UPDATE chart_runs SET end_at=? WHERE end_at>?", (at, at))

    def test_the_alert_goes_out_once_and_says_what_is_needed(self):
        db = self.live([self.START, self.UP])
        self.read_again(db, T0 + 120)
        found = lab.money_alerts(db, T0 + 125)
        self.assertEqual(len(found), 1)
        for part in ("PAPER MONEY MOVE · Football", "Home FC v Away FC · Secret League", "in 0h 57m", "take ", "Last 24h: fair ", "lowest of the day", "4 books moved", "Paper only. Not proven."):
            self.assertIn(part, found[0])
        self.assertNotIn("quote", found[0].lower())
        self.assertEqual(lab.money_alerts(db, T0 + 170), [])

    def test_a_handicap_alert_also_gives_the_match_odds(self):
        db = self.live([self.START, self.UP])
        self.read_again(db, T0 + 120)
        s = {"sel": (EVENT, T0 + 3600, "asian_handicap", "full_time", "-0.5", "home"), "fair": 1.8, "opened": 2.1, "minimum": 1.836, "books": 4, "median": 5.0, "detected": T0 + 30, "book": "crown", "odds": 1.8}
        text = lab.money_text(db, s, tables(db)[1], T0 + 120, T0 + 125)
        self.assertRegex(text, r"\nHome win: fair \d\.\d\d\n")

    def test_an_old_reading_is_not_announced(self):
        db = self.live([self.START, self.UP])
        self.read_again(db, T0 + 120)
        self.assertEqual(lab.money_alerts(db, T0 + 120 + lab.GRACE + 1), [])

    def test_the_lab_replays_what_the_alert_said(self):
        steps = [self.START, self.UP, (T0 + 1500, 0.95, 2.5)]
        db = self.live(steps)
        moves, runs = tables(db)
        # The match is read every 47 seconds: another line shows it.
        reads = [T0 + 47 * i for i in range(1, 70)]
        series = json.dumps(["football", EVENT, T0 + 3600, "macau", "totals", "half_time", "1"], separators=(",", ":"))
        runs += [(series, t, t, '{"over":"1.9","under":"1.9"}') for t in reads]
        signals, _ = lab.replay_money(moves, runs, {EVENT: (2, 0)}, T0 + 9000)
        self.assertEqual([s["subject"] for s in signals], ["team"], "the second push on the same team is not a second alert")
        self.assertGreater(signals[0]["went"], 0.02, "home got stronger again before kick-off")
        self.assertGreater(signals[0]["profit"], 0)
        with db:
            db.executemany("INSERT OR REPLACE INTO chart_runs VALUES(?,?,?,?,1)", [r for r in runs if r[0] == series])
        self.read_again(db, signals[0]["taken"])
        text = lab.money_alerts(db, signals[0]["taken"] + 5)
        self.assertIn(f"Fair {signals[0]['fair']:.2f} ", text[0])

    def test_a_match_without_a_close_is_not_scored(self):
        books, scans = lab.match_lines([], KICKOFF)
        self.assertIsNone(lab.kept_going(books, scans, KICKOFF, (EVENT, KICKOFF, "1x2", "full_time", "", "home"), 0.5))

    def test_the_report_keeps_the_test_matches_apart(self):
        row = {"match": EVENT, "went": 0.05, "profit": 0.9, "sel": (EVENT, KICKOFF, "1x2", "full_time", "", "home"), "taken": T0, "opened": 2.2, "fair": 2.0, "books": 4}
        text = "\n".join(lab.fourth_section([{**row, "kickoff": lab.V4_FROM - 1}, {**row, "kickoff": lab.V4_FROM}, {**row, "kickoff": lab.V4_FROM + 9}], [], {}))
        first, second = text.split("**Matches before that")
        self.assertIn("| v4 | 2 | 2 |", first)
        self.assertIn("| v4 | 1 | 1 |", second)
        self.assertEqual(datetime.fromtimestamp(lab.V4_FROM, worker.UK).strftime("%d %b %H:%M"), "26 Dec 15:00")


class WiringTests(unittest.TestCase):
    def test_every_collector_file_is_in_all_three_lists(self):
        flow = ROOT / ".github" / "workflows" / "odds-drop-day.yml"
        if not flow.exists():
            self.skipTest("the collector checks out its own files only")
        text = flow.read_text(encoding="utf8")
        for path in sorted((ROOT / "scripts").glob("odds_drop*.py")):
            self.assertEqual(text.count("/scripts/" + path.name + "\n"), 3, path.name)


class OpinionTests(unittest.TestCase):
    KICK = lab.OPINION_FROM + 7200

    def rows(self, books, result=(1, 0)):
        runs = [
            (json.dumps(["football", "e", self.KICK, book, "1x2", "full_time", ""]), self.KICK - 20000, self.KICK - 300, json.dumps(dict(zip(("home", "draw", "away"), odds))))
            for book, odds in books.items()
        ]
        return lab.opinions(runs, {"e": result}, self.KICK + 9000)

    def test_a_bigger_margin_alone_is_not_an_opinion(self):
        fair = (2.0, 4.0, 4.0)
        books = {b: [1 / (1 / o) ** (1 / 1.03) for o in fair] for b in ("crown", "sbobet", "m8bet")}
        books["macau"] = [1 / (1 / o) ** (1 / 1.12) for o in fair]
        self.assertLess(books["macau"][0], books["crown"][0])
        self.assertEqual(self.rows(books), [])

    def test_a_side_rated_higher_is_counted_and_paid_at_the_others_best(self):
        books = {b: [2.1, 3.3, 3.6] for b in ("crown", "sbobet", "m8bet")}
        books["crown"], books["macau"] = [2.15, 3.3, 3.5], [1.9, 3.3, 4.2]
        found = self.rows(books)
        self.assertEqual([(r["book"], r["won"], r["profit"]) for r in found if r["book"] == "macau"], [("macau", True, 1.15)])
        lost = [r for r in self.rows(books, (0, 0)) if r["book"] == "macau"]
        self.assertEqual((lost[0]["won"], lost[0]["profit"]), (False, -1.0))
        self.assertGreater(found[0]["own"], found[0]["said"])

    def test_three_other_books_are_needed_and_the_result(self):
        books = {"crown": [2.1, 3.3, 3.6], "sbobet": [2.1, 3.3, 3.6], "macau": [1.8, 3.4, 4.6]}
        self.assertEqual(self.rows(books), [])

    def test_the_table_counts_only_matches_after_it_was_registered(self):
        row = {"book": "macau", "match": "e", "kickoff": lab.OPINION_FROM, "own": 0.5, "said": 0.46, "won": True, "profit": 1.1}
        text = "\n".join(lab.opinion_section([row, {**row, "kickoff": lab.OPINION_FROM - 1}]))
        self.assertIn("| Macau | 1 | 46% | 50% | 100% | +54.0 (too few) | +110.0% (too few) |", text)
        self.assertIn("| Crown | 0 |", text)


class BookCheckTests(unittest.TestCase):
    """Does a book whose odds jump up and back flatter the record? (29 Dec 2026)"""

    def test_odds_that_were_under_the_minimum_minutes_before_jumped_back(self):
        runs = [(0, 500, {"home": 2.27}), (560, 900, {"home": 2.54})]
        self.assertTrue(lab.jumped_back(runs, "home", 900, 2.35))
        self.assertFalse(lab.jumped_back(runs, "home", 500 + lab.JUMP + 1, 2.35))
        self.assertFalse(lab.jumped_back(runs, "home", 900, 2.20))
        self.assertFalse(lab.jumped_back([(560, 900, {"home": 2.54})], "home", 900, 2.35))
        # Odds seen only later say nothing about before.
        self.assertFalse(lab.jumped_back([(0, 900, {"home": 2.54}), (960, 1200, {"home": 2.27})], "home", 900, 2.35))

    def test_how_long_the_odds_stayed_at_the_minimum_or_better(self):
        runs = [(0, 1000, {"home": 2.54}), (1060, 1200, {"home": 2.40}), (1260, 2000, {"home": 2.27})]
        scans = [0, 500, 1000, 1060, 1200, 1260, 2000]
        self.assertEqual(lab.lasted(runs, "home", 500, 2.35, scans, 9000), 760)
        self.assertEqual(lab.lasted(runs, "home", 500, 2.45, scans, 9000), 560)
        # Still there at the last reading before kick-off.
        self.assertIsNone(lab.lasted(runs, "home", 500, 2.20, scans, 9000))
        self.assertIsNone(lab.lasted(runs, "home", 500, 2.35, scans, 1250))
        # Gone from the line altogether.
        self.assertEqual(lab.lasted([(0, 600, {"home": 2.54})], "home", 500, 2.35, [0, 500, 600, 700], 9000), 200)

    def test_leaving_a_book_out_takes_its_moves_and_its_odds(self):
        moves = [{"book": "m8bet"}, {"book": "crown"}]
        runs = [(json.dumps(["football", EVENT, KICKOFF, b, "totals", "full_time", "2.5"]), 0, 1, "{}") for b in ("m8bet", "crown")]
        kept, held = lab.without_book(moves, runs, "m8bet")
        self.assertEqual(kept, [{"book": "crown"}])
        self.assertEqual(held, runs[1:])

    def test_the_section_splits_bets_and_alerts(self):
        def bet(book, jumped, last, profit):
            return {
                "delay": 60, "verdict": "Bet", "verdict3": "Bet", "book": book, "match": EVENT, "kickoff": KICKOFF, "jumped": jumped, "lasted": last,
                "clv": {m: 0.02 for m in lab.METHODS}, "profit": profit,
            }

        def alert(event, went):
            return {"match": event, "kickoff": KICKOFF, "subject": "goals", "went": went, "profit": 1.0}

        text = "\n".join(
            lab.book_section(
                "m8bet", [bet("m8bet", True, 40, 1.0), bet("crown", False, None, -1.0)], [bet("crown", False, None, -1.0)],
                [alert("a", 0.02), alert("b", -0.05)], [alert("a", 0.02), alert("c", 0.01)],
            )
        )
        self.assertIn("| M8bet | 1 | 1 | 1 | 0m 40s |", text)
        self.assertIn("| Crown | 1 | 0 | 0 | stayed to kick-off |", text)
        self.assertIn("| Alerts that needed M8bet | 1 | 1 | -5.0%", text)
        self.assertIn("| Alerts that did not | 1 | 1 | +2.0%", text)
        self.assertIn("| New ones without M8bet | 1 | 1 | +1.0%", text)
        self.assertNotIn(EVENT, text)


if __name__ == "__main__":
    unittest.main()
