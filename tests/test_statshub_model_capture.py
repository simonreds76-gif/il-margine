"""Morning StatsHub capture for our prop models: opening prices, cards lines and referees, inside the day's share."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import statshub_model_capture as C

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)     # a Thursday


class Api:
    """Stands in for StatsHub: one EPL Saturday match with props on two pages, one Friday match with none yet."""

    def __init__(self, props=None, referee=True, refuse=None):
        self.calls, self.refuse, self.referee, self.reads_as = [], refuse, referee, {}
        self.slow = []          # match ids whose next card read gets no answer in time, one entry per read
        self.props = props if props is not None else {"fulham-v-brentford.0eqvpgz": 45, "x-v-y.1": 0}

    def read(self, name, args):
        self.calls.append((name, args))
        if self.refuse and name == self.refuse:
            error = RuntimeError("limited")
            error.status_code = 429
            raise error
        if name == "getFixturesByDate":
            if args["competitionId"] != C.LEAGUES["epl"]:
                return {"fixturesSummary": ""}
            return {"fixturesSummary": "Premier League (England) [competitionId premier-league-england.0z9xjh1]:\n"
                                       "- Sat 15:00 Fulham v Brentford (id fulham-v-brentford.0eqvpgz)\n"
                                       "- Fri 20:00 X v Y (id x-v-y.1) | lineups none\n"
                                       "- Thu 08:00 Early v Gone (id early-v-gone.2)"}
        if name == "getMatchOdds":
            return {"markets": [{"matchId": m, "line": 4.5} for m in args["matchIds"]]}
        if name == "search":
            return {"fixtures": [{"id": "fulham-v-brentford.9", "homeTeamId": "wrong", "awayTeamId": "wrong"},
                                 {"id": "fulham-v-brentford.0eqvpgz", "homeTeamId": "fulham.1", "awayTeamId": "brentford.1"}]}
        if name == "getPlayerStatsWithOdds":
            if args["matchId"] in self.slow:
                self.slow.remove(args["matchId"])
                raise type("ReadTimeout", (Exception,), {})("no answer")
            if args["teamId"] in ("fulham.1", "brentford.1"):
                args = dict(args, teamId=args["teamId"].split(".")[0].title())
                return {"teamName": args["teamId"], "players": [dict(id="p9", name=args["teamId"] + " Right", prices={"Bet365": 3.0})]}
            if args["matchId"] == "x-v-y.1":
                return {"teamName": args["teamId"], "players": [], "message": "No players/odds returned"}
            team = self.reads_as.get(args["teamId"], args["teamId"])
            return {"teamName": team, "players": [dict(id="p1", name=f"{team} One", prices={"Bet365": 3.4, "Sky Bet": 4.0}),
                                                  dict(id="p2", name=f"{team} Two", prices={})]}
        if name == "getMatchDetails":
            return {"data": {"referees": {"id": "r1", "name": "Ref One"} if self.referee else {}}}
        if name == "getPropScreener":
            total = self.props.get(args["games"][0], 0)
            start = (args["page"] - 1) * args["pageSize"]
            rows = [dict(playerId=f"p{i}", playerName=f"P{i}", statType="fouls", line=0.5, oddsType="over", bestOdds=1.5,
                         bestBookmakerName="Bet365", matchup="text", matchId=args["games"][0])
                    for i in range(start, min(total, start + args["pageSize"]))]
            return {"data": rows, "pagination": {"totalPages": -(-total // args["pageSize"]), "totalCount": total}}
        raise AssertionError(name)


def names(api, tool):
    return [a for n, a in api.calls if n == tool]


class Capture(unittest.TestCase):
    def test_a_new_match_is_saved_once_with_every_page_best_price_and_bookmaker(self):
        api = Api()
        files, state, receipt = C.capture(api, {}, NOW, openers=True)
        opener = files["openers/2026-12-12/epl-fulham-v-brentford.0eqvpgz.json.gz"]
        self.assertEqual(len(opener["rows"]), 45)
        self.assertEqual((opener["rows"][0]["bestOdds"], opener["rows"][0]["bestBookmakerName"]), (1.5, "Bet365"))
        self.assertNotIn("matchup", opener["rows"][0])
        self.assertEqual(names(api, "getPropScreener")[0]["statTypes"], ["shots", "shotsOnTarget", "fouls", "foulsWon", "tackles"])
        self.assertEqual(receipt["openers"], 1)
        again = Api()
        C.capture(again, state, NOW + timedelta(hours=1), openers=True)
        self.assertNotIn("fulham-v-brentford.0eqvpgz", [a["games"][0] for a in names(again, "getPropScreener")])

    def test_a_match_with_no_props_listed_yet_is_tried_again_next_run(self):
        files, state, _ = C.capture(Api(), {}, NOW, openers=True)
        self.assertNotIn("x-v-y.1", state["opened"])
        later = Api(props={"x-v-y.1": 3, "fulham-v-brentford.0eqvpgz": 45})
        files, state, _ = C.capture(later, state, NOW + timedelta(days=1), openers=True)
        self.assertIn("openers/2026-12-11/epl-x-v-y.1.json.gz", files)

    def test_started_matches_are_left_out_and_the_soonest_comes_first(self):
        api = Api()
        C.capture(api, {}, NOW, openers=True)
        self.assertEqual([a["games"][0] for a in names(api, "getPropScreener")][:1], ["x-v-y.1"])
        self.assertNotIn("early-v-gone.2", json.dumps(api.calls))

    def test_one_read_gives_every_matchs_cards_line(self):
        api = Api()
        files, _, receipt = C.capture(api, {}, NOW)
        self.assertEqual(names(api, "getMatchOdds"), [{"matchIds": ["x-v-y.1", "fulham-v-brentford.0eqvpgz"]}])
        self.assertIn("cards/2026-12-10-0900.json.gz", files)

    def test_card_odds_of_every_bookmaker_for_both_teams_inside_48_hours(self):
        soon = NOW + timedelta(hours=8)                          # Saturday 15:00 is now 46 hours away
        api = Api()
        files, state, receipt = C.capture(api, {}, soon)
        saved = files["card-odds/2026-12-10-1700.json.gz"]["matches"]
        self.assertEqual([(m["id"], [p["name"] for p in m["players"]]) for m in saved], [("fulham-v-brentford.0eqvpgz", ["Fulham One", "Brentford One"])])
        self.assertEqual(saved[0]["players"][0]["prices"], {"Bet365": 3.4, "Sky Bet": 4.0})
        self.assertEqual((receipt["cardOdds"], receipt["cardOddsStopped"], state["day"]["reads"]), (1, "finished", receipt["reads"]))
        self.assertEqual([a["matchId"] for a in names(api, "getPlayerStatsWithOdds")], ["x-v-y.1"] * 2 + ["fulham-v-brentford.0eqvpgz"] * 2)
        early = Api()
        files, _, _ = C.capture(early, {}, NOW)                  # Saturday is 54 hours away, Friday has no odds yet
        self.assertFalse([f for f in files if f.startswith("card-odds/")])
        self.assertEqual({a["matchId"] for a in names(early, "getPlayerStatsWithOdds")}, {"x-v-y.1"})

    def test_a_club_read_as_another_one_is_read_again_by_its_own_id(self):   # 2 Jan 2027: Brentford came back as Brentford B
        api = Api()
        api.reads_as = {"Brentford": "Brentford B"}
        files, _, _ = C.capture(api, {}, NOW + timedelta(hours=8))
        self.assertEqual([p["name"] for p in files["card-odds/2026-12-10-1700.json.gz"]["matches"][0]["players"]], ["Fulham One", "Brentford Right"])
        self.assertEqual(names(api, "getPlayerStatsWithOdds")[-1]["teamId"], "brentford.1")
        self.assertEqual([a["query"] for a in names(api, "search")], ["Fulham v Brentford"])

    def test_one_slow_answer_does_not_end_the_card_odds(self):                # 2 Jan 2027: 7 matches of 30 that morning
        soon, last = NOW + timedelta(hours=8), "fulham-v-brentford.0eqvpgz"
        api = Api()
        api.slow = ["x-v-y.1"]                                   # slow once: read again
        _, state, receipt = C.capture(api, {}, soon)
        self.assertEqual((receipt["cardOdds"], receipt["cardOddsStopped"], receipt["cardOddsMissed"]), (1, "finished", 0))
        self.assertEqual(receipt["reads"], len(api.calls))       # the second try is counted too
        api = Api()
        api.slow = ["x-v-y.1"] * 2                               # slow twice: that match is left out, the next is read
        files, _, receipt = C.capture(api, {}, soon)
        self.assertEqual((receipt["cardOdds"], receipt["cardOddsStopped"], receipt["cardOddsMissed"]), (1, "finished", 1))
        self.assertEqual([m["id"] for m in files["card-odds/2026-12-10-1700.json.gz"]["matches"]], [last])
        api = Api()
        api.slow = ["x-v-y.1"] * 2 + [last] * 2                  # two matches in a row: StatsHub is down, stop
        _, _, receipt = C.capture(api, {}, soon)
        self.assertEqual((receipt["cardOdds"], receipt["cardOddsMissed"]), (0, 2))
        self.assertTrue(receipt["cardOddsStopped"].startswith("StatsHub refused (ReadTimeout)"))

    def test_card_odds_stop_in_time_and_never_stop_the_lab(self):
        day = {"day": {"date": "2026-12-10", "reads": C.CARD_CAP - 3}}
        api = Api()
        _, state, receipt = C.capture(api, day, NOW)
        self.assertEqual((names(api, "getPlayerStatsWithOdds"), receipt["cardOddsStopped"], receipt["stopped"]), ([], "share used", "finished"))
        full = {"day": {"date": "2026-12-10", "reads": 0, "cardNames": [str(i) for i in range(C.CARD_NAMES - 2)]}}
        api = Api()
        C.capture(api, full, NOW)
        self.assertEqual(names(api, "getPlayerStatsWithOdds"), [])
        _, state, receipt = C.capture(Api(refuse="getPlayerStatsWithOdds"), {}, NOW)
        self.assertTrue(receipt["cardOddsStopped"].startswith("StatsHub refused"))
        self.assertIsNone(C.report_for_lab(receipt, state)["providerStop"])
        self.assertIn("referees.json", C.capture(Api(refuse="getPlayerStatsWithOdds"), {}, NOW)[0])

    def test_the_referee_is_read_once_inside_48_hours_and_only_saved_when_named(self):
        api = Api(referee=False)
        _, state, _ = C.capture(api, {}, NOW)
        self.assertEqual([a["matchId"] for a in names(api, "getMatchDetails")], ["x-v-y.1"])   # Saturday is 54 hours away
        self.assertEqual(state["referees"], {})
        named = Api()
        files, state, _ = C.capture(named, state, NOW + timedelta(hours=2))
        self.assertEqual(state["referees"]["x-v-y.1"]["name"], "Ref One")
        once = Api()
        C.capture(once, state, NOW + timedelta(hours=3))
        self.assertNotIn("x-v-y.1", [a["matchId"] for a in names(once, "getMatchDetails")])

    def test_the_days_share_is_never_exceeded_and_starts_again_next_day(self):
        state = {"day": {"date": "2026-12-10", "reads": C.CAPTURE_CAP - 3}}
        api = Api()
        _, state, receipt = C.capture(api, state, NOW)
        self.assertEqual(len(api.calls), 3)
        self.assertEqual((receipt["reads"], receipt["stopped"]), (C.CAPTURE_CAP, "daily share used"))
        tomorrow = Api()
        _, _, receipt = C.capture(tomorrow, state, NOW + timedelta(days=1))
        self.assertGreater(len(tomorrow.calls), 3)

    def test_a_refusal_stops_cleanly_keeps_what_was_read_and_tells_the_lab(self):
        files, state, receipt = C.capture(Api(refuse="getPropScreener"), {}, NOW, openers=True)
        self.assertEqual(receipt["stopped"], "StatsHub refused (429)")
        self.assertIn("state.json", files)
        self.assertEqual(state["opened"], {})
        self.assertEqual(C.report_for_lab(receipt, state)["providerStop"], "StatsHub refused (429)")
        self.assertIsNone(C.report_for_lab(dict(receipt, stopped="finished"), state)["providerStop"])

    def test_the_lab_report_lists_the_days_fixtures_in_the_labs_own_format(self):
        _, state, receipt = C.capture(Api(), {}, NOW)
        report = C.report_for_lab(receipt, state)
        self.assertEqual(report["fixtures"][0], {"id": "x-v-y.1", "league": "Premier League", "ko": "2026-12-11T20:00:00Z",
                                                 "home": "X", "away": "Y"})
        _, state, receipt = C.capture(Api(refuse="getFixturesByDate"), state, NOW + timedelta(minutes=25))
        self.assertEqual(len(C.report_for_lab(receipt, state)["fixtures"]), 2)   # kept from the first run

    def test_rows_with_a_day_and_month_are_read_too(self):
        class Dated(Api):
            def read(self, name, args):
                if name == "getFixturesByDate" and args["competitionId"] == C.LEAGUES["serie-a"]:
                    self.calls.append((name, args))
                    return {"fixturesSummary": "Serie A (Italy) [competitionId serie-a-italy.17atem7]:\n"
                                               "- Fri 11 Dec 19:45 Udinese v Frosinone (id udinese-v-frosinone.1ymvpqc)\n"
                                               "- Sat 12 Dec 14:00 Roma v Lazio (id roma-v-lazio.1)"}
                return super().read(name, args)
        matches = C.fixtures(C.Reader(Dated(), 0), NOW)
        udinese = next(m for m in matches if m["id"] == "udinese-v-frosinone.1ymvpqc")
        self.assertEqual((udinese["kickoff"], udinese["home"], udinese["league"]), ("2026-12-11T19:45:00Z", "Udinese", "serie-a"))
        self.assertIn("roma-v-lazio.1", [m["id"] for m in matches])

    def test_by_default_no_player_screens_are_read_because_statshub_caps_names_a_day(self):
        api = Api()
        files, state, receipt = C.capture(api, {}, NOW)
        self.assertEqual(names(api, "getPropScreener"), [])
        self.assertEqual(receipt["openers"], 0)
        self.assertIn("cards/2026-12-10-0900.json.gz", files)

    def test_a_refusal_keeps_statshubs_own_reason(self):
        class Limited(Api):
            def read(self, name, args):
                if name == "getMatchOdds":
                    error = RuntimeError("StatsHub tool unavailable: getMatchOdds")
                    error.detail = "Daily entity limit reached (200)"
                    raise error
                return super().read(name, args)
        _, _, receipt = C.capture(Limited(), {}, NOW)
        self.assertEqual(receipt["stopped"], "StatsHub refused (RuntimeError): Daily entity limit reached (200)")

    def test_files_are_written_gzipped_and_state_as_plain_json(self):
        files, _, _ = C.capture(Api(), {}, NOW, openers=True)
        with tempfile.TemporaryDirectory() as folder:
            C.write(files, folder)
            with gzip.open(Path(folder) / "openers/2026-12-12/epl-fulham-v-brentford.0eqvpgz.json.gz", "rt") as handle:
                self.assertEqual(len(json.load(handle)["rows"]), 45)
            self.assertIn("opened", json.loads((Path(folder) / "state.json").read_text()))

    def test_props_come_first_the_lab_only_gets_what_is_left_inside_statshubs_300(self):
        self.assertEqual(C.CAPTURE_CAP + C.SPARE, 300)
        self.assertEqual(C.CAPTURE_CAP, 280)


if __name__ == "__main__":
    unittest.main()
