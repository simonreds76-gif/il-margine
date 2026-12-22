import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import oddspapi_backfill as bf
import oddspapi_props_backfill as pb

KEY = "secret-key-123"
CAT = [
    {"marketId": 1, "marketType": "playertotals-shots", "playerProp": True, "period": "fulltime", "handicap": 0.5,
     "outcomes": [{"outcomeId": 11, "outcomeName": "Over"}, {"outcomeId": 12, "outcomeName": "Under"}]},
    {"marketId": 2, "marketType": "playertotals-shots", "playerProp": True, "period": "fulltime", "handicap": 1.5,
     "outcomes": [{"outcomeId": 21, "outcomeName": "Over"}, {"outcomeId": 22, "outcomeName": "Under"}]},
    {"marketId": 3, "marketType": "playertotals-saves", "playerProp": True, "period": "fulltime", "handicap": 2.5,
     "outcomes": [{"outcomeId": 31, "outcomeName": "Over"}]},
    {"marketId": 4, "marketType": "players-anytimegoalscorer", "playerProp": True, "period": "fulltime", "handicap": 0,
     "outcomes": [{"outcomeId": 41, "outcomeName": "Yes"}]},
    {"marketId": 5, "marketType": "teamtotals-shots-team1", "period": "fulltime", "handicap": 12.5,
     "outcomes": [{"outcomeId": 51, "outcomeName": "Over"}]},
    {"marketId": 6, "marketType": "totals-corners", "period": "fulltime", "handicap": 9.5,
     "outcomes": [{"outcomeId": 61, "outcomeName": "Over"}]},
    {"marketId": 7, "marketType": "1x2", "period": "fulltime", "handicap": 0,
     "outcomes": [{"outcomeId": 71, "outcomeName": "1"}]},
    {"marketId": 8, "marketType": "playertotals-tackles", "playerProp": True, "period": "p1", "handicap": 0.5,
     "outcomes": [{"outcomeId": 81, "outcomeName": "Over"}]},
]


def fx(fid, start, group="premier-league", true_start=None):
    return {"fixtureId": fid, "startTime": start, "trueStartTime": true_start or start, "group": group,
            "participant1Id": "1", "participant2Id": "2", "statusId": 2}


def rec(t, price, active=True):
    return {"createdAt": t, "price": price, "limit": None, "active": active, "exchangeMeta": None}


class Scope(unittest.TestCase):
    def test_props_and_team_shots_and_corners_only(self):
        self.assertEqual(pb.props_scope(CAT), {"1", "2", "3", "5", "6", "8"})

    def test_other_names_for_the_same_player_markets_are_kept(self):
        extra = CAT + [{"marketId": 9, "marketType": "players-foulscommitted", "playerProp": True, "period": "fulltime",
                        "outcomes": [{"outcomeId": 91, "outcomeName": "Over"}]}]
        self.assertIn("9", pb.props_scope(extra))

    def test_market_ids_missing_from_the_catalogue_are_kept_and_counted(self):
        raw = {"bookmakers": {"bet365": {"markets": {"1": {"outcomes": {}}, "777": {"outcomes": {}}, "7": {"outcomes": {}}}}}}
        scope, unknown = pb.scope_for(raw, pb.props_scope(CAT), {str(r["marketId"]) for r in CAT})
        self.assertIn("777", scope)
        self.assertNotIn("7", scope)
        self.assertEqual(unknown, ["777"])


