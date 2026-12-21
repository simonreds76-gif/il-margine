"""The weekly job logs each Matchday club whose manager name it could not match, so the spelling can be fixed."""
import contextlib
import io
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_feed_consumers as consumers  # noqa: E402

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
REGISTRY = {"managers": [{"id": "mgr-0254", "name": "Hansi Flick", "aliases": ["Hansi Flick"]},
                         {"id": "mgr-0001", "name": "Coach One", "aliases": []}]}


class Feed:
    def __init__(self, rows):
        self.rows = rows

    def calendar(self, league):
        return (self.rows if league == "la-liga" else []), NOW.isoformat()


def row(home, away, home_manager, away_manager, fid=1):
    return {"id": fid, "status": "scheduled", "utc_date": (NOW + timedelta(days=3)).isoformat(), "matchday": 17,
            "home_team": {"id": 1, "name": home}, "away_team": {"id": 2, "name": away},
            "home_manager": home_manager, "away_manager": away_manager}


class UnmatchedManagerLog(unittest.TestCase):
    def run_rows(self, rows):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            fixtures, _ = consumers.atlas_rows({}, ["Barcelona", "Real Sociedad"], REGISTRY, {}, NOW, 21, feed=Feed(rows))
        return fixtures, err.getvalue()

    def test_unmatched_spelling_is_logged_with_club_and_exact_name(self):
        fixtures, log = self.run_rows([row("Barcelona", "Real Sociedad", {"name": "Hans-Dieter Flick"}, {"name": "Coach One"})])
        self.assertIsNone(fixtures[0]["home"]["manager"])
        self.assertEqual(fixtures[0]["away"]["manager"]["id"], "mgr-0001")
        self.assertEqual(log.strip().splitlines(),
                         ["Matchday manager not matched: la-liga Barcelona: 'Hans-Dieter Flick' (0 matches in the identity list)"])

    def test_missing_name_is_logged_too(self):
        _, log = self.run_rows([row("Barcelona", "Real Sociedad", None, {"name": "Coach One"})])
        self.assertEqual(log.strip().splitlines(), ["Matchday manager not matched: la-liga Barcelona: no manager name given"])

    def test_matched_names_log_nothing_and_output_is_unchanged(self):
        fixtures, log = self.run_rows([row("Barcelona", "Real Sociedad", {"name": "Hansi Flick"}, {"name": "Coach One"})])
        self.assertEqual(log, "")
        self.assertEqual(fixtures[0]["home"]["manager"]["id"], "mgr-0254")
        self.assertEqual(set(fixtures[0]["home"]), {"name", "providerId", "manager"})

    def test_each_club_is_logged_once_per_run(self):
        rows = [row("Barcelona", "Real Sociedad", {"name": "Hans-Dieter Flick"}, {"name": "Coach One"}, fid=1),
                row("Real Sociedad", "Barcelona", {"name": "Coach One"}, {"name": "Hans-Dieter Flick"}, fid=2)]
        rows[1]["utc_date"] = (NOW + timedelta(days=10)).isoformat()
        _, log = self.run_rows(rows)
        self.assertEqual(len(log.strip().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
