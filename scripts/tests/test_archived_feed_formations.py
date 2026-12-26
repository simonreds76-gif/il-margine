"""Check archived formation metadata through the hosted lineup entry point."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import fair_odds_board as board

SPEC = importlib.util.spec_from_file_location("lineup_launcher", SCRIPTS / "fotmob-fetch-lineups.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)
NOW = datetime(2026, 12, 12, 14, 5, tzinfo=timezone.utc)
SAMPLE = Path(__file__).with_name("fixtures") / "lineup-incident-20261212.json"


class ArchivedFormations(unittest.TestCase):
    def setUp(self):
        self.root_dir = TemporaryDirectory()
        self.addCleanup(self.root_dir.cleanup)
        self.root = Path(self.root_dir.name)
        self.path = self.root / "data/goalscorer/bundesliga-confirmed-lineups.json"
        self.path.parent.mkdir(parents=True)
        sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
        self.fixture = sample["board"][0]
        self.pitch = sample["pitch"][0]
        self.archive = Mock()
        self.archive.find.return_value = {"fixture": {"id": 42, "home_team_id": 100, "away_team_id": 200}}
        self.packet = {"event_id": 42, "lineup_status": "confirmed", "lineups": {}}
        for side, club, shape in (("home", 100, "3-5-2"), ("away", 200, "4-4-2")):
            self.packet["lineups"][side] = {
                "team_id": club, "formation": shape,
                "players": [{"name": name} for name in self.fixture[side + "_players"]],
            }
            self.pitch[side].update(confirmed=True, type="confirmed", formation="4-2-3-1",
                                    starters=[{"name": name} for name in self.fixture[side + "_players"]])
        self.archive.payload.return_value = self.packet
        self.write(self.root / board.SHEETS_FILE, self.pitch)
        self.write(self.root / board.CHECK.STATSHUB_SHEETS_FILE, self.pitch)

    @staticmethod
    def write(path, row):
        path.write_text(json.dumps({"fixtures": [row]}, ensure_ascii=False), encoding="utf-8")

    def launch(self, fixture, now=NOW):
        def fixture_output(*args):
            self.write(self.path, fixture)

        common = ModuleType("football_feed_fixtures")
        common.fixture_output = fixture_output
        common.shared = lambda: SimpleNamespace(clock=lambda: now)
        archive_helpers = ModuleType("hosted_match_consumers")
        archive_helpers.session = Mock(return_value=self.archive)
        archive_helpers.BAD = (ValueError, KeyError)
        argv = ["launcher", "--date", "20261212", "--league-id", "54", "--out", str(self.path)]
        with patch.dict(sys.modules, {SPEC.name: launcher, "football_feed_fixtures": common,
                                      "hosted_match_consumers": archive_helpers}), \
                patch.object(sys, "argv", argv), patch.object(launcher, "_team_key_func"), \
                patch.object(launcher, "_load_understat_rosters"):
            launcher.main()
        return board.read_json(self.path)["fixtures"][0]

    def build(self):
        with redirect_stdout(io.StringIO()):
            return board.build_board(self.root, NOW)["fixtures"][0]

    def test_regular_hosted_writer_persists_shapes_but_preserves_the_existing_xi_fields(self):
        row = self.launch(self.fixture)
        self.archive.find.assert_called_once_with("bundesliga", board.instant(self.fixture["kickoff_utc"]),
                                                  self.fixture["home_team"], self.fixture["away_team"])
        self.assertEqual(self.archive.payload.call_args.kwargs, {"stage": "confirmed", "before": NOW})
        self.assertEqual(row["feed_formations"]["home"], "3-5-2")
        self.assertEqual(row["feed_formations"]["away"], "4-4-2")
        self.assertEqual({key: value for key, value in row.items() if key != "feed_formations"}, self.fixture)
        fixture = self.build()
        self.assertEqual(fixture["lineupStatus"], "confirmed")
        self.assertEqual([team["formation"] for team in fixture["teams"]], ["3-5-2", "4-4-2"])
        self.assertEqual([team["formationSource"] for team in fixture["teams"]], ["feed", "feed"])

    def test_late_official_formation_can_fill_a_still_visible_confirmed_fixture(self):
        now = board.instant(self.fixture["kickoff_utc"]) + timedelta(minutes=30)
        row = self.launch(self.fixture, now)
        self.assertEqual(self.archive.payload.call_args.kwargs, {"stage": "confirmed", "before": now})
        self.assertEqual(row["feed_formations"]["home"], "3-5-2")
        self.assertEqual(row["observed_at"], self.fixture["observed_at"])

    def test_absent_or_mismatched_side_falls_through_to_pitch(self):
        self.packet["lineups"]["away"]["players"][0]["name"] = "Different Starter"
        self.launch(self.fixture)
        fixture = self.build()
        self.assertEqual(fixture["lineupStatus"], "confirmed")
        self.assertEqual([team["formation"] for team in fixture["teams"]], ["3-5-2", "4-2-3-1"])
        self.assertEqual([team["formationSource"] for team in fixture["teams"]], ["feed", "pitchapi"])

    def test_archive_metadata_cannot_supply_a_second_xi_vote(self):
        self.launch(self.fixture)
        (self.root / board.SHEETS_FILE).unlink()
        fixture = self.build()
        self.assertEqual(fixture["lineupStatus"], "expected")
        self.assertEqual([team["formation"] for team in fixture["teams"]], ["", ""])

    def test_archive_failure_keeps_valid_saved_metadata_and_a_new_xi_invalidates_it(self):
        row = self.launch(self.fixture)
        self.archive.payload.side_effect = ValueError("archive unavailable")
        self.assertEqual(self.launch(row)["feed_formations"], row["feed_formations"])
        changed = deepcopy(row)
        changed["home_players"][0] = "Replacement Starter"
        self.assertNotIn("feed_formations", self.launch(changed))

    def test_predicted_or_unverified_payload_has_no_saved_formation(self):
        for status, beta in (("predicted", False), ("confirmed", True)):
            with self.subTest(status=status, beta=beta):
                self.packet.update(lineup_status=status, beta=beta)
                self.assertNotIn("feed_formations", self.launch(self.fixture))

    def test_fotmob_still_takes_priority_for_the_side_it_has(self):
        self.launch(self.fixture)
        self.write(self.root / board.FORMATIONS.FORMATIONS_FILE, {
            "league": "bundesliga", "fixture_id": self.fixture["fixture_id"],
            "kickoff_utc": self.fixture["kickoff_utc"], "match_id": 77,
            "home_team": self.fixture["home_team"], "away_team": self.fixture["away_team"],
            "home_team_id": 345, "away_team_id": 456, "home_formation": "3-4-2-1", "away_formation": "",
        })
        self.assertEqual([team["formation"] for team in self.build()["teams"]], ["3-4-2-1", "4-4-2"])
