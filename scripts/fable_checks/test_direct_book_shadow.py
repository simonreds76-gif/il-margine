"""Frozen PC research inputs only."""
import unittest

from fable_checks.price_identity_shadow import Index
from fable_checks.test_price_identity_shadow import person
from fable_checks.direct_book_shadow import Replay, audit


def offer(**overrides):
    return dict(dict(source="paddy-power", book="Paddy Power", key="q", event="e",
                     fixture="f", kickoff="2026-12-02T15:00:00Z", home="H", away="A",
                     captured="2026-12-02T14:00:00Z", name="Joe Smith", stated_club=None,
                     market="shots", line=1.5, direction="over", price=2, conflict=0,
                     player=None, club=None, rule="absent-from-sheet"), **overrides)


def replay():
    player = person(1, "Joe Smith")
    index = Index({"P": player}, set())
    clubs = {"H": {"ids": {"feed": 10}}, "A": {"ids": {"feed": 20}}}
    games = {("2026-12-02T15:00:00Z", "H", "A"):
             dict(id="f", sheet={"H": [(1, "J. Smith")], "A": [(2, "Other")]})}
    return Replay(index, clubs, games, {("f", "shots"): "agree"},
                  {("f", "shots", "P", 1, 10): (90, 0)})


class Direct(unittest.TestCase):
    def test_probable_spelling_cannot_leak_across_books(self):
        r = replay()
        r.index.people["P"]["spellings"] = [dict(text="Joe S", source="paddy-power",
            status="probable", club="H", first_seen="2026-11-01")]
        self.assertEqual(r.compare(offer(name="Joe S"))["after"], "P")
        self.assertFalse(r.compare(offer(name="Joe S", source="ladbrokes", book="Ladbrokes"))["after"])

    def test_zero_result_counts_once_per_pair_and_each_quote_counts(self):
        rows = [offer(), offer(key="q2", direction="under"), offer(key="q3", fixture=None)]
        report = audit(replay(), rows)
        self.assertEqual(report["all"]["quotes"], 3)
        self.assertEqual(report["accepted"]["quotes"], 2)
        self.assertEqual(report["accepted"]["before"]["with_id"], 0)
        self.assertEqual(report["accepted"]["after"]["with_result"], 2)
        self.assertEqual(report["accepted"]["after"]["result_pairs"], 1)

    def test_wrong_team_market_fixture_or_unverified_sheet_cannot_supply_result(self):
        for changes in [dict(stated_club="A"), dict(market="fouls_won"),
                        dict(fixture="other"), dict(home="A", away="H")]:
            self.assertEqual(replay().compare(offer(**changes))["value"], "")
        r = replay()
        next(iter(r.games.values()))["error"] = "held-sheet"
        self.assertFalse(r.compare(offer())["after"])

    def test_no_result_for_zero_minutes_wrong_native_side_or_bad_totals(self):
        r = replay()
        for team, minutes in [(10, 0), (20, 90)]:
            r.facts = {("f", "shots", "P", 1, team): (minutes, 1)}
            self.assertEqual(r.compare(offer())["value"], "")
        r = replay()
        r.checks["f", "shots"] = "differ"
        self.assertEqual(r.compare(offer())["value"], "")

    def test_preserve_approved_near_matches_and_hold_disputes(self):
        old = offer(player="P", club="H", rule="repeated-near-match", name="J Smith")
        row = replay().compare(old)
        self.assertEqual((row["before"], row["after"], row["old_value"], row["value"]), ("P", "P", 0, 0))
        self.assertFalse(replay().compare(offer(rule="unmapped-or-held-player"))["after"])

    def test_late_conflicting_or_invalid_prices_do_not_enter_denominator(self):
        rows = [offer(captured=offer()["kickoff"]), offer(conflict=1), offer(price=1), offer(captured="bad")]
        self.assertEqual(audit(replay(), rows)["all"]["quotes"], 0)
