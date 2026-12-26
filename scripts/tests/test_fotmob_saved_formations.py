"""Formation-only import from an already saved match-detail capture."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fotmob_saved_formations as formations


class SavedFormations(unittest.TestCase):
    def setUp(self):
        self.fixture = {
            "fixture_id": "m_test", "kickoff_utc": "2026-12-12T14:30:00+00:00",
            "home_team": "1. FC Köln", "away_team": "RB Leipzig",
        }
        self.packet = {
            "general": {
                "matchId": 77, "leagueId": 54, "matchTimeUTCDate": "2026-12-12T14:30:00Z",
                "homeTeam": {"id": 100, "name": "1. FC Köln"},
                "awayTeam": {"id": 200, "name": "RB Leipzig"},
            },
            "content": {"lineup": {
                "lineupType": "standard",
                "homeTeam": {"id": 100, "formation": "3-4-2-1", "starters": [{"name": "Private Example"}]},
                "awayTeam": {"id": 200, "formation": "4-4-2"},
            }},
        }

    def test_import_retains_only_fixture_and_team_identity_and_valid_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "fotmob-77.json"
            raw.write_text(json.dumps(self.packet), encoding="utf-8")
            indexed = formations.collect([raw], [("bundesliga", self.fixture)])
        self.assertEqual(indexed, [{
            "league": "bundesliga", "fixture_id": "m_test", "kickoff_utc": self.fixture["kickoff_utc"],
            "match_id": 77, "home_team": "1. FC Köln", "away_team": "RB Leipzig",
            "home_team_id": 100, "away_team_id": 200,
            "home_formation": "3-4-2-1", "away_formation": "4-4-2",
        }])

    def test_predicted_wrong_team_and_ambiguous_fixture_are_rejected(self):
        pairs = [("bundesliga", self.fixture)]
        predicted = copy.deepcopy(self.packet)
        predicted["content"]["lineup"]["lineupType"] = "predicted"
        wrong = copy.deepcopy(self.packet)
        wrong["content"]["lineup"]["awayTeam"]["id"] = 100
        self.assertIsNone(formations.link_capture(predicted, pairs))
        self.assertIsNone(formations.link_capture(wrong, pairs))
        self.assertIsNone(formations.link_capture(self.packet, pairs + [("bundesliga", dict(
            self.fixture, fixture_id="ambiguous",
        ))]))
