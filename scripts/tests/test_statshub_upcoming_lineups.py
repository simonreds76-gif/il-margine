"""StatsHub corroboration, kickoff limits and first-confirmation timestamps."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fair_odds_board as board
import lineup_cross_check as check


NOW = datetime(2026, 12, 13, 14, 25, tzinfo=timezone.utc)
MAINZ = ["Robin Zentner", "Danny da Costa", "Fabio Gruber", "Stefan Posch", "Silvan Widmer",
         "Eric Martel", "Kaishu Sano", "Nadiem Amiri", "Anthony Caci", "Ransford Königsdörffer", "Phillip Tietz"]
FREIBURG = ["Mio Backhaus", "Lukas Kübler", "Matthias Ginter", "Philipp Lienhart", "Philipp Treu",
            "Maximilian Eggestein", "Yannik Engelhardt", "Jan-Niklas Beste", "Yuito Suzuki",
            "Lucas Höler", "Igor Matanović"]
HUB = {"home": ["R. Zentner", "D. Costa", "F. Gruber", "S. Posch", "S. Widmer", "E. Martel",
                "K. Sano", "N. Amiri", "A. Caci", "R. Y. Königsdörffer", "P. Tietz"],
       "away": ["M. Backhaus", "L. Kübler", "M. Ginter", "P. Lienhart", "P. Treu", "M. Eggestein",
                "Y. Engelhardt", "J. Beste", "Y. Suzuki", "L. Höler", "I. Matanović"]}


def match():
    return dict(fixture_id="m-ef5bf9302ec0a8211178cdae", match_date="2026-12-13",
                kickoff_utc="2026-12-13T14:30:00Z", home_team="Mainz 05", away_team="SC Freiburg",
                lineup_type="standard", home_players=[name if name != "Silvan Widmer" else "Phillipp Mwene"
                                                       for name in MAINZ],
                away_players=[{"Lukas Kübler": "Jordy Makengo", "Lucas Höler": "Vincenzo Grifo"}.get(name, name)
                              for name in FREIBURG])


def sheet(fixture, home=MAINZ, away=FREIBURG, confirmed=True):
    return dict(league="bundesliga", fixture_id=fixture["fixture_id"], time_utc=fixture["kickoff_utc"],
                home_team=fixture["home_team"], away_team=fixture["away_team"],
                **{side: dict(confirmed=confirmed, type="confirmed" if confirmed else "predicted",
                              starters=[dict(name=n) for n in names])
                   for side, names in (("home", home), ("away", away))})


def results(fixture):
    event = dict(id="mainz-freiburg.08m2xll", kickoffTimestamp=int(board.instant(fixture["kickoff_utc"]).timestamp()),
                 competitionId="bundesliga.19a8rva", gender="M", status="live",
                 homeTeamId="mainz.0u1qpxx", awayTeamId="freiburg.1eqgr2t",
                 homeTeamName="1. FSV Mainz 05", awayTeamName="SC Freiburg")
    lineup = dict(available=True, matchId="match.08m2xll",
                  **{side: dict(teamId="team." + event[side + "TeamId"].split(".")[-1], status="confirmed",
                                players=[dict(id="player." + str(index), name=name)
                                         for index, name in enumerate(HUB[side], 1 if side == "home" else 12)])
                     for side in check.SIDES})
    return {"fixtures": [event]}, {"lineups": lineup}


class StatsHubLineups(unittest.TestCase):
    def test_mainz_board_displays_the_xi_that_two_external_sources_agreed_on(self):
        fixture = match()
        pitch = sheet(fixture)
        feed = sheet(fixture, fixture["home_players"], fixture["away_players"])
        hub = sheet(fixture, HUB["home"], HUB["away"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data/goalscorer"
            data.mkdir(parents=True)
            for filename, row in (("bundesliga-confirmed-lineups.json", fixture),
                                  ("pitchapi-upcoming-lineups.json", pitch),
                                  ("feed-event-lineups.json", feed),
                                  ("statshub-upcoming-lineups.json", hub)):
                (data / filename).write_text(json.dumps({"fixtures": [row]}), encoding="utf-8")
            log = io.StringIO()
            with redirect_stdout(log):
                [rendered] = board.build_board(root, NOW)["fixtures"]
        self.assertEqual(rendered["lineupStatus"], "confirmed")
        self.assertEqual([[player["name"] for player in team["players"]] for team in rendered["teams"]],
                         [MAINZ, FREIBURG])
        self.assertIn("PitchAPI and private feed differ by 3 starters", log.getvalue())

    def test_saved_xi_and_predicted_sheet_never_vote(self):
        fixture = match()
        feed = sheet(fixture, fixture["home_players"], fixture["away_players"])
        self.assertEqual(check.consensus(fixture, sheet(fixture, confirmed=False), feed)[0], check.FEED_ONLY)
        for pair in ((sheet(fixture), None, sheet(fixture)), (None, feed, feed),
                     (sheet(fixture), sheet(fixture), None)):
            with self.subTest(pair=pair):
                self.assertEqual(check.consensus(fixture, *pair)[0], check.AGREED)

    def test_single_vote_or_two_different_xis_stay_expected(self):
        fixture = match()
        different = sheet(fixture, fixture["home_players"], fixture["away_players"])
        predicted = sheet(fixture, confirmed=False)
        self.assertNotEqual(check.consensus(fixture, predicted, None, sheet(fixture))[0], check.AGREED)
        self.assertEqual(check.consensus(fixture, different, None, sheet(fixture))[0], check.DIFFERENT)

    def test_collector_polls_once_after_kickoff_and_stops_on_quorum(self):
        import statshub_upcoming_lineups as hub
        fixture = match()
        search, response = results(fixture)
        read = Mock(side_effect=[search, response])
        pitch = check.sheets_by_fixture({"fixtures": [sheet(fixture)]})
        state = hub.collect([("bundesliga", fixture)] * 2, {}, pitch, {}, None, read, NOW + timedelta(minutes=10))
        read.assert_any_call("getLineups", {"matchId": "mainz-freiburg.08m2xll"})
        self.assertEqual(read.call_count, 2)
        later = hub.collect([("bundesliga", fixture)], state, {}, {}, None, read, NOW + timedelta(minutes=20))
        self.assertEqual(read.call_count, 2)
        self.assertEqual(later["calls"]["2026-12-13"], {"search": 1, "getLineups": 1})
        self.assertEqual(later["observations"][fixture["fixture_id"]]["first_confirmed"],
                         {"PitchAPI": "2026-12-13T14:35:00Z", "StatsHub": "2026-12-13T14:35:00Z"})

    def test_bounded_window_and_predicted_polls_are_deduplicated_and_can_retry(self):
        import statshub_upcoming_lineups as hub
        fixture = match()
        search, response = results(fixture)
        response["lineups"]["away"]["status"] = "predicted"
        read = Mock(side_effect=[search, response, response])
        pairs = [("bundesliga", fixture)]
        for moment in (NOW - timedelta(minutes=71), NOW + timedelta(minutes=21)):
            hub.collect(pairs, {}, {}, {}, None, read, moment)
        read.assert_not_called()
        state = hub.collect(pairs, {}, {}, {}, None, read, NOW)
        self.assertEqual(state["fixtures"], [])
        state = hub.collect(pairs, state, {}, {}, None, read, NOW + timedelta(minutes=1))
        self.assertEqual(read.call_count, 2)
        state = hub.collect(pairs, state, {}, {}, None, read, NOW + timedelta(minutes=10))
        self.assertEqual(state["calls"]["2026-12-13"], {"search": 1, "getLineups": 2})
        self.assertEqual(state["observations"][fixture["fixture_id"]]["first_confirmed"], {})

    def test_wrong_stats_hub_teams_are_rejected_and_existing_pair_costs_no_calls(self):
        import statshub_upcoming_lineups as hub
        fixture = match()
        search, response = results(fixture)
        response["lineups"]["away"]["teamId"] = response["lineups"]["home"]["teamId"]
        read = Mock(side_effect=[search, response])
        pairs = [("bundesliga", fixture)]
        self.assertEqual(hub.collect(pairs, {}, {}, {}, None, read, NOW)["fixtures"], [])
        two = check.sheets_by_fixture({"fixtures": [sheet(fixture)]})
        read.reset_mock()
        hub.collect(pairs, {}, two, two, None, read, NOW)
        read.assert_not_called()



    def test_provider_error_is_counted_without_leaking_response_and_next_tick_can_retry(self):
        import statshub_upcoming_lineups as hub
        fixture = match()
        search, response = results(fixture)
        read = Mock(side_effect=[search, ValueError("private connector response"), response])
        pairs = [("bundesliga", fixture)]
        log = io.StringIO()
        with redirect_stdout(log):
            state = hub.collect(pairs, {}, {}, {}, None, read, NOW)
        self.assertIn("getLineups requests for 2026-12-13 UTC: 1 today", log.getvalue())
        self.assertNotIn("private connector response", log.getvalue())
        state = hub.collect(pairs, state, {}, {}, None, read, NOW + timedelta(minutes=10))
        self.assertEqual(state["calls"]["2026-12-13"], {"search": 1, "getLineups": 2})
        self.assertEqual(len(state["fixtures"]), 1)

    def test_due_job_includes_exactly_fifteen_minutes_after_kickoff(self):
        import goalscorer_prematch as prematch
        fixture = match()
        pairs = [("bundesliga", fixture)]
        with patch("goalscorer_v3_board.lineup_fixtures", return_value=pairs):
            self.assertEqual(prematch.due_fixtures(NOW + timedelta(minutes=20)), pairs)
            self.assertEqual(prematch.due_fixtures(NOW + timedelta(minutes=20, seconds=1)), [])