class Order(unittest.TestCase):
    def test_batches_follow_the_agreed_order(self):
        rows = [fx("a", "2026-03-01T15:00:00Z"), fx("b", "2026-09-01T15:00:00Z"), fx("c", "2026-08-22T15:00:00Z"),
                fx("d", "2026-10-01T20:00:00Z", group="champions-league"), fx("e", "2026-04-08T19:00:00Z", group="champions-league"),
                fx("f", "2026-08-10T15:00:00Z")]
        q = pb.queue(rows)
        self.assertEqual(list(q), ["top5-2026-27", "ucl-2026-27", "jan-may-2026"])
        self.assertEqual([r["fixtureId"] for r in q["top5-2026-27"]], ["f", "c", "b"])
        self.assertEqual([r["fixtureId"] for r in q["ucl-2026-27"]], ["d"])
        self.assertEqual([r["fixtureId"] for r in q["jan-may-2026"]], ["a", "e"])

    def test_pilot_spreads_across_the_season_and_stays_off_the_test_weeks_at_the_end(self):
        rows = [fx("aug", "2026-08-29T14:00:00Z"), fx("oct", "2026-10-04T14:00:00Z", group="serie-a"),
                fx("nov", "2026-11-08T14:00:00Z"), fx("dec1", "2026-12-14T14:00:00Z", group="bundesliga"),
                fx("dec2", "2026-12-20T16:30:00Z"), fx("mid", "2026-12-12T15:00:00Z")]
        picks = pb.pilot_pick(rows)
        self.assertEqual([p["fixtureId"] for p in picks], ["aug", "oct", "nov", "dec1", "dec2"])
        self.assertNotIn("mid", [p["fixtureId"] for p in picks])


class Checks(unittest.TestCase):
    def setUp(self):
        self.cat = pb.outcome_index(CAT)
        self.doc = {"fixtureId": "x", "cutoff": "2026-12-20T15:00:00Z", "counts": {"bet365": {"kept": 6, "in_play_dropped": 2}},
                    "bookmakers": {"bet365": {"markets": {
                        "1": {"outcomes": {"11": {"players": {"839956": [rec("2026-12-18T10:00:00Z", 1.30), rec("2026-12-20T14:00:00Z", 1.25)],
                                                              "999": [rec("2026-12-19T10:00:00Z", 1.5)]}}}},
                        "2": {"outcomes": {"21": {"players": {"839956": [rec("2026-12-18T10:00:00Z", 2.10)],
                                                              "999": [rec("2026-12-19T10:00:00Z", 1.4)]}}}},
                        "5": {"outcomes": {"51": {"players": {"0": [rec("2026-12-17T09:00:00Z", 1.9)]}}}}}},
                        "paddypower": {"markets": {}}}}
        self.people = {"839956": {"imp": "IMP-1", "clubs": {"IMC-1"}}}

    def test_report_covers_presence_order_links_and_first_times(self):
        out = pb.check_fixture(self.doc, self.cat, self.people, {"IMC-1", "IMC-2"})
        self.assertEqual(out["books"]["bet365"]["player_markets"], {"playertotals-shots": 2})
        self.assertEqual(out["books"]["paddypower"]["player_markets"], {})
        self.assertEqual(out["players"], {"seen": 2, "linked_by_id": 1, "linked_and_in_this_match": 1})
        self.assertEqual(out["ladder"]["checked"], 2)
        self.assertEqual(out["ladder"]["out_of_order"], 1)  # player 999: 1.5 at 0.5 then 1.4 at 1.5
        self.assertEqual(out["books"]["bet365"]["first_price"]["playertotals-shots"], "2026-12-18T10:00:00Z")
        self.assertAlmostEqual(out["books"]["bet365"]["first_active_hours_before"]["playertotals-shots"], 53.0)
        self.assertEqual(out["after_kickoff"], 0)

    def test_first_active_price_and_inactive_counts(self):
        doc = json.loads(json.dumps(self.doc))
        doc["bookmakers"]["bet365"]["markets"]["1"]["outcomes"]["11"]["players"]["839956"].insert(0, rec("2026-12-17T10:00:00Z", 1.4, active=False))
        out = pb.check_fixture(doc, self.cat, self.people, {"IMC-1"})
        b = out["books"]["bet365"]
        self.assertEqual(b["first_price"]["playertotals-shots"], "2026-12-17T10:00:00Z")
        self.assertEqual(b["first_active_price"]["playertotals-shots"], "2026-12-18T10:00:00Z")
        self.assertEqual(b["inactive_records"], 1)
        self.assertEqual(b["series_starting_inactive"], 1)

    def test_quote_after_kickoff_is_flagged(self):
        doc = json.loads(json.dumps(self.doc))
        doc["bookmakers"]["bet365"]["markets"]["1"]["outcomes"]["11"]["players"]["839956"].append(rec("2026-12-20T15:00:05Z", 1.2))
        self.assertEqual(pb.check_fixture(doc, self.cat, self.people, {"IMC-1"})["after_kickoff"], 1)


