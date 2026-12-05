import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_feed_fixtures as fixtures
from soccer_data_feed import LEAGUES

UTC = timezone.utc
NOW = datetime(2026, 12, 5, 13, 55, tzinfo=UTC)
KICK = NOW + timedelta(minutes=35)
PROBABLE = [f"Probable {i}" for i in range(11)]
SHEET = [f"Sheet {i}" for i in range(11)]
AWAY = [f"Away {i}" for i in range(11)]


def packet(home, confirmed):
    def side(team, names):
        return dict(id=team, formation="", starting_xi=[
            dict(id=team + str(i), name=name, position="G" if i == 0 else "D") for i, name in enumerate(names)])
    return dict(match_id="m1", confirmed=confirmed, type="confirmed" if confirmed else "predicted",
                home=side("h", home), away=side("a", AWAY))


class Legacy:
    def __init__(self):
        self.written = None

    @staticmethod
    def _read_existing_fixtures(path):
        return []

    @staticmethod
    def _build_starter_entries(starters, team, roster, team_key, formation):
        return [dict(name=p["name"]) for p in starters]

    @staticmethod
    def _preserve_future_fixtures(path, rows, start, end):
        return rows, None

    def write_output(self, path, rows):
        self.written = rows


class TestLineupRecheck(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, FOOTBALL_HOSTED_MATCH_EVIDENCE="1")
        env.start()
        self.addCleanup(env.stop)

    def run_job(self, row, reply=None, archive=None):
        fixture = dict(id="m1", utc_date=KICK.isoformat(), home_team={"id": "h", "name": "Monza"},
                       away_team={"id": "a", "name": "Como"})
        feed = SimpleNamespace(clock=lambda: NOW, calendar=lambda league: ([fixture], None), used=0)
        legacy = Legacy()
        args = SimpleNamespace(league_id=LEAGUES["serie-a"][1], out="lineups.json", date="20261205", days_ahead=1)
        with patch.object(fixtures, "shared", lambda: feed), \
             patch.object(fixtures, "scheduled", lambda *_: [row]), \
             patch.object(fixtures, "game_id", lambda league, f: "g1"), \
             patch.object(fixtures, "archived_lineup", lambda *_: archive), \
             patch.object(fixtures, "fixture_lineup", lambda *_: reply):
            fixtures.fixture_output(legacy, args, {}, lambda name: name)
        return legacy.written[0]

    def confirmed_row(self):
        return dict(fixture_id="g1", home_team="Monza", away_team="Como", lineup_type="standard",
                    home_players=list(PROBABLE), away_players=list(AWAY),
                    home_status="Confirmed Lineup", away_status="Confirmed Lineup")

    def test_a_confirmed_row_is_read_again_and_takes_the_later_team_sheet(self):
        row = self.run_job(self.confirmed_row(), archive=packet(SHEET, True))
        self.assertEqual(row["home_players"], SHEET)
        self.assertEqual(row["lineup_type"], "standard")
        self.assertEqual(row["home_status"], "Confirmed Lineup")

    def test_a_confirmed_row_is_not_downgraded_by_an_unconfirmed_read(self):
        for archive in (packet(SHEET, False), None):
            row = self.run_job(self.confirmed_row(), reply=packet(SHEET, False), archive=archive)
            self.assertEqual(row["home_players"], PROBABLE)
            self.assertEqual(row["lineup_type"], "standard")
            self.assertEqual(row["home_status"], "Confirmed Lineup")

    def test_a_confirmed_row_does_not_spend_the_paid_allowance(self):
        def paid(*_):
            raise AssertionError("paid line-up read for a confirmed row")
        fixture = dict(id="m1", utc_date=KICK.isoformat(), home_team={"id": "h", "name": "Monza"},
                       away_team={"id": "a", "name": "Como"})
        feed = SimpleNamespace(clock=lambda: NOW, calendar=lambda league: ([fixture], None), used=0)
        args = SimpleNamespace(league_id=LEAGUES["serie-a"][1], out="lineups.json", date="20261205", days_ahead=1)
        with patch.object(fixtures, "shared", lambda: feed), \
             patch.object(fixtures, "scheduled", lambda *_: [self.confirmed_row()]), \
             patch.object(fixtures, "game_id", lambda league, f: "g1"), \
             patch.object(fixtures, "archived_lineup", lambda *_: None), \
             patch.object(fixtures, "fixture_lineup", paid):
            fixtures.fixture_output(Legacy(), args, {}, lambda name: name)

    def test_an_expected_row_still_updates_and_can_become_confirmed(self):
        expected = dict(self.confirmed_row(), lineup_type="predicted", home_status="Expected XI", away_status="Expected XI")
        row = self.run_job(dict(expected), reply=packet(SHEET, False))
        self.assertEqual((row["home_players"], row["lineup_type"], row["home_status"]), (SHEET, "predicted", "Expected XI"))
        row = self.run_job(dict(expected), reply=packet(SHEET, True))
        self.assertEqual((row["home_players"], row["lineup_type"], row["home_status"]), (SHEET, "standard", "Confirmed Lineup"))


if __name__ == "__main__":
    unittest.main()
