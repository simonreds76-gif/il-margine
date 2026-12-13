"""A line-up reads "Confirmed" when confirmed sources agree."""
import csv
import io
import json
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as BOARD
import lineup_cross_check as CHECK


def fixture(kind="standard"):
    out = dict(match_date="2026-12-12", kickoff_utc="2026-12-12T15:00:00Z", home_team="Home", away_team="Away", lineup_type=kind,
               changed_at="2026-12-12T13:50:00Z", observed_at="2026-12-12T13:59:00Z")
    for side in ("home", "away"):
        out[side + "_players"] = [f"{side} player{i}" for i in range(11)]
        out[side + "_starters"] = [dict(name=f"{side} player{i}", role_group="GK" if i == 0 else "FW", line_index=-1 if i == 0 else 0) for i in range(11)]
        out[side + "_formation"], out[side + "_subs"] = "4-3-3", []
    return out


def sheet(confirmed=(True, True), swap=None, league="serie-a"):
    """PitchAPI's team sheet for the same fixture, as the fetch step saves it. `swap` renames home starters by index."""
    def side(name, sure):
        names = [(swap or {}).get(i, f"{name} player{i}") if name == "home" else f"{name} player{i}" for i in range(11)]
        return dict(team_id="t_" + name, name=name.title(), confirmed=sure, type="confirmed" if sure else "predicted",
                    starters=[dict(id=f"p_{name}{i}", name=n, pos=11) for i, n in enumerate(names)], subs=[])
    return dict(league=league, match_id="m_1", time_utc="2026-12-12T15:00:00Z", home_team="Home", away_team="Away",
                home=side("home", confirmed[0]), away=side("away", confirmed[1]))


class Verdict(unittest.TestCase):
    def test_both_sources_confirmed_with_the_same_elevens_agree(self):
        self.assertEqual(CHECK.compare(fixture(), sheet()), "agreed")

    def test_a_spelling_difference_is_not_a_different_player(self):
        board = fixture()
        board["home_players"][9] = "Vinicius Junior"
        self.assertEqual(CHECK.compare(board, sheet(swap={9: "Vinícius Júnior"})), "agreed")

    def test_one_different_starter_is_a_disagreement(self):
        other = sheet(swap={9: "Somebody Else"})
        self.assertEqual(CHECK.compare(fixture(), other), "different")
        self.assertEqual(CHECK.differing(fixture(), other), 1)

    def test_only_the_boards_source_has_it(self):
        self.assertEqual(CHECK.compare(fixture(), None), "board_only")
        self.assertEqual(CHECK.compare(fixture(), sheet(confirmed=(True, False))), "board_only")   # one side still predicted

    def test_only_the_team_sheet_has_it(self):
        self.assertEqual(CHECK.compare(fixture("predicted"), sheet()), "sheet_only")

    def test_neither_has_it(self):
        self.assertEqual(CHECK.compare(fixture("predicted"), sheet(confirmed=(False, False))), "neither")
        self.assertEqual(CHECK.compare(fixture("predicted"), None), "neither")

    def test_the_sheet_is_found_by_league_and_clubs(self):
        sheets = CHECK.sheets_by_fixture(dict(fixtures=[sheet()]))
        self.assertIsNotNone(CHECK.sheet_for(sheets, "serie-a", fixture()))
        self.assertIsNone(CHECK.sheet_for(sheets, "epl", fixture()))
        self.assertEqual(CHECK.sheets_by_fixture({}), {})

    def test_the_log_line_gives_totals_and_no_names(self):
        line = CHECK.summary(Counter(agreed=3, different=1, statshub_only=2, neither=4), players=2)
        self.assertEqual(line, "Line-up cross-check: 3 confirmed by at least two sources, 1 with confirmed disagreement (2 starters across source pairs), "
                               "0 confirmed only by PitchAPI, 0 confirmed only by private feed, 2 confirmed only by StatsHub, 4 with no confirmed source")


class Board(unittest.TestCase):
    """The public board and its daily records."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "data/goalscorer"
        self.base.mkdir(parents=True)
        self.now = datetime(2026, 12, 12, 14, tzinfo=timezone.utc)

    def status(self, board_fixture, saved_sheet=None, feed=None):
        (self.base / "confirmed-lineups.json").write_text(json.dumps({"fixtures": [board_fixture]}))
        if saved_sheet:
            (self.base / "pitchapi-upcoming-lineups.json").write_text(json.dumps({"fetched_at": "2026-12-12T13:58:00Z", "fixtures": [saved_sheet]}))
        (self.base / "feed-event-lineups.json").write_text(json.dumps({"fixtures": [feed] if feed else []}))
        self.out = io.StringIO()
        with redirect_stdout(self.out):
            self.built = BOARD.build_board(self.root, self.now)["fixtures"][0]
        return self.built["lineupStatus"]

    def test_confirmed_only_when_both_sources_agree(self):
        self.assertEqual(self.status(fixture(), sheet(), sheet()), "confirmed")
        self.assertIn("1 confirmed by at least two sources", self.out.getvalue())

    def test_not_yet_confirmed_when_only_one_source_has_it(self):
        self.assertEqual(self.status(fixture(), sheet()), "expected")
        self.assertIn("1 confirmed only by PitchAPI", self.out.getvalue())

    def test_not_yet_confirmed_when_the_two_differ_and_no_name_is_logged(self):
        self.assertEqual(self.status(fixture(), sheet(swap={9: "Somebody Else"}), sheet()), "expected")
        self.assertIn("1 with confirmed disagreement (1 starters across source pairs)", self.out.getvalue())
        self.assertNotIn("Somebody", self.out.getvalue())
        self.assertNotIn("player9", self.out.getvalue())

    def test_an_expected_line_up_stays_expected_and_an_empty_one_pending(self):
        self.assertEqual(self.status(fixture("predicted"), sheet()), "expected")
        self.assertEqual(self.status(dict(fixture("")), None), "pending")

    def test_the_daily_record_is_still_taken_on_the_boards_own_confirmed_line_up(self):
        """The cross-check changes what the board shows, not which comparisons are recorded."""
        board_fixture = fixture()
        model = dict(match_date="2026-12-12", home_team="Home", away_team="Away", player_team="Home", player_name="home player1", probability=.3,
                     method="model", allocation_status="expected_roster", lineup_fingerprint=BOARD.fingerprint(board_fixture), generated_at="2026-12-12T13:56:00Z")
        quote = dict(match_date="2026-12-12", home_team="Home", away_team="Away", player_team="Home", player_name="home player1", bookmaker="Bet365",
                     odds_decimal=4, captured_at="2026-12-12T13:55:00Z")
        (self.base / "fair-odds-player-forecasts.json").write_text(json.dumps({"players": [model]}))
        with (self.base / "goalscorer-live-comparison.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=quote)
            writer.writeheader()
            writer.writerow(quote)
        self.assertEqual(self.status(board_fixture), "expected")                 # no team sheet: not shown as confirmed
        with redirect_stdout(io.StringIO()):
            BOARD.record_daily_board({"generatedAt": self.now.isoformat(), "fixtures": [self.built]}, self.root)
        with (self.base / "fair-odds-daily-serie-a.csv").open() as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 1)


if __name__ == "__main__":
    unittest.main()