class Allowance(unittest.TestCase):
    def test_football_plan_is_enough(self):
        acct = {"subscriptions": [{"is_active": True, "sport_ids": [10], "request_limit": 10000, "request_count": 10}]}
        self.assertEqual(pb.allowance(acct), 9990)

    def test_no_football_plan_stops(self):
        with self.assertRaises(bf.Stop):
            pb.allowance({"subscriptions": [{"is_active": True, "sport_ids": [12], "request_limit": 1, "request_count": 0}]})


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class Pull(unittest.TestCase):
    def test_one_call_three_books_and_key_kept_out(self):
        calls = []

        def fake(url, params=None, **kw):
            calls.append(dict(params))
            return FakeResponse(200, {"bookmakers": {"bet365": {"markets": {"1": {"outcomes": {"11": {"players": {"839956": [
                rec("2026-12-18T10:00:00Z", 1.3)]}}}}, "7": {"outcomes": {"71": {"players": {"0": [rec("2026-12-18T10:00:00Z", 2.0)]}}}}}}}})
        bf.GAP_HISTORY = bf.RETRY_WAIT = 0
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(bf.requests, "get", side_effect=fake):
            out = pb.pull(bf.Client(KEY), Path(tmp), "top5-2026-27", fx("x", "2026-12-20T15:00:00Z"), pb.props_scope(CAT), {str(r["marketId"]) for r in CAT})
            path = Path(tmp) / "raw/top5-2026-27/2026-12/x.json.gz"
            saved = json.loads(gzip.decompress(path.read_bytes()))
            self.assertNotIn(KEY.encode(), path.read_bytes())
        self.assertEqual(out["status"], "pulled")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["bookmakers"], "bet365,paddypower,ladbrokes")
        self.assertEqual(list(saved["bookmakers"]["bet365"]["markets"]), ["1"])  # 1X2 not in scope


class FullNeedsPilot(unittest.TestCase):
    def test_full_run_refuses_until_the_pilot_report_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(pb.pilot_done(Path(tmp)))
            (Path(tmp) / "pilot").mkdir()
            (Path(tmp) / "pilot" / "report.json").write_text("{}")
            self.assertTrue(pb.pilot_done(Path(tmp)))


if __name__ == "__main__":
    unittest.main()


class Summary(unittest.TestCase):
    def test_summary_counts_across_fixtures(self):
        f = {"books": {"bet365": {"player_markets": {"playertotals-shots": 3}}, "paddypower": {"player_markets": {}}},
             "players": {"seen": 10, "linked_by_id": 8, "linked_and_in_this_match": 7}, "ladder": {"checked": 4, "out_of_order": 1},
             "after_kickoff": 0}
        out = pb.summarise([f, dict(f), {"error": "HTTP 500"}])
        self.assertEqual(out["pulled"], 2)
        self.assertEqual(out["with_player_props"], {"bet365": 2, "paddypower": 0, "ladbrokes": 0})
        self.assertEqual(out["linked_by_id_share"], 0.8)
        self.assertEqual(out["ladders_out_of_order"], 2)


