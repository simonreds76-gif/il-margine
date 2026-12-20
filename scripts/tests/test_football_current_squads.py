import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from football_current_squads import participants, classify, audit


class CurrentSquads(unittest.TestCase):
    def setUp(self):
        self.season = {"id": 35, "start_date": "2026-07-01", "end_date": "2027-06-30"}
        self.fixture = dict(id=2, league_id=12, season_id=35, home_team_id=4, away_team_id=5,
                            event_date="2026-12-15T16:00:00Z", status="finished", replaced_by=None)

    def test_participants_need_current_season_and_valid_event(self):
        for change in (dict(status="cancelled"), dict(replaced_by=8), dict(league_id=2),
                       dict(season_id=32), dict(event_date="2026-06-17T12:00:00Z"),
                       dict(home_team_id=5), dict(home_team_id=None)):
            self.assertEqual(participants(12, self.season, [dict(self.fixture, **change)]), set())
        self.assertEqual(participants(12, self.season, [self.fixture] * 2), {4, 5})

    def test_no_inference_from_a_club_listing_or_shared_name(self):
        gaps = {4: "empty", 5: "missing", 7: "empty", 8: "missing"}
        rows = classify(gaps, {12: {4, 5, 6}, 7: {4}}, {5, 8})
        self.assertEqual(rows[4], ("club", [7, 12]))
        self.assertEqual(rows[5], ("national", [12]))
        self.assertEqual(rows[7], ("unverified", []))
        self.assertEqual(rows[8], ("unverified", []))
        self.assertNotIn(6, rows)

    def test_only_count_current_seasons_and_report_missing_evidence(self):
        data = {"12": dict(self.season, fixtures=[self.fixture]),
                "13": dict(self.season, end_date="2026-01-01", fixtures=[dict(self.fixture, league_id=13)]),
                "14": dict(self.season), "15": dict(self.season, fixtures=[])}
        result = audit(data, {4: "empty", 8: "missing"}, "2026-12-20")
        self.assertEqual(result["teams"], {4: ("club", [12]), 8: ("unverified", [])})
        self.assertEqual(result["outside_window"], [13])
        self.assertEqual(result["unavailable"], [14])
        self.assertEqual(result["no_participants"], [15])

    def test_club_and_national_same_id_is_held(self):
        result = audit({"12": dict(self.season, fixtures=[self.fixture]),
                        "27": dict(self.season, fixtures=[dict(self.fixture, league_id=27)])},
                       {4: "empty"}, "2026-12-20")
        self.assertEqual(result["teams"][4], ("mixed", [12, 27]))

    def test_future_fixture_in_current_season_counts_but_does_not_prove_a_result(self):
        future = dict(self.fixture, status="notstarted", event_date="2027-04-10T16:00:00Z")
        self.assertEqual(participants(12, self.season, [future]), {4, 5})

    def test_fixture_only_participants_are_separate_and_bracket_slots_are_never_teams(self):
        game = dict(self.fixture, home_team="West FC", away_team="Quarterfinalist 2",
                    status="notstarted")
        r = audit({"12": dict(self.season, fixtures=[game])}, {9: "missing"}, "2026-12-20",
                  listed={9})
        self.assertEqual(r["additional"], {4: ("club", [12])})
        self.assertEqual(r["counts"], {"unverified": 1})
        self.assertEqual(r["competitions"][12]["participants"], 1)
