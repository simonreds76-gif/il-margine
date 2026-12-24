"""Match odds for the website: right match, right bookmaker, never stale, never a feed error. No network."""
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match_odds_board as mo

NOW = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
KO = NOW + timedelta(hours=5)
CLUBS = json.loads(mo.CLUBS.read_text(encoding="utf-8"))
PL = CLUBS["leagues"]["premier-league"]


def rows(event=7, read=NOW - timedelta(minutes=20), **books):
    out = []
    for book, odds in books.items():
        for side, value in zip(mo.SIDES, odds):
            out.append(dict(event_id=event, bookmaker_slug=book.replace("_", "-"), market="1x2", outcome=side, decimal_odds=value,
                            opening_decimal_odds=value * 1.25, is_live=False, updated_at=mo.stamp(read)))
    return out


BASE = dict(bet365=(2.0, 3.5, 3.9), skybet=(2.05, 3.4, 3.8), betfred=(1.95, 3.6, 3.75), pinnacle=(2.04, 3.55, 3.95))


class Feed:
    def __init__(self, odds, events=None):
        self.odds, self.calls = odds, []
        self.events = events or {1: [dict(id=7, league_id=1, status="upcoming", event_date=KO.isoformat(), home_team_id=18, away_team_id=17)]}

    def __call__(self, path, params):
        self.calls.append((path, params))
        if "events" in path:
            found = self.events.get(params["league_id"], [])
            return (200, dict(results=found, next=None)) if found is not None else (503, {})
        found = self.odds.get(params["event_id"])
        return (200, dict(results=found, next=None)) if found is not None else (503, {})


class Pricing(unittest.TestCase):
    def test_best_odds_per_outcome_with_the_bookmaker_that_offers_them(self):
        got = mo.price_match(rows(**BASE), 7, KO, NOW)
        self.assertEqual([side[0] for side in got["top"]], [dict(odds=2.05, book="Sky Bet"), dict(odds=3.6, book="Betfred"), dict(odds=3.9, book="Bet365")])
        self.assertEqual(got["books"], 3)
        self.assertAlmostEqual(sum(got["chance"]), 1, places=3)
        self.assertEqual(got["move"], [-20.0, -20.0, -20.0])

    def test_the_reference_book_is_never_offered_or_named(self):
        text = json.dumps(mo.price_match(rows(**dict(BASE, pinnacle=(2.3, 3.9, 4.4))), 7, KO, NOW))
        self.assertNotIn("innacle", text)
        self.assertNotIn("2.3", text)

    def test_foreign_or_unknown_books_are_ignored(self):
        got = mo.price_match(rows(**BASE, bet365it=(2.6, 4.4, 5.0), onexbet=(2.7, 4.5, 5.2)), 7, KO, NOW)
        self.assertEqual(got["top"][0][0]["odds"], 2.05)

    def test_a_feed_error_far_above_the_market_is_not_the_best_odds(self):
        got = mo.price_match(rows(**dict(BASE, betfair=(2.0, 3.5, 39.0))), 7, KO, NOW)
        self.assertEqual(got["top"][2][0]["odds"], 3.9)

    def test_three_best_odds_that_guarantee_a_profit_are_not_believed(self):
        self.assertIsNone(mo.price_match(rows(bet365=(2.6, 3.5, 3.9), skybet=(2.05, 4.4, 3.8), betfred=(1.95, 3.6, 4.9)), 7, KO, NOW))

    def test_a_book_missing_one_outcome_is_left_out(self):
        got = mo.price_match(rows(**BASE) + rows(betvictor=(2.5, 3.5, 3.9))[:2], 7, KO, NOW)
        self.assertEqual(got["top"][0][0]["odds"], 2.05)

    def test_old_odds_are_dropped_and_the_limit_tightens_near_kick_off(self):
        old = rows(read=NOW - timedelta(hours=2), **BASE)
        self.assertIsNotNone(mo.price_match(old, 7, KO, NOW))
        self.assertIsNone(mo.price_match(old, 7, NOW + timedelta(hours=2), NOW))
        self.assertIsNone(mo.price_match(rows(read=NOW - timedelta(hours=9), **BASE), 7, NOW + timedelta(days=4), NOW))

    def test_too_few_bookmakers_shows_nothing(self):
        self.assertIsNone(mo.price_match(rows(bet365=(2.0, 3.5, 3.9), pinnacle=(2.0, 3.5, 3.9)), 7, KO, NOW))

    def test_odds_for_another_match_stop_the_read(self):
        with self.assertRaises(ValueError):
            mo.price_match(rows(event=8, **BASE), 7, KO, NOW)


class Board(unittest.TestCase):
    def test_matches_are_keyed_by_our_club_ids(self):
        board, report = mo.build(Feed({7: rows(**BASE)}), CLUBS, NOW)
        match = board["matches"][0]
        self.assertEqual((match["league"], match["home"], match["away"]), ("premier-league", PL["clubs"]["18"]["club"], PL["clubs"]["17"]["club"]))
        self.assertEqual(report["priced"], 1)

    def test_started_postponed_replaced_and_unknown_matches_are_not_priced(self):
        good = dict(id=7, league_id=1, status="upcoming", event_date=KO.isoformat(), home_team_id=18, away_team_id=17)
        events = [dict(good, status="live"), dict(good, status="postponed"), dict(good, replaced_by=9), dict(good, home_team_id=999999),
                  dict(good, event_date=(NOW - timedelta(minutes=1)).isoformat()), dict(good, league_id=4)]
        board, report = mo.build(Feed({7: rows(**BASE)}, {1: events}), CLUBS, NOW)
        self.assertEqual(board["matches"], [])
        self.assertEqual(report["unknown_clubs"], 1)

    def test_a_failed_read_keeps_the_last_odds_only_while_they_are_fresh(self):
        first, _ = mo.build(Feed({7: rows(**BASE)}), CLUBS, NOW)
        later, report = mo.build(Feed({}), CLUBS, NOW + timedelta(minutes=15), first["matches"])
        self.assertEqual(later["matches"], first["matches"])
        self.assertEqual((report["failed"], report["kept"]), (1, 1))
        self.assertEqual(mo.build(Feed({}), CLUBS, NOW + timedelta(hours=4), first["matches"])[0]["matches"], [])

    def test_a_rate_limit_from_the_feed_is_a_failed_read_not_a_crash(self):
        feed = Feed({7: rows(**BASE)})
        def limited(path, params):
            if "odds" in path:
                raise mo.SourceError("Rate limited")
            return feed(path, params)
        self.assertEqual(mo.build(limited, CLUBS, NOW)[1]["failed"], 1)

    def test_all_96_clubs_have_one_id_each(self):
        clubs = [c["club"] for league in CLUBS["leagues"].values() for c in league["clubs"].values()]
        self.assertEqual((len(clubs), len(set(clubs))), (96, 96))

    def test_runs_every_time_near_a_match_and_hourly_otherwise(self):
        def board(hours, minutes):
            return dict(checkedAt=mo.stamp(NOW - timedelta(minutes=minutes)), matches=[dict(kickoff=mo.stamp(NOW + timedelta(hours=hours)))])
        self.assertTrue(mo.due({}, NOW))
        self.assertTrue(mo.due(board(5, 14), NOW))
        self.assertFalse(mo.due(board(5, 5), NOW))
        self.assertFalse(mo.due(board(90, 30), NOW))
        self.assertTrue(mo.due(board(90, 56), NOW))


if __name__ == "__main__":
    unittest.main()