class Bet365Presence(unittest.TestCase):
    def test_markets_counted_only_with_an_active_price_before_kickoff(self):
        cat = pb.outcome_index(CAT + [
            {"marketId": 20, "marketType": "players-tackles", "playerProp": True, "period": "result", "outcomes": [{"outcomeId": 201, "outcomeName": "1+"}]},
            {"marketId": 21, "marketType": "players-foulscommitted", "playerProp": True, "period": "result", "outcomes": [{"outcomeId": 211, "outcomeName": "1+"}]}])
        doc = {"bookmakers": {"bet365": {"markets": {
            "1": {"outcomes": {"11": {"players": {"5": [rec("2026-12-18T10:00:00Z", 1.3)]}}}},
            "20": {"outcomes": {"201": {"players": {"6": [rec("2026-12-18T10:00:00Z", 1.5, active=False)]}}}},
            "21": {"outcomes": {"211": {"players": {"7": [rec("2026-12-18T10:00:00Z", 1.8)]}}}}}},
            "ladbrokes": {"markets": {"20": {"outcomes": {"201": {"players": {"8": [rec("2026-12-18T10:00:00Z", 1.5)]}}}}}}}}
        self.assertEqual(pb.bet365_markets(doc, cat), ["foulscommitted", "shots"])
        self.assertEqual(pb.player_ids(doc), ["5", "6", "7", "8"])


class TopFiveSummary(unittest.TestCase):
    def test_counts_pulled_missing_markets_and_failures(self):
        rows = [fx("a", "2026-09-01T15:00:00Z"), fx("b", "2026-09-02T15:00:00Z"), fx("c", "2026-09-03T15:00:00Z")]
        index = {"a": {"status": "pulled", "bet365": ["foulscommitted", "shots", "shotsongoal", "tackles"]},
                 "b": {"status": "pulled", "bet365": ["shots"]},
                 "c": {"status": "failed", "http": "500", "attempts": 3}}
        with tempfile.TemporaryDirectory() as tmp:
            for fid in ("a", "b"):
                p = bf.raw_path(Path(tmp), "top5-2026-27", fx(fid, "2026-09-01T15:00:00Z"))
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x")
            out = pb.batch_summary(Path(tmp), "top5-2026-27", rows, index, {})
        self.assertEqual(out["pulled"], 2)
        self.assertEqual(out["failed"], [{"fixture": "c", "http": "500"}])
        self.assertEqual(out["no_bet365"], {"shots": 0, "shotsongoal": 1, "tackles": 1, "foulscommitted": 1})
        self.assertIn("2 pulled", pb.summary_line(out))


class PlayerList(unittest.TestCase):
    def test_lookup_in_chunks_saves_names_and_never_the_key(self):
        calls = []

        def fake(url, params=None, headers=None, **kw):
            calls.append((url, params, headers))
            ids = params["playerIds"].split(",")
            return FakeResponse(200, [{"playerId": int(i), "playerName": f"P {i}", "playerSlug": f"p-{i}"} for i in ids])
        pb.GAP_PLAYERS = 0
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pb.requests, "get", side_effect=fake):
            n = pb.save_players(KEY, Path(tmp), [str(i) for i in range(1, 121)], budget=100, chunk=50)
            saved = (Path(tmp) / "players" / "oddspapi-players.json").read_text()
            again = pb.save_players(KEY, Path(tmp), [str(i) for i in range(1, 121)], budget=100, chunk=50)
        self.assertEqual(n, 120)
        self.assertEqual(again, 0)
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[0][0].startswith("https://v5.oddspapi.io/en/players"))
        self.assertNotIn(KEY, saved)
        self.assertIn('"name": "P 7"', saved)
        self.assertNotIn("apiKey", json.dumps([c[1] for c in calls]))


class ReadmeWarnings(unittest.TestCase):
    def test_paddy_power_fouls_one_plus_warning_is_in_the_readme(self):
        self.assertIn("Paddy Power players-foulscommitted 1+", pb.README)
        self.assertIn("not the real price", pb.README)
