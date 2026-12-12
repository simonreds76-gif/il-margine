from collections import Counter
from copy import deepcopy
from unittest import TestCase

from fable_checks.oddsdirect_shadow_inputs import odds_observations, ODDSDIRECT_SOURCE
from fable_checks.price_identity_shadow import unique_observations


def capture():
    return {
        "source": "oddsdirect_bet365", "captured_at": "2026-12-11T18:45:00Z",
        "fixture": {"fixture_id": "55", "competition": "Germany Bundesliga I",
                    "kickoff": "2026-12-11T19:30:00Z", "home": "Hamburg", "away": "Schalke"},
        "rows": [{"fixture_id": "55", "id": "123", "market_key": "player_shots",
                  "market": "Player Shots", "period": "ft", "name": "Alex",
                  "player": {"name": "Alex"}, "odds": 2.3, "line": 2.0, "team": "home", "suspended": False}],
    }


class OddsDirectPrices(TestCase):
    def test_ladder_selection_uses_actual_capture_and_has_no_player_id(self):
        rows = list(odds_observations(capture(), "bundesliga", Counter()))
        self.assertEqual(len(rows), 1)
        q = rows[0]
        self.assertEqual((q["source"], q["market"], q["side"], q["line"], q["club_text"]),
                         (ODDSDIRECT_SOURCE, "shots", "over", 1.5, "Hamburg"))
        self.assertEqual((q["captured_at"], q["offset_minutes"], q["source_player"]),
                         ("2026-12-11T18:45:00Z", -45, None))
        self.assertNotIn("price_ts", q)

    def test_market_and_contract_must_be_supported(self):
        data = capture()
        row = data["rows"][0]
        for edits in ({"line": 1.5}, {"line": True}, {"name": "under 2"},
                      {"period": "first_half"}, {"market": "Team Total"},
                      {"market_key": "player_shot_type"}, {"suspended": True}, {"team": "Neutral"}):
            with self.subTest(edits=edits):
                sample = deepcopy(data)
                sample["rows"] = [dict(row, **edits)]
                self.assertFalse(list(odds_observations(sample, "bundesliga", Counter())))

    def test_sides_and_archive_identity_are_checked(self):
        data = capture()
        data["rows"][0]["team"] = None
        self.assertIsNone(next(odds_observations(data, "bundesliga", Counter()))["club_text"])
        data["rows"][0]["fixture_id"] = "other"
        counts = Counter()
        self.assertFalse(list(odds_observations(data, "bundesliga", counts)))
        self.assertEqual(counts["fixture-mismatch"], 1)
        for edits, league in (({"source":"moviodds"}, "bundesliga"), ({}, "epl")):
            with self.assertRaises(ValueError):
                list(odds_observations(dict(data, **edits), league, Counter()))

    def test_feeds_do_not_deduplicate_against_each_other(self):
        q = next(odds_observations(capture(), "bundesliga", Counter()))
        rows, counts = unique_observations([q, q, {**q, "source":"moviodds_bet365"}])
        self.assertEqual(len({row["key"] for row in rows}), 2)
        self.assertEqual(counts["duplicates"], 1)

    def test_late_quote_is_rejected_by_existing_filter(self):
        data = capture()
        data["captured_at"] = data["fixture"]["kickoff"]
        rows, counts = unique_observations(odds_observations(data, "bundesliga", Counter()))
        self.assertFalse(rows)
        self.assertEqual(counts["late_rows"], 1)

    def test_other_prop_ladders_keep_separate_market_contracts(self):
        expected = [
            ("player_shots_on_target", "Player Shots on Target", "shots_on_target"),
            ("player_fouls_cards", "Player Fouls Committed", "fouls_committed"),
            ("player_fouled", "Player To Be Fouled", "fouls_won"),
            ("player_tackles", "Player Tackles", "tackles"),
        ]
        data = capture()
        original = data["rows"][0]
        data["rows"] = [dict(original, market_key=key, market=label) for key, label, _ in expected]
        rows = list(odds_observations(data, "bundesliga", Counter()))
        self.assertEqual([q["market"] for q in rows], [category for _, _, category in expected])

    def test_direct_book_dispute_blocks_match_without_player_id_claim(self):
        from fable_checks.price_identity_shadow import Index
        from football_identity_review import fingerprint
        person = {"name": "Alex", "status": "confirmed", "ids": {"feed": 81},
                  "clubs": [{"club": "H", "from": "2026-09-01", "status": "confirmed"}]}
        people = {"P": person}
        link = dict(source=ODDSDIRECT_SOURCE, source_id=None, player=None, name="Alex", club="H",
                    reason="absent-from-sheet", kickoff="2026-12-11T19:30:00Z")
        sheet = {"H": [(81, "Alex Junior")], "A": [(82, "Another Player")]}
        self.assertEqual(Index(people, set()).match(link, sheet)[:2], ("P", "H"))
        for source in ("bet365", ODDSDIRECT_SOURCE):
            blocked = {fingerprint("P", "spelling", source, "Alex", "H")}
            self.assertEqual(Index(people, blocked).match(link, sheet)[2], "disputed-link")
