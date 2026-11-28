from __future__ import annotations

import importlib.util
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "goalscorer-live-penalty-review.py"
if str(MODULE_PATH.parent) not in sys.path:
    sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("goalscorer_live_penalty_review", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
PENALTY_REVIEW = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "goalscorer-penalty-review.py"),
    run_name="goalscorer_penalty_review_test",
)


class GoalscorerLivePenaltyReviewTests(unittest.TestCase):
    def test_calendar_matches_include_season_groups_and_respect_parent(self):
        calendar = {"leagues": [
            {"id": 1000005083, "primaryId": 54, "matches": [{"id": 5881241}]},
            {"id": 1000006325, "primaryId": 53, "matches": [{"id": 2}]},
            {"id": 47, "matches": [{"id": 3}]},
            {"id": 54, "primaryId": 999, "matches": [{"id": 4}]},
        ]}
        for league, match in [(54, 5881241), (53, 2), (47, 3)]:
            with self.subTest(league=league):
                self.assertEqual(MODULE._calendar_matches(calendar, league), [{"id": match}])

    def test_full_player_name_matches_across_accents_and_special_letters(self):
        for display, feed in [("Martin Odegaard", "Martin Ødegaard"), ("Enzo Le Fee", "Enzo Le Fée"), ("Lukasz Skorupski", "Łukasz Skorupski"), ("Milutin Osmajic", "Milutin Osmajić")]:
            with self.subTest(display=display):
                lineup = self.lineup()
                lineup["starters"][0]["name"] = feed
                self.assertTrue(MODULE._on_pitch_at(lineup, display, 30)[0])
        lineup = self.lineup()
        lineup["starters"][0]["name"] = "Martin Ødegaard"
        self.assertIsNone(MODULE._on_pitch_at(lineup, "Thomas Odegaard", 30)[0])

    def lineup(self, substitutions=None, events=None):
        primary = {"id": 1, "name": "First Player", "performance": {"substitutionEvents": substitutions or [], "events": events or []}}
        return {"starters": [primary] + [{"id": i, "name": f"Other {i}"} for i in range(2, 12)], "subs": [], "unavailable": []}

    def test_completed_match_feed_fills_missing_player_arrays(self):
        lineup = self.lineup()
        lineup["starters"][0]["performance"] = {"rating": 7}
        lineup["subs"] = [{"id": 12, "name": "Backup Player"}]
        content = {"matchFacts": {"events": {"ongoing": False, "events": [
            {"type": "Substitution", "time": 62, "isHome": True, "swap": [{"id": "12"}, {"id": "1"}]}
        ]}}}
        rebuilt = MODULE._attach_match_timeline(lineup, content, True, True)
        self.assertTrue(MODULE._on_pitch_at(rebuilt, "First Middle Player", 12)[0])
        self.assertFalse(MODULE._on_pitch_at(rebuilt, "First Player", 79)[0])
        self.assertTrue(MODULE._on_pitch_at(rebuilt, "Backup Player", 79)[0])
        self.assertIsNone(MODULE._on_pitch_at(rebuilt, "First Player", 62)[0])
        self.assertIsNone(MODULE._on_pitch_at(rebuilt, "Missing Player", 79)[0])
        incomplete = MODULE._attach_match_timeline(lineup, content, True, False)
        self.assertIsNone(MODULE._on_pitch_at(incomplete, "First Player", 12)[0])

    def test_actual_lineup_timeline_proves_on_pitch_before_substitution(self):
        lineup = self.lineup([{"type": "subOut", "time": 70}])
        self.assertIs(MODULE._on_pitch_at(lineup, "First Player", 60)[0], True)
        self.assertIs(MODULE._on_pitch_at(lineup, "First Player", 80)[0], False)
        self.assertIsNone(MODULE._on_pitch_at(lineup, "First Player", 70)[0])

    def test_live_feed_proves_availability_only_through_observed_clock(self):
        lineup = self.lineup()
        lineup['starters'][0]['performance'] = {}
        lineup['subs'] = [{'id': 12, 'name': 'Backup Player'}]
        content = {'lineup': {'lineupType': 'standard'}, 'matchFacts': {'events': {'ongoing': True, 'events': [
            {'type': 'Half', 'time': 45},
            {'type': 'Substitution', 'time': 30, 'isHome': True, 'swap': [{'id': 12}, {'id': 1}]},
        ]}}}
        status = {'started': True, 'ongoing': True, 'finished': False, 'liveTime': {'maxTime': 51}}
        rebuilt = MODULE._attach_match_timeline(lineup, content, True, False, status)
        present, proof = MODULE._on_pitch_at(rebuilt, 'First Player', 23)
        self.assertTrue(present)
        self.assertEqual(proof['method'], 'live_lineup_timeline')
        self.assertFalse(rebuilt['_complete_match_timeline'])
        self.assertFalse(MODULE._on_pitch_at(rebuilt, 'First Player', 36)[0])
        self.assertTrue(MODULE._on_pitch_at(rebuilt, 'Backup Player', 36)[0])
        self.assertIsNone(MODULE._on_pitch_at(rebuilt, 'Backup Player', 30)[0])
        self.assertIsNone(MODULE._on_pitch_at(rebuilt, 'Backup Player', 46)[0])
        self.assertNotIn('substitutionEvents', lineup['starters'][0]['performance'])

    def test_live_feed_requires_actual_lineup_clock_and_complete_event_shapes(self):
        import copy
        lineup = self.lineup()
        lineup['starters'][0]['performance'] = {}
        content = {'lineup': {'lineupType': 'standard'}, 'matchFacts': {'events': {'ongoing': True, 'events': [
            {'type': 'Half', 'time': 45}]}}}
        status = {'started': True, 'ongoing': True, 'finished': False, 'liveTime': {'maxTime': 45}}
        cases = []
        predicted = copy.deepcopy(content)
        predicted['lineup']['lineupType'] = 'predicted'
        cases.append((predicted, status))
        cases.append((content, {}))
        for event in [{'type':'Substitution','time':20,'isHome':True,'swap':[{},{}]},
                      {'type':'Card','time':20,'isHome':True,'card':'Red','playerId':999},
                      {'type':'Card','time':20,'card':'Red','playerId':1}]:
            broken = copy.deepcopy(content)
            broken['matchFacts']['events']['events'].append(event)
            cases.append((broken, status))
        for feed, clock in cases:
            with self.subTest(feed=feed, clock=clock):
                rebuilt = MODULE._attach_match_timeline(lineup, feed, True, False, clock)
                self.assertIsNone(MODULE._on_pitch_at(rebuilt, 'First Player', 23)[0])

    def test_predicted_starter_or_missing_timeline_never_proves_availability(self):
        self.assertIsNone(MODULE._on_pitch_at({"primary_lineup_status": "confirmed_starter"}, "First Player", 30)[0])
        lineup = self.lineup()
        del lineup["starters"][0]["performance"]["substitutionEvents"]
        self.assertIsNone(MODULE._on_pitch_at(lineup, "First Player", 30)[0])

    def test_red_card_and_ambiguous_dismissal_order_are_respected(self):
        lineup = self.lineup(events=[{"type": "redCard", "time": 40}])
        self.assertIs(MODULE._on_pitch_at(lineup, "First Player", 35)[0], True)
        self.assertIs(MODULE._on_pitch_at(lineup, "First Player", 50)[0], False)
        self.assertIsNone(MODULE._on_pitch_at(lineup, "First Player", 40)[0])

    def test_exact_player_identity_is_required(self):
        self.assertIsNone(MODULE._on_pitch_at(self.lineup(), "Player", 30)[0])
        self.assertIs(MODULE._on_pitch_at(self.lineup(), "First Player", 30)[0], True)

    def test_unknown_event_type_does_not_silently_ignore_possible_dismissal(self):
        lineup = self.lineup(events=[{"type": "card", "cardType": "red", "time": 20}])
        self.assertIsNone(MODULE._on_pitch_at(lineup, "First Player", 30)[0])

    def test_hierarchy_file_supplies_fallback_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hierarchy.json"
            path.write_text(
                json.dumps(
                    {
                        "Sevilla": {
                            "primary": "Isaac Romero",
                            "secondary": "Peque Fernandez",
                            "tertiary": "Jon Guridi",
                            "last_verified": {"date": "2026-07-30"},
                        }
                    }
                ),
                encoding="utf-8",
            )
            hierarchy = MODULE._load_hierarchy_map(path, lambda value: value.lower())
            merged = MODULE._apply_hierarchy_fallback(
                {"primary": "", "secondary": "", "tertiary": "", "_source_path": ""},
                hierarchy["sevilla"],
            )

        self.assertEqual(merged["primary"], "Isaac Romero")
        self.assertEqual(merged["secondary"], "Peque Fernandez")
        self.assertEqual(merged["tertiary"], "Jon Guridi")
        self.assertEqual(merged["_generated_at"], "2026-07-30")

    def test_csv_writer_uses_repository_lf_endings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.csv"
            MODULE._write_csv(path, [{field: "" for field in MODULE.FIELDNAMES}])
            self.assertNotIn(b"\r\n", path.read_bytes())

    def test_existing_match_context_wins_over_hierarchy_fallback(self):
        merged = MODULE._apply_hierarchy_fallback(
            {"primary": "Matchday Taker", "secondary": "", "tertiary": ""},
            {"primary": "Filed Primary", "secondary": "Filed Secondary", "tertiary": "Filed Third"},
        )
        self.assertEqual(merged["primary"], "Matchday Taker")
        self.assertEqual(merged["secondary"], "Filed Secondary")

    def test_confirmed_players_at_the_penalty_override_the_prematch_projection(self):
        classify = PENALTY_REVIEW["_classify_review_type"]
        context = {"primary": "Julián Álvarez", "secondary": "Alejandro Grimaldo", "tertiary": "Alexander Sørloth",
                   "active_slot_pre_match": "secondary", "primary_lineup_status": "unknown"}
        cases = [
            ("secondary", ["Yes - started", "Yes - started", "No - bench"], "ranked_taker_bypassed_on_pitch"),
            ("secondary", ["No - bench", "Yes - started", "No - bench"], "expected_backup_held"),
            ("secondary", ["Unknown - event order", "Yes - started", "No - bench"], "needs_manual_review"),
            ("tertiary", ["No - bench", "Yes - started", "Yes - bench, on 81'"], "ranked_taker_bypassed_on_pitch"),
        ]
        for role, statuses, expected in cases:
            with self.subTest(role=role, statuses=statuses):
                ctx = dict(context, _penalty_pitch_status=dict(zip(("primary", "secondary", "tertiary"), statuses)))
                self.assertEqual(classify(context=ctx, actual_role=role, distinct_takers_in_match=1), expected)
                self.assertEqual(classify(context=ctx, actual_role=role, distinct_takers_in_match=2), "multiple_penalties_split")
        self.assertEqual(PENALTY_REVIEW["_review_priority"]("ranked_taker_bypassed_on_pitch"), "high")

    def test_tracked_primary_holds_without_lineup_context(self):
        classify = PENALTY_REVIEW["_classify_review_type"]
        context = {
            "primary": "Andres Martin",
            "secondary": "Sergio Canales",
            "tertiary": "Juan Carlos Arana",
            "primary_lineup_status": "unknown",
            "active_slot_pre_match": "",
        }

        self.assertEqual(
            classify(
                context=context,
                actual_role="primary",
                distinct_takers_in_match=1,
            ),
            "primary_held",
        )


if __name__ == "__main__":
    unittest.main()
