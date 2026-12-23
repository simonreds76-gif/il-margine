from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "club-penalty-review-alert.py"
SPEC = importlib.util.spec_from_file_location("club_penalty_review_alert", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def row(priority="high", taker="New Taker"):
    return {
        "date": "2026-08-17",
        "league": "epl",
        "team": "Example FC",
        "opponent": "Other FC",
        "actual_taker": taker,
        "review_priority": priority,
        "review_type": "unexpected_taker",
        "event_result": "scored",
        "primary_pre_match": "Filed Taker",
        "secondary_pre_match": "Second Taker",
        "tertiary_pre_match": "Third Taker",
        "actual_role_pre_match": "none",
        "minute": "57",
        "actual_taker_match_status": "Yes - bench, on 53'",
        "primary_on_pitch_at_penalty": "No - bench, on 87'",
        "secondary_on_pitch_at_penalty": "No - suspended",
        "tertiary_on_pitch_at_penalty": "No - unavailable",
    }


class ClubPenaltyReviewAlertTests(unittest.TestCase):
    def test_new_actionable_rows_excludes_existing_and_low_priority(self):
        previous = [row(taker="Existing Taker")]
        current = [row(taker="Existing Taker"), row(priority="low", taker="Expected Taker"), row(taker="New Taker")]
        result = MODULE.new_actionable_rows(current, previous)
        self.assertEqual([item["actual_taker"] for item in result], ["New Taker"])

    def test_low_priority_row_is_actionable_for_conditional_hierarchy(self):
        candidate = row(priority="low", taker="Conditional Candidate")
        result = MODULE.new_actionable_rows(
            [candidate],
            [],
            {"epl|examplefc": "conditional"},
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["public_hierarchy_status"], "conditional")

    def test_durable_alert_state_blocks_ticket_after_report_window_changes(self):
        candidate = row(taker="Already Alerted")
        result = MODULE.new_actionable_rows(
            [candidate],
            [],
            {},
            {MODULE.row_identity(candidate)},
        )
        self.assertEqual(result, [])

    def test_alert_state_round_trip(self):
        candidate = row(taker="Persisted Taker")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alert-state.json"
            state = MODULE.load_alert_state(path)
            MODULE.write_alert_state(path, state, [candidate])
            loaded = MODULE.load_alert_state(path)
        self.assertIn(MODULE.row_identity(candidate), loaded["items"])
        self.assertEqual(loaded["items"][MODULE.row_identity(candidate)]["team"], "Example FC")

    def test_identity_normalises_accents_and_spacing(self):
        first = row(taker="Kylian Mbappe")
        second = row(taker="Kylian  Mbappe")
        self.assertEqual(MODULE.row_identity(first), MODULE.row_identity(second))

    def test_message_contains_review_actions_and_link(self):
        message = MODULE.build_message([row()], "http://localhost:3000/model-monitor/goalscorer#penalty-watchlist")
        self.assertIn("1 new ticket(s): 1 high, 0 medium", message)
        self.assertIn("Done = reviewed and close", message)
        self.assertIn("Defer = park", message)
        self.assertIn("Hierarchy changes remain a separate editorial action", message)
        self.assertIn("Taker rank: Unranked", message)
        self.assertIn("1. Filed Taker - No - bench, on 87'", message)
        self.assertIn("#penalty-watchlist", message)


class PublishedButHeldTests(unittest.TestCase):
    """Ünal (Getafe v Levante, 20 Dec 2026): published, but its ticket was held for lineups."""

    NOW = MODULE.datetime(2026, 12, 23, 10, tzinfo=MODULE.timezone.utc)

    def article(self, **over):
        return {"slug": "2026-12-20-enes-unal-1", "date": "2026-12-20", "league": "la-liga", "club": "Getafe",
                "clubUrl": "/penalty-takers/la-liga/getafe", "opponent": "Levante UD", "home": "Getafe",
                "away": "Levante UD", "player": "Enes Ünal", "minute": "90+1", "outcome": "scored",
                "publishedAt": "2026-12-20T23:32:02+00:00", **over}

    def fixtures(self, state="pending", away="Levante"):
        return {"1": {"date": "2026-12-20", "league": "la-liga", "state": state,
                      "match": {"home": {"name": "Getafe"}, "away": {"name": away}}}}

    def held(self, article=None, fixtures=None, now=None):
        return MODULE.published_but_held_rows([article or self.article()], fixtures or self.fixtures(), now or self.NOW)

    def test_held_match_with_a_published_penalty_alerts_once(self):
        rows = self.held()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row_id"], "news|2026-12-20-enes-unal-1")
        self.assertEqual(len(MODULE.new_actionable_rows(rows, [])), 1)
        sent = {MODULE.row_identity(rows[0])}
        self.assertEqual(MODULE.new_actionable_rows(rows, [], {}, sent), [])

    def test_verified_fresh_old_and_other_matches_stay_silent(self):
        self.assertEqual(self.held(fixtures=self.fixtures(state="verified")), [])
        self.assertEqual(self.held(fixtures=self.fixtures(away="Sevilla") | {"1": {**self.fixtures()["1"], "date": "2026-12-19"}}), [])
        self.assertEqual(self.held(now=MODULE.datetime(2026, 12, 21, 2, tzinfo=MODULE.timezone.utc)), [])
        self.assertEqual(self.held(now=MODULE.datetime(2027, 1, 20, tzinfo=MODULE.timezone.utc)), [])

    def test_a_decision_or_a_later_saved_order_stops_the_alert(self):
        rows = self.held()
        done = {"tickets": {"news|2026-12-20-enes-unal-1": {"status": "ignored"}}, "clubs": {}}
        saved = {"tickets": {}, "clubs": {"la-liga|getafe": {"at": "2026-12-23T10:07:20.000Z"}}}
        earlier = {"tickets": {}, "clubs": {"la-liga|getafe": {"at": "2026-12-19T10:07:20.000Z"}}}
        self.assertEqual(MODULE.new_actionable_rows(rows, [], reviews=done), [])
        self.assertEqual(MODULE.new_actionable_rows(rows, [], reviews=saved), [])
        self.assertEqual(len(MODULE.new_actionable_rows(rows, [], reviews=earlier)), 1)

    def test_message_says_what_is_unknown_and_claims_no_rank(self):
        message = MODULE.build_message(MODULE.new_actionable_rows(self.held(), []), "https://example.com")
        self.assertIn("Enes Ünal: scored vs Levante UD", message)
        self.assertIn("could not confirm who was on the pitch", message)
        self.assertNotIn("Unranked", message)
        self.assertNotIn("not filed", message)

    def test_missing_or_broken_files_never_stop_the_normal_alerts(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(MODULE.load_held_rows(Path(folder), self.NOW), [])


if __name__ == "__main__":
    unittest.main()
