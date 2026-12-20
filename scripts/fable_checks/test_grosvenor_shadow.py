import unittest
from collections import Counter

from fable_checks.direct_book_shadow import audit
from fable_checks.grosvenor_shadow import Adapter, observations
from fable_checks.test_direct_book_shadow import replay


def sample(**changes):
    return dict(dict(source="grosvenor-kambi", book="Grosvenor", event="e", league="epl",
                     kickoff="2026-12-02T15:00:00Z", home_text="Home", away_text="Away",
                     team=None, name="Joe Smith", outcome_id="1", market="shots", line=1.5,
                     direction="over", price=2, captured="2026-12-02T14:00:00Z",
                     price_changed_at="2026-12-02T13:00:00Z", suspended=False, stale=False), **changes)


class Clubs:
    def find(self, league, name):
        return {"Home": {"H"}, "Away": {"A"}, "Ambiguous": {"H", "B"}}.get(name, set()) if league == "epl" else set()


class Grosvenor(unittest.TestCase):
    def setUp(self):
        self.replay = replay()
        self.adapter = Adapter(self.replay, Clubs())

    def report(self, *raw):
        return audit(self.replay, self.adapter.bound(observations(raw, Counter())))

    def test_same_club_spelling_claimed_by_two_players_on_different_sheets_is_held(self):
        from fable_checks.test_price_identity_shadow import person
        self.replay.index.people["R"] = person(3, "J. Smith")
        self.replay.index.native[3].add("R")
        self.adapter = Adapter(self.replay, Clubs())
        second = "2026-12-03T15:00:00Z"
        self.replay.games[second, "H", "A"] = dict(id="g", sheet={"H": [(3, "J. Smith")], "A": [(2, "Other")]})
        self.replay.checks["g", "shots"] = "agree"
        p = self.report(sample(name="J. Smith"), sample(name="J. Smith", event="e2", kickoff=second))
        self.assertEqual(p["accepted"]["before"]["unresolved"], {"spelling-collision": 2})
        self.assertEqual(p["accepted"]["after"]["with_id"], 0)

    def test_exact_before_alias_after_and_selection_id_never_a_player_id(self):
        p = self.report(sample(name="J. Smith"), sample(), sample(name="Absent"))
        self.assertEqual(p["accepted"]["before"]["with_result"], 1)
        self.assertEqual(p["accepted"]["after"]["with_id"], 2)
        self.assertEqual(p["accepted"]["after"]["result_pairs"], 1)

    def test_repeated_polls_preserved_exact_duplicates_collapsed_and_conflicts_held(self):
        rows = [sample(), sample(outcome_id="99"), sample(direction="under"),
                sample(captured="2026-12-02T14:05:00Z"), sample(line=2.5), sample(line=2.5, price=3)]
        self.assertEqual(self.report(*rows)["all"]["quotes"], 3)

    def test_no_other_feeds_suspended_stale_or_forward_dated_prices(self):
        self.assertEqual(self.report(sample(source="statshub"), sample(suspended=True),
            sample(stale=True), sample(price_changed_at="2026-12-02T14:01:00Z"))["all"]["quotes"], 0)

    def test_exact_fixture_and_club_scope_required(self):
        rows = [sample(home_text="Ambiguous"), sample(league="other"),
                sample(kickoff="2026-12-02T15:01:00Z"), sample(team="Away")]
        for q in rows:
            self.assertEqual(self.report(q)["all"]["after"]["with_id"], 0)

    def test_sheet_and_market_check_required(self):
        self.replay.checks["f", "shots"] = "differ"
        self.assertEqual(self.report(sample())["accepted"]["quotes"], 0)
        self.replay.checks["f", "shots"] = "agree"
        next(iter(self.replay.games.values()))["sheet"] = None
        self.assertEqual(self.report(sample())["all"]["after"]["with_id"], 0)
