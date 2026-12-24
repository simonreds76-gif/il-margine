"""Bookmaker margins from the odds the match board already reads: one reading per match, no odds published. No network."""
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bookmaker_margins as bm
import match_odds_board as mo
from test_match_odds_board import BASE, CLUBS, KO, NOW, Feed, rows


class Reading(unittest.TestCase):
    def test_margin_is_how_far_the_three_prices_go_above_100(self):
        got = bm.reading(rows(**dict(BASE, bet365=(2.0, 4.0, 3.2))), 7, KO, NOW)
        self.assertAlmostEqual(got["Bet365"][0], (1 / 2 + 1 / 4 + 1 / 3.2 - 1) * 100, places=2)

    def test_best_price_counts_ties_for_everyone_who_had_it(self):
        got = bm.reading(rows(bet365=(2.0, 3.5, 3.9), skybet=(2.0, 3.4, 3.8), betfred=(1.9, 3.6, 3.7)), 7, KO, NOW)
        self.assertEqual({book: found[1] for book, found in got.items()}, {"Bet365": 2, "Sky Bet": 1, "Betfred": 1})

    def test_the_reference_book_foreign_books_and_stale_odds_are_left_out(self):
        got = bm.reading(rows(**BASE, bet365it=(3.0, 5.0, 6.0)) + rows(read=NOW - timedelta(hours=5), ladbrokes=(3.0, 5.0, 6.0)), 7, KO, NOW)
        self.assertEqual(set(got), {"Bet365", "Sky Bet", "Betfred"})

    def test_a_feed_error_does_not_become_a_low_margin(self):
        got = bm.reading(rows(**dict(BASE, betfair=(2.0, 3.5, 39.0))), 7, KO, NOW)
        self.assertNotIn("Betfair", got)

    def test_too_few_bookmakers_is_no_reading(self):
        self.assertEqual(bm.reading(rows(bet365=(2.0, 3.5, 3.9), skybet=(2.0, 3.5, 3.9)), 7, KO, NOW), {})


    def test_three_prices_read_at_different_times_are_not_one_margin(self):
        mixed = rows(ladbrokes=(2.0, 3.5, 3.8))
        mixed[0]["updated_at"] = mo.stamp(NOW - timedelta(minutes=40))
        got = bm.reading(rows(**BASE) + mixed, 7, KO, NOW)
        self.assertNotIn("Ladbrokes", got)
        self.assertIn("Bet365", got)


class Record(unittest.TestCase):
    def book(self, count, start=0, league="premier-league", **margins):
        found = {}
        for i in range(start, start + count):
            found[str(i)] = dict(league=league, kickoff=mo.stamp(NOW + timedelta(hours=i)), at=mo.stamp(NOW), books={name.replace("_", " "): value for name, value in margins.items()})
        return found

    def test_each_match_counts_once_with_its_last_reading_before_kick_off(self):
        state = {}
        bm.note(state, 7, "premier-league", KO, {"Bet365": [6.0, 1]}, NOW)
        bm.note(state, 7, "premier-league", KO, {"Bet365": [5.0, 2]}, NOW + timedelta(hours=1))
        bm.note(state, 7, "premier-league", KO, {"Bet365": [1.0, 3]}, KO + timedelta(minutes=1))
        bm.note(state, 7, "premier-league", KO, {}, NOW + timedelta(hours=2))
        self.assertEqual(state["7"]["books"], {"Bet365": [5.0, 2]})

    def test_a_reading_days_before_the_match_does_not_count(self):
        state = {}
        bm.note(state, 7, "premier-league", KO, {"Bet365": [9.0, 0]}, KO - timedelta(hours=25))
        self.assertEqual(state, {})
        bm.note(state, 7, "premier-league", KO, {"Bet365": [5.0, 2]}, KO - timedelta(hours=23))
        self.assertEqual(state["7"]["at"], mo.stamp(KO - timedelta(hours=23)))

    def test_readings_saved_under_the_old_rule_are_dropped(self):
        old = self.book(3, Bet365=[5.0, 1])
        for match in old.values():
            del match["at"]
        new = self.book(2, 10, Bet365=[5.0, 1])
        class Store:
            def get(self, name):
                return dict(schema=1, matches={**old, **new})
        self.assertEqual(set(bm.load(Store())), {"10", "11"})

    def test_order_averages_and_best_price_share(self):
        out = bm.summary(self.book(10, Bet365=[5.0, 1], Sky_Bet=[7.0, 0], Betfred=[6.0, 2]), NOW)
        self.assertEqual([(b["book"], b["margin"], b["best"]) for b in out["groups"]["all"]["books"]], [("Bet365", 5.0, 33), ("Betfred", 6.0, 67), ("Sky Bet", 7.0, 0)])
        self.assertEqual(out["groups"]["all"]["matches"], 10)

    def test_a_book_seen_in_few_of_the_matches_is_not_ranked(self):
        state = {**self.book(10, Bet365=[5.0, 1], Sky_Bet=[7.0, 0], Betfred=[6.0, 2]), **self.book(4, 20, Bet365=[5.0, 1], Grosvenor=[2.0, 3], Sky_Bet=[7.0, 0])}
        self.assertNotIn("Grosvenor", [b["book"] for b in bm.summary(state, NOW)["groups"]["all"]["books"]])

    def test_books_with_different_matches_are_compared_on_the_same_matches(self):
        # Sky Bet missed the dear matches. Its own average is lower, but it was dearer every time both priced one.
        cheap = self.book(12, Bet365=[4.0, 1], Sky_Bet=[4.5, 0], Betfred=[4.2, 0])
        dear = self.book(4, 20, Bet365=[8.0, 1], Betfred=[8.4, 0], Ladbrokes=[8.2, 0])
        order = [b["book"] for b in bm.summary({**cheap, **dear}, NOW)["groups"]["all"]["books"]]
        self.assertLess(order.index("Bet365"), order.index("Sky Bet"))

    def test_old_matches_leave_and_small_leagues_stay_hidden(self):
        state = {**self.book(10, Bet365=[5.0, 1], Sky_Bet=[7.0, 0], Betfred=[6.0, 2]), **self.book(3, 40, "serie-a", Bet365=[5.0, 1], Sky_Bet=[7.0, 0], Betfred=[6.0, 2])}
        state["old"] = dict(league="serie-a", kickoff=mo.stamp(NOW - timedelta(days=bm.WINDOW + 1)), books={"Bet365": [1.0, 3]})
        out = bm.summary(state, NOW)
        self.assertEqual(set(out["groups"]), {"all", "premier-league"})
        self.assertNotIn("old", state)
        self.assertEqual(out["groups"]["all"]["matches"], 13)

    def test_nothing_published_holds_an_odd_or_names_the_reference(self):
        margins = {}
        board, _ = mo.build(Feed({7: rows(**BASE)}), CLUBS, NOW, margins=margins)
        self.assertEqual(set(margins["7"]["books"]), {"Bet365", "Sky Bet", "Betfred"})
        text = json.dumps(bm.summary(margins, NOW))
        self.assertNotIn("innacle", text)
        self.assertNotIn("odds", text)

    def test_the_board_is_the_same_with_and_without_the_margins(self):
        self.assertEqual(mo.build(Feed({7: rows(**BASE)}), CLUBS, NOW)[0], mo.build(Feed({7: rows(**BASE)}), CLUBS, NOW, margins={})[0])


if __name__ == "__main__":
    unittest.main()
