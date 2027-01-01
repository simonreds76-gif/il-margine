import sys
import unittest
from unittest.mock import Mock, patch
from datetime import timedelta
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tennis_sharp_feed as pilot
import price_drop_watch as watch

START=pilot.utc("2026-11-19T12:00:00Z")

def event(event_id=100, **kw):
    e=dict(sport_id=2,event_id=event_id,league_name="ATP Challenger Helsinki - Qualifiers",
           home="Test Home",away="Test Away",starts=START.isoformat(),event_type="prematch",is_have_odds=True,
           periods={"num_0":{"number":0,"status":"open","money_line":{"home":2.30,"away":1.65}}})
    return {**e, **kw}

def snap(events,minutes):
    return pilot.board_rows({"sport_id":2,"events":events},START-timedelta(minutes=minutes))

class StorageReadTests(unittest.TestCase):
    def test_timeout_on_latest_then_identical_successful_read(self):
        store = object.__new__(pilot.Store)
        store.base, store.headers = "https://example.invalid", {}
        ok = Mock(status_code=200)
        ok.json.return_value = {"observed": START.isoformat()}
        with patch("tennis_sharp_feed.time.sleep"), patch("tennis_sharp_feed.requests.request",
                side_effect=[pilot.requests.ReadTimeout(), ok]) as request:
            self.assertEqual(store.get("latest.json"), ok.json.return_value)
            self.assertEqual(request.call_count, 2)
            self.assertEqual(*request.call_args_list)

    def test_uncertain_write_is_attempted_only_once(self):
        store = object.__new__(pilot.Store)
        store.base, store.headers = "https://example.invalid", {}
        with patch("tennis_sharp_feed.requests.request", side_effect=pilot.requests.ReadTimeout()) as request:
            with self.assertRaises(pilot.requests.ReadTimeout):
                store.put("attempts/slot", {"run":1})
            request.assert_called_once()


class ClockTest(unittest.TestCase):
    def test_only_the_requested_utc_quarter_can_run(self):
        now = pilot.utc("2026-11-19T15:29:59Z")
        slot = pilot.utc("2026-11-19T15:15:00Z")
        for requested in (None, "", "2026-11-19T15:15:00Z"):
            self.assertEqual(pilot.requested_quarter(now, requested), slot)
        for requested in ("2026-11-19T15:00:00Z", "2026-11-19T15:30:00Z"):
            self.assertIsNone(pilot.requested_quarter(now, requested))
        for requested in ("bad", "2026-11-19T15:14:00Z", "2026-11-19T15:15:01Z"):
            with self.assertRaises(ValueError):
                pilot.requested_quarter(now, requested)

    def test_expired_dispatch_does_no_io(self):
        from unittest.mock import patch
        with patch.dict(pilot.os.environ, DROP_SHOT_SCHEDULED_SLOT="2000-01-01T00:00:00Z"):
            with patch.object(pilot, "Store", side_effect=AssertionError("unexpected access")):
                pilot.run()


class LatestSnapshotStorageTest(unittest.TestCase):
    previous = {"observed":"2026-11-26T13:22:00Z","guards":{}}
    current = {"observed":"2026-11-26T13:37:13Z","guards":{"example":{"issued":True}}}

    def setUp(self):
        self.store = pilot.Store.__new__(pilot.Store)
        self.store.request = Mock()
        sleeper = patch.object(pilot.time, "sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_gateway_error_after_commit_checks_exact_payload_without_rewriting(self):
        stored = Mock(status_code=200)
        stored.json.return_value = self.current
        self.store.request.side_effect = [Mock(status_code=520), stored]
        self.store.save_latest(self.previous,self.current)
        post, read = self.store.request.call_args_list
        self.assertEqual((post.args[0],read.args[0]),("POST","GET"))
        self.assertEqual(post.kwargs["json"],self.current)
        self.assertEqual(read.kwargs["headers"]["Cache-Control"],"no-cache")
        self.assertTrue(read.kwargs["params"]["verify"])

    def test_timeout_before_commit_retries_only_identical_latest_write(self):
        stored = Mock(status_code=200)
        stored.json.return_value = self.previous
        self.store.request.side_effect = [pilot.requests.Timeout(), Mock(status_code=503), stored, Mock(status_code=200)]
        self.store.save_latest(self.previous,self.current)
        calls = self.store.request.call_args_list
        self.assertEqual([c.args[0] for c in calls],["POST","GET","GET","POST"])
        self.assertEqual(calls[0],calls[-1])

    def test_conflicting_checkpoint_and_permanent_errors_are_not_overwritten(self):
        conflict = Mock(status_code=200)
        conflict.json.return_value = dict(self.current,guards={})
        self.store.request.side_effect = [Mock(status_code=520),conflict]
        with self.assertRaisesRegex(RuntimeError,"changed during recovery"):
            self.store.save_latest(self.previous,self.current)
        self.assertEqual(self.store.request.call_count,2)
        self.store.request.reset_mock()
        self.store.request.side_effect = [Mock(status_code=403)]
        with self.assertRaisesRegex(RuntimeError,"403"):
            self.store.save_latest(self.previous,self.current)
        self.assertEqual(self.store.request.call_count,1)

    def test_persistent_failure_is_bounded_and_reads_after_last_write(self):
        prior = Mock(status_code=200)
        prior.json.return_value = self.previous
        self.store.request.side_effect = [Mock(status_code=520),prior]*3
        with self.assertRaisesRegex(pilot.TemporaryStorageError,"after retries"):
            self.store.save_latest(self.previous,self.current)
        self.assertEqual([c.args[0] for c in self.store.request.call_args_list],["POST","GET"]*3)


class MatchWinnerTest(unittest.TestCase):
    def test_limits_follow_exact_line_through_reversal_without_period_fallback(self):
        parent = event(201, home="Zulu", away="Alpha")
        parent["periods"]["num_0"]["meta"] = {"max_moneyline": 1200}
        games = event(202, home="Zulu (Games)", away="Alpha (Games)", parent_id=201,
                      periods={"num_0":{"status":"open","meta":{"max_total":3500},
                               "spreads":{"-2.5":{"hdp":-2.5,"home":1.9,"away":2,"max":"100"},
                                          "-1.5":{"hdp":-1.5,"home":1.8,"away":2}},
                               "totals":{"21.5":{"points":21.5,"over":1.9,"under":2,"max":0,"currency":"USD"}}}})
        row = snap([parent, games], 30)["events"]["201"]
        markets = dict(pilot.desk_games.pairs(row))
        self.assertEqual(markets["spreads:2.5"]["reported_market_max"], {"amount":100})
        self.assertEqual(markets["totals:21.5"]["reported_market_max"], {"amount":0,"currency":"USD"})
        self.assertNotIn("reported_market_max", markets["spreads:1.5"])
        self.assertNotIn("reported_market_max", markets["winner"])
        self.assertEqual(row["match_period_limits"], {"max_moneyline":1200})
        self.assertEqual(row["games_period_limits"], {"max_total":3500})
        for value in (None, -1, "nan", "infinity", True, {}, "unpriced"):
            self.assertIsNone(pilot.reported_market_max({"max":value}))

    def test_wta_and_125_have_separate_labels_and_exact_games_contracts(self):
        parent = event(201,league_name="WTA 125k Colina - SF",home="Player Z",away="Player A")
        games = event(202,league_name=parent["league_name"],home="Player Z (Games)",away="Player A (Games)",
                      parent_id=201, periods={"num_0":{"status":"open",
                      "spreads":{"-2.5":{"hdp":-2.5,"home":1.87,"away":1.99}},
                      "totals":{"21.5":{"points":21.5,"over":1.91,"under":1.95}}}})
        board = snap([parent,games,event(203,league_name="WTA Dubai - SF"),
                      event(204,league_name="ITF Women Paris - R1"),event(205,league_name="WTA Tokyo Doubles")],35)
        self.assertEqual(set(board["events"]),{"201","203","204"})
        self.assertEqual(board["events"]["201"]["tour"],"WTA 125")
        self.assertEqual(board["events"]["203"]["tour"],"WTA")
        self.assertEqual(board["events"]["204"]["tour"],"ITF Women")
        markets=board["events"]["201"]["contracts"]
        self.assertEqual(markets["spreads:2.5"]["labels"],["Player A +2.5 games","Player Z -2.5 games"])
        self.assertEqual(markets["spreads:2.5"]["prices"],[1.99,1.87])
        self.assertEqual(markets["totals:21.5"]["prices"],[1.91,1.95])
        wrong=snap([parent,dict(games,parent_id=999)],35)
        self.assertNotIn("contracts",wrong["events"]["201"])


    def test_davis_cup_tie_and_singles_feed_separate_atp_alerts(self):
        from copy import deepcopy
        import desk_games
        league = "Davis Cup - Tie Winner"
        tie = event(220, league_name=league, home="Italy", away="South Korea")
        single = event(221, league_name="Davis Cup - QF", home="Jiri Lehecka", away="Felix Auger-Aliassime")
        children = []
        for parent in (tie, single):
            parent["periods"]["num_0"]["money_line"]["max"] = 500
            children.append(event(parent["event_id"]+10, league_name=parent["league_name"], parent_id=parent["event_id"],
                home=parent["home"]+" (Games)", away=parent["away"]+" (Games)", periods={"num_0":{"status":"open",
                "totals":{"21.5":{"points":21.5,"over":1.9,"under":1.95,"max":900}},
                "spreads":{"-2.5":{"hdp":-2.5,"home":1.88,"away":1.98,"max":750}}}}))
        wrong = [event(301, league_name=league,home="Player A",away="Player B"),
                 event(302, league_name="Davis Cup - QF",home="Great Britain",away="South Korea"),
                 event(303, league_name="ATP Davis Cup - Outright"),
                 event(304, league_name="Davis Cup Doubles - QF"),
                 event(305, league_name="Davis Cup - QF",home="Winner of QF",away="Tomas Machac")]
        rows = [tie,single,*children,*wrong]
        a = snap(rows,60)
        self.assertEqual(set(a["events"]),{"220","221"})
        self.assertTrue(all(e["tour"] == "ATP" for e in a["events"].values()))
        self.assertNotIn("contracts",a["events"]["220"])
        self.assertEqual(set(a["events"]["221"]["contracts"]),{"totals:21.5","spreads:2.5"})
        self.assertNotEqual(a["events"]["220"]["fixture"],a["events"]["221"]["fixture"])
        state,_ = pilot.advance({},a,track_first=False)
        desk_games.compare({},a,state,set())
        newer = deepcopy(rows)
        for row in newer[:2]:
            row["periods"]["num_0"]["money_line"]["home"] = 1.75
        b = snap(newer,45)
        state2,_ = pilot.advance(state,b,track_first=False)
        batch = desk_games.compare(state,b,state2,set())
        alerts = desk_games.alert_moves(batch)
        self.assertEqual({m["selection"] for m in alerts},{"Italy", "Jiri Lehecka"})
        self.assertIn(league,watch.roundup_text(alerts,b["observed"]))
        later = deepcopy(newer)
        for row in later[:2]:
            row["periods"]["num_0"]["money_line"]["home"] = 1.50
        c = snap(later,30)
        state3,_ = pilot.advance(state2,c,track_first=False)
        self.assertFalse(desk_games.alert_moves(desk_games.compare(state2,c,state3,set())))
        self.assertFalse(snap([tie, dict(tie,event_type="live")],30)["events"])

    def test_united_cup_singles_join_their_own_tour_and_nothing_else_does(self):
        import desk_games
        men, women = "United Cup Men Singles - Round Robin", "United Cup Women's Singles - Round Robin"
        his = event(401, league_name=men, home="Dino Prizmic", away="Alexander Shevchenko")
        hers = event(402, league_name=women, home="Donna Vekic", away="Yulia Putintseva")
        games = event(411, league_name=men, parent_id=401, home="Dino Prizmic (Games)", away="Alexander Shevchenko (Games)",
                      periods={"num_0": {"status": "open", "totals": {"21.5": {"points": 21.5, "over": 1.9, "under": 1.95, "max": 900}}}})
        wrong = [event(501, league_name="United Cup - Tie Winner", home="Croatia", away="Kazakhstan"),
                 event(502, league_name=men, home="Croatia", away="Kazakhstan"),
                 event(503, league_name="ATP United Cup", home="Poland", away="Great Britain"),
                 event(504, league_name="United Cup Mixed Doubles", home="Iga Swiatek", away="Belinda Bencic"),
                 event(505, league_name="United Cup Men - Outright", home="Team One", away="Team Two"),
                 event(506, league_name="United Cup", home="Dino Prizmic", away="Hubert Hurkacz"),
                 event(507, league_name="Manchester United Cup Men", home="Player One", away="Player Two")]
        for e in (his, hers):
            e["periods"]["num_0"]["money_line"]["max"] = 500
        a = snap([his, hers, games, *wrong], 60)
        self.assertEqual({k: v["tour"] for k, v in a["events"].items()}, {"401": "ATP", "402": "WTA"})
        self.assertEqual(set(a["events"]["401"]["contracts"]), {"totals:21.5"})
        self.assertEqual(a["excluded"]["united_cup_unclear"], 6)
        self.assertEqual(a["excluded"]["other_tour"], 1)
        # Other spellings a price board could use.
        for name, tour in (("ATP United Cup - Group A", "ATP"), ("WTA United Cup - Final", "WTA"), ("United Cup Women - QF", "WTA"), ("United Cup (M)", "ATP")):
            self.assertEqual(snap([dict(his, league_name=name)], 60)["events"]["401"]["tour"], tour)
        state, _ = pilot.advance({}, a, track_first=False)
        desk_games.compare({}, a, state, set())
        moved = [dict(e, periods={"num_0": {"number": 0, "status": "open", "money_line": {"home": 1.75, "away": 2.0, "max": 500}}}) for e in (his, hers)]
        b = snap(moved, 45)
        state2, _ = pilot.advance(state, b, track_first=False)
        alerts = desk_games.alert_moves(desk_games.compare(state, b, state2, set()))
        self.assertEqual({(m["tour"], m["selection"]) for m in alerts}, {("ATP", "Dino Prizmic"), ("WTA", "Donna Vekic")})

    def test_log_names_team_events_so_a_new_spelling_shows(self):
        board = {"events": [event(1, league_name="United Cup X"), event(2, league_name="United Cup X"), event(3, league_name="ITF Women"), None]}
        self.assertEqual(pilot.team_event_summary(board), "Team events on the board: United Cup X 2.")
        self.assertEqual(pilot.team_event_summary({}), "Team events on the board: none.")

    def test_log_names_the_tours_the_desk_leaves_out(self):
        """What a tour is called, how many are singles match winners, and how many of those have odds and a max bet."""
        capped = {"num_0": {"number": 0, "status": "open", "money_line": {"home": 2.3, "away": 1.65}, "meta": {"max_money_line": 250}}}
        board = {"events": [
            event(1), event(2, league_name="WTA Tokyo - R1"), event(3, league_name="United Cup Men Singles"), event(4, league_name="Davis Cup - World Group"),
            event(5, league_name="Exhibition Six Kings Slam", periods=capped), event(6, league_name="Exhibition Six Kings Slam"),
            event(7, league_name="Exhibition Six Kings Slam", home="Test Home (Games)", away="Test Away (Games)"),
            event(8, league_name="ITF Women Doha - SF"), event(9, league_name="UTR Pro - Round Robin", is_have_odds=False), None]}
        self.assertEqual(pilot.other_tour_summary(board),
            "Other tours on the board (events/singles/with odds/with max bet): Exhibition Six Kings Slam 3/2/2/1; UTR Pro - Round Robin 1/1/0/0.")
        self.assertEqual(pilot.other_tour_summary({}), "Other tours on the board (events/singles/with odds/with max bet): none.")

    def test_itf_singles_are_on_the_board_under_their_own_tour(self):
        s = snap([event(1, league_name="ITF Men Bali - R16"), event(2, league_name="ITF Women Pune - R16", home="Ann Lee", away="Eva Roy"),
                  event(3, league_name="ITF Men Bali Doubles - SF"), event(4, league_name="ITF Juniors Bali - R1")], 30)
        self.assertEqual({k: v["tour"] for k, v in s["events"].items()}, {"1": "ITF Men", "2": "ITF Women"})
        self.assertEqual((s["excluded"]["non_match_winner_or_placeholder"], s["excluded"]["other_tour"]), (1, 1))

    def test_itf_reaches_telegram_only_from_500_dollars(self):
        """The same rule as ATP and WTA: the max bet decides, not the tour."""
        import desk_games
        def moves(cap):
            odds = lambda home: {"num_0": {"number": 0, "status": "open", "money_line": {"home": home, "away": 1.65}, "meta": {"max_money_line": cap}}}
            first = snap([event(1, league_name="ITF Men Bali - R16", periods=odds(2.3))], 60)
            state, _ = pilot.advance({}, first, track_first=False)
            desk_games.compare({}, first, state, set())
            second = snap([event(1, league_name="ITF Men Bali - R16", periods=odds(2.0))], 45)
            state2, _ = pilot.advance(state, second, track_first=False)
            batch = desk_games.compare(state, second, state2, set())
            self.assertEqual(batch["compared_by_circuit"], {"ATP": 0, "WTA": 0, "ITF": 1})
            return batch["moves"], desk_games.alert_moves(batch)
        seen, sent = moves(450)
        self.assertEqual((len(seen), sent), (1, []))
        seen, sent = moves(500)
        self.assertEqual([(m["tour"], m["selection"]) for m in sent], [("ITF Men", "Test Home")])
        text = watch.roundup_text(sent, "2026-11-19T10:00:00Z")
        self.assertIn("\nITF\n", text)
        self.assertIn("ITF Men Bali - R16", text)

    def test_itf_bets_settle_only_from_the_same_itf_event(self):
        from drop_desk_history import mens_grade, tournament_labels
        now, names = pilot.utc("2027-01-20T00:00:00Z"), {1: "player one", 2: "player two"}
        def grade(league, name, rnd=5, tour="ITF Men", played="2027-01-06"):
            games = [{"tour_id": 5, "round_id": rnd, "winner_id": 1, "loser_id": 2, "result": "6-3 6-4", "date": played}]
            ticket = dict(tour=tour, league=league, player="Player One", opponent="Player Two", start="2027-01-06T09:00:00Z")
            return (mens_grade(ticket, {5: {"name": name, "date": "2027-01-04"}}, [], games, names, now) or {}).get("result")
        self.assertEqual(grade("ITF Men Bali - R16", "M15 Bali"), "Won")
        self.assertEqual(grade("ITF Men Bali - R16", "M25 Bali 12"), "Won")
        self.assertEqual(grade("ITF Men Sharm El Sheikh - R16", "M15 Sharm ElSheikh 3"), "Won")
        self.assertEqual(grade("ITF Men M25 Bali - R1", "M25+H Bali", rnd=4), "Won")
        for wrong in ((("ITF Men Bali - R16", "Bali Challenger"), {}), (("ITF Men Bali - R16", "Bali Open - Bali"), {}),
                      (("ATP Bali - R16", "M15 Bali"), {"tour": "ATP"}), (("ATP Challenger Bali - R16", "M15 Bali"), {"tour": "Challenger"}),
                      (("ITF Men Bali - R16", "M15 Monastir"), {}), (("ITF Men Bali - R16", "M15 Bali"), {"rnd": 4}),
                      (("ITF Men Bali - R16", "M15 Bali"), {"played": "2027-01-09"})):
            self.assertIsNone(grade(*wrong[0], **wrong[1]), wrong)
        self.assertFalse(tournament_labels("W35 Pune") & tournament_labels("Pune Open - Pune"))

    def test_a_match_the_board_named_badly_is_found_by_its_two_players(self):
        """The board sent "ATP Challenger" with no town, or a shorter name than the archive."""
        import drop_desk_history as history
        now = pilot.utc("2027-01-20T00:00:00Z")
        people = [{"id": 1, "name": "James Kent Trotter"}, {"id": 2, "name": "Max Purcell"}, {"id": 3, "name": "Pedro Liborio"}, {"id": 4, "name": "Ana Purcell"}]
        tours = {5: {"id": 5, "name": "Bangkok Open 4 - Bangkok Challenger", "date": "2027-01-04"}, 6: {"id": 6, "name": "M15 Bali", "date": "2027-01-04"}}
        def grade(games, player="James Trotter", opponent="Max Purcell", league="ATP Challenger Nonthaburi - R1", tour="Challenger"):
            rows = [dict({"tour_id": 5, "round_id": 4, "winner_id": 1, "loser_id": 2, "result": "6-3 6-4", "date": "2027-01-06"}, **g) for g in games]
            ticket = dict(tour=tour, league=league, player=player, opponent=opponent, start="2027-01-06T09:00:00Z")
            def api(table, fields, **filters):
                if table == "oncourt_tours":
                    return list(tours.values())
                if table == "oncourt_players":
                    return people
                return [] if "date" not in filters else [r for r in rows if filters["date"] == "eq." + r["date"]]
            with patch.object(history, "api_rows", side_effect=api):
                return (history.mens_grades([ticket], now)[0] or {}).get("result")
        self.assertEqual(grade([{}]), "Won")
        self.assertEqual(grade([{}], league="ATP Challenger"), "Won")
        self.assertEqual(grade([{}], player="Max Purcell", opponent="James Trotter"), "Lost")
        # Another day, another level, one shared name, two short names, or two possible matches: still no result.
        self.assertIsNone(grade([{"date": "2027-01-08"}]))
        self.assertIsNone(grade([{"tour_id": 6}]))
        self.assertIsNone(grade([{"loser_id": 4}]))
        self.assertIsNone(grade([{}], opponent="M Purcell"))
        self.assertIsNone(grade([{}, {"round_id": 5, "date": "2027-01-07"}]))

    def test_several_bets_on_a_badly_named_match_all_settle(self):
        """The full record holds up to four entries per match. Each must see one result, and a bet tied to its match earlier is looked up again."""
        import drop_desk_history as history
        now = pilot.utc("2027-01-20T00:00:00Z")
        game = {"tour_id": 5, "round_id": 2, "winner_id": 1, "loser_id": 2, "result": "6-3 6-4", "date": "2027-01-06"}
        def api(table, fields, **filters):
            if table == "oncourt_tours":
                return [{"id": 5, "name": "Bangkok Open 4 - Bangkok Challenger", "date": "2027-01-04"}]
            if table == "oncourt_players":
                return [{"id": 1, "name": "James Trotter"}, {"id": 2, "name": "Max Purcell"}]
            return [dict(game)] if filters.get("date") == "eq." + game["date"] else []
        def ticket(player, opponent, **more):
            return dict(tour="Challenger", league="ATP Challenger", player=player, opponent=opponent, start="2027-01-06T09:00:00Z", **more)
        bets = [ticket("James Trotter", "Max Purcell"), ticket("James Trotter", "Max Purcell"), ticket("Max Purcell", "James Trotter"),
                ticket("James Trotter", "Max Purcell", binding=[5, 2, 1, 2])]
        results = lambda rows: [(g or {}).get("result") for g in rows]
        with patch.object(history, "api_rows", side_effect=api):
            self.assertEqual(results(history.mens_grades(bets, now)), ["Won", "Won", "Lost", "Won"])
            self.assertEqual(results(history.mens_grades(bets[3:], now)), ["Won"])

    def test_itf_women_settle_from_their_own_file_and_nowhere_else(self):
        import drop_desk_history as history
        now = pilot.utc("2027-01-20T00:00:00Z")
        packet = {"schema": 1, "completed_at": "2027-01-19T10:00:00Z", "voids": [], "players": {"1": "Ann Lee", "2": "Eva Roy"},
                  "tours": [{"id": 7, "name": "W35 Pune", "date": "2027-01-04"}],
                  "games": [{"tour_id": 7, "round_id": 5, "winner_id": 2, "loser_id": 1, "result": "7-5 6-2", "date": "2027-01-06"}]}
        ticket = dict(tour="ITF Women", league="ITF Women Pune - R16", player="Ann Lee", opponent="Eva Roy", start="2027-01-06T05:00:00Z")
        with patch.object(history, "womens_archive", side_effect=lambda path=history.WOMENS_ARCHIVE: packet if path == history.WOMENS_ITF_ARCHIVE else None), \
                patch.object(history, "wta_scoreboard", side_effect=AssertionError("not for ITF")):
            self.assertEqual(history.womens_result(ticket, now)[1]["result"], "Lost")
            self.assertIsNone(history.womens_result({**ticket, "league": "ITF Women Delhi - R16"}, now))

    def test_united_cup_singles_settle_from_their_own_results(self):
        from drop_desk_history import mens_grade, wta_result
        now, start = pilot.utc("2027-01-03T00:00:00Z"), "2027-01-01T02:00:00Z"
        tours = {7: {"name": "United Cup - Australia", "date": "2027-01-01"}, 8: {"name": "Test Open - Brisbane", "date": "2027-01-01"}}
        names = {1: "dino prizmic", 2: "alexander shevchenko"}
        row = {"round_id": 8, "winner_id": 1, "loser_id": 2, "result": "6-3 6-4", "date": "2027-01-01"}
        ticket = dict(tour="ATP", league="United Cup Men Singles - Round Robin", player="Alexander Shevchenko", opponent="Dino Prizmic", start=start)
        self.assertEqual(mens_grade(dict(ticket), tours, [], [dict(row, tour_id=7)], names, now)["result"], "Lost")
        self.assertIsNone(mens_grade(dict(ticket), tours, [], [dict(row, tour_id=8)], names, now))
        self.assertIsNone(mens_grade(dict(ticket), tours, [], [dict(row, tour_id=7, date="2027-01-05")], names, now))
        side = lambda i, name, won, sets: {"id": i, "winner": won, "athlete": {"displayName": name}, "linescores": [{"value": v} for v in sets]}
        game = {"id": "9", "date": "2027-01-01T03:30Z", "round": {"displayName": "Group Stage"}, "venue": {"fullName": "Perth, Australia"},
                "status": {"type": {"completed": True, "state": "post", "name": "STATUS_FINAL"}},
                "competitors": [side("1", "Donna Vekic", True, (6, 7)), side("2", "Yulia Putintseva", False, (4, 5))]}
        event_ = lambda name: {"id": "918", "name": name, "groupings": [{"grouping": {"slug": "womens-singles"}, "competitions": [game]}]}
        hers = dict(tour="WTA", league="United Cup Women Singles - Round Robin", player="Donna Vekic", opponent="Yulia Putintseva", start=start)
        self.assertEqual(wta_result(hers, [event_("United Cup")])[1], {"score": "6-4 7-5", "result": "Won"})
        self.assertIsNone(wta_result(hers, [event_("Brisbane International")]))

    def test_main_tour_labels_match_the_results_archive(self):
        """The board writes the city, the archive writes "event - city"."""
        from drop_desk_history import mens_grade
        now, names = pilot.utc("2027-01-20T00:00:00Z"), {1: "player one", 2: "player two"}
        def grade(league, name, rnd, tour="ATP", day="2027-01-06", played=None, began="2027-01-04"):
            score = "6-3 6-4 6-4" if "Australian" in league and rnd >= 4 else "6-3 6-4"
            games = [{"tour_id": 5, "round_id": rnd, "winner_id": 1, "loser_id": 2, "result": score, "date": played or day}]
            ticket = dict(tour=tour, league=league, player="Player One", opponent="Player Two", start=day + "T09:00:00Z")
            return (mens_grade(ticket, {5: {"name": name, "date": began}}, [], games, names, now) or {}).get("result")
        for league, name, rnd in (("ATP Brisbane - R1", "Brisbane International - Brisbane", 4), ("ATP Hong Kong - R16", "Hong Kong Tennis Open - Hong Kong", 5),
                                  ("ATP Brisbane - Qualifiers", "Brisbane International - Brisbane", 2), ("ATP Australian Open - R3", "Australian Open - Melbourne", 6),
                                  ("ATP Australian Open - R4", "Australian Open - Melbourne", 7), ("ATP Adelaide - Final", "Adelaide International - Adelaide", 12)):
            self.assertEqual(grade(league, name, rnd), "Won", league)
        import drop_desk_history as history
        self.assertIn(history.competition("ATP US Open"), history.tournament_labels("U.S. Open - New York"))
        self.assertIn(history.competition("WTA Roland Garros"), history.tournament_labels("French Open - Paris"))
        # Grand Slam qualifying is the week before the tournament's own date, its final two weeks after.
        self.assertEqual(grade("ATP Australian Open - Qualifiers", "Australian Open - Melbourne", 1, day="2027-01-11", began="2027-01-17"), "Won")
        self.assertEqual(grade("ATP Australian Open - Final", "Australian Open - Melbourne", 12, day="2027-01-19", began="2027-01-05"), "Won")
        # Same players elsewhere, another round, another day, or a Challenger in that city is not the match.
        self.assertIsNone(grade("ATP Brisbane - R1", "Hong Kong Tennis Open - Hong Kong", 4))
        self.assertIsNone(grade("ATP Brisbane - R1", "Brisbane International - Brisbane", 9))
        self.assertIsNone(grade("ATP Brisbane - R1", "Brisbane International - Brisbane", 4, played="2027-01-09"))
        self.assertIsNone(grade("ATP Brisbane - R1", "Brisbane Challenger - Brisbane", 4))
        self.assertIsNone(grade("ATP Challenger Brisbane - R1", "Brisbane International - Brisbane", 4, tour="Challenger"))

    def test_womens_results_come_from_our_own_archive_first(self):
        import drop_desk_history as history
        now = pilot.utc("2027-01-07T12:00:00Z")
        packet = {"schema": 1, "completed_at": "2027-01-07T10:05:00+00:00",
                  "tours": [{"id": 5, "name": "Brisbane International - Brisbane", "date": "2027-01-04"}, {"id": 6, "name": "LP Open by IND - Colina", "date": "2027-01-04"},
                            {"id": 7, "name": "United Cup - Australia", "date": "2027-01-01"}],
                  "players": {"1": "Donna Vekic", "2": "Yulia Putintseva"},
                  "games": [{"tour_id": 5, "round_id": 4, "winner_id": 1, "loser_id": 2, "result": "6-4 7-5", "date": "2027-01-05"},
                            {"tour_id": 6, "round_id": 9, "winner_id": 2, "loser_id": 1, "result": "6-4 2-0 ret.", "date": "2027-01-06"},
                            {"tour_id": 7, "round_id": 8, "winner_id": 1, "loser_id": 2, "result": "6-0 6-0", "date": "2027-01-01"}],
                  "voids": [{"tour_id": 5, "round_id": 5, "player1_id": 1, "player2_id": 2, "result": "w/o", "date": "2027-01-06"}]}
        t = dict(tour="WTA", league="WTA Brisbane - R1", player="Donna Vekic", opponent="Yulia Putintseva", start="2027-01-05T03:00:00Z")
        with patch.object(history, "womens_archive", return_value=packet), patch.object(history, "wta_scoreboard") as web, patch.object(history, "wta_125_result") as official:
            binding, grade = history.womens_result(dict(t), now)
            self.assertEqual((binding, grade["result"], grade["score"]), (["oncourt-women", 5, 4, 1, 2], "Won", "6-4 7-5"))
            self.assertEqual(history.womens_result(dict(t, player=t["opponent"], opponent=t["player"]), now)[1]["result"], "Lost")
            self.assertEqual(history.womens_result(dict(t, tour="WTA 125", league="WTA 125k Colina - QF", start="2027-01-06T03:00:00Z"), now)[1]["result"], "Lost")
            self.assertEqual(history.womens_result(dict(t, league="United Cup Women Singles - Round Robin", start="2027-01-01T03:30:00Z"), now)[1]["score"], "6-0 6-0")
            self.assertEqual(history.womens_result(dict(t, league="WTA Brisbane - R2", start="2027-01-06T03:00:00Z"), now)[1]["result"], "Void")
            # A Grand Slam women's match is best of three.
            packet["tours"].append({"id": 8, "name": "Australian Open - Melbourne", "date": "2027-01-04"})
            packet["games"].append({"tour_id": 8, "round_id": 6, "winner_id": 1, "loser_id": 2, "result": "6-1 6-2", "date": "2027-01-04"})
            self.assertEqual(history.womens_result(dict(t, league="WTA Australian Open - R3", start="2027-01-04T03:00:00Z"), now)[1]["result"], "Won")
            # Not in our export yet: wait for the next one before asking anyone else.
            self.assertIsNone(history.womens_result(dict(t, league="WTA Auckland - R1", start="2027-01-07T01:00:00Z"), now))
            web.assert_not_called()
            official.assert_not_called()

    def test_womens_backup_only_after_a_day_and_a_half_or_without_our_file(self):
        import drop_desk_history as history
        t = dict(tour="WTA", league="WTA Auckland - R1", player="Donna Vekic", opponent="Yulia Putintseva", start="2027-01-05T01:00:00Z")
        empty = {"schema": 1, "completed_at": "2027-01-06T22:30:00+00:00", "tours": [], "players": {}, "games": [], "voids": []}
        for packet, now, asked in ((empty, "2027-01-05T20:00:00Z", False), (empty, "2027-01-06T14:00:00Z", True), (None, "2027-01-05T20:00:00Z", True)):
            with patch.object(history, "womens_archive", return_value=packet), patch.object(history, "wta_scoreboard", return_value=[]) as web:
                self.assertIsNone(history.womens_result(dict(t), pilot.utc(now)))
                self.assertEqual(web.called, asked, now)

    def test_davis_grades_tie_result_and_rubber_score_independently(self):
        from drop_desk_history import mens_grade
        # A country result is in rubbers, an independent singles result is in sets.
        now = pilot.utc("2025-11-24T00:00:00Z")
        start = "2025-11-23T14:00:00Z"
        tours = {21290:{"name":"Davis Cup, World Group, F, ITA-ESP 2-0","date":"2025-11-17"}}
        games = [{"tour_id":21290,"round_id":13,"winner_id":1,"loser_id":2,"result":"6-3 6-4","date":"2025-11-23"}]
        ticket = {"tour":"ATP","league":"Davis Cup - Tie Winner","player":"Spain","opponent":"Italy","start":start}
        self.assertEqual(mens_grade(ticket,tours,[],games,{},now)["result"],"Lost")
        self.assertEqual(mens_grade(dict(ticket,player="Italy",opponent="Spain"),tours,[],games,{},now)["result"],"Won")
        for title in ("Davis Cup, World Group, F, ITA-ESP 1-0","Davis Cup, World Group, F, ITA-CZE 2-0"):
            self.assertIsNone(mens_grade(ticket,{21290:dict(tours[21290],name=title)},[],games,{},now))
        self.assertIsNone(mens_grade(ticket,tours,[],[],{},now))
        self.assertIsNone(mens_grade(dict(ticket,market="totals"),tours,[],games,{},now))
        single = dict(tour="ATP",league="Davis Cup - Final",player="Player One",opponent="Player Two",start=start)
        grade = mens_grade(single,tours,[],games,{1:"player one",2:"player two"},now)
        self.assertEqual((grade["result"],grade["score"]),("Won","6-3 6-4"))
        self.assertFalse(mens_grade(dict(single,binding=None,league="Davis Cup - QF"),tours,[],games,{1:"player one",2:"player two"},now))

    def test_only_complete_singles(self):
        e=event()
        wrong=[event(101,home="Test Home (Games)"),event(102,league_name="ATP Finals Doubles"),
               event(103,home="Another Home",event_type="live"),event(104,home="Qualifier"),event(105,league_name="ITF X"),
               event(106,periods={"num_0":{"status":"suspended","money_line":{"home":2,"away":2}}}),
               event(107,home="L. One / T. Two"),event(108,is_have_odds=False),event(109,home="B",away="B"),
               event(110,home="C",periods={"num_0":{"status":"open","money_line":{"home":2,"away":None}}})]
        self.assertEqual(set(snap([e,*wrong],30)["events"]),{"100"})
        self.assertEqual(snap([e],-1)["events"],{})

    def test_ambiguous_duplicates_held_out(self):
        self.assertFalse(snap([event(),event(124)],30)["events"])

    def test_price_orientation_and_first_detection(self):
        e=event()
        state,_=pilot.advance({},snap([e],50))
        reversed_quote=event(home=e["away"],away=e["home"],periods={"num_0":{"status":"open","money_line":{"home":2,"away":1.85}}})
        state,moves=pilot.advance(state,snap([reversed_quote],35))
        self.assertEqual(len(moves),1)
        m=moves[0][1]
        self.assertEqual((m["player"],m["old"],m["new"]),("Test Home",2.3,1.85))
        self.assertTrue(m["move_pp"]>3)
        state,again=pilot.advance(state,snap([e],20))
        self.assertEqual(again,[])

    def test_stale_gap_disappearance_and_start_change(self):
        e=event()
        changed=event(periods={"num_0":{"status":"open","money_line":{"home":1.8,"away":2.1}}})
        state,_=pilot.advance({},snap([e],70))
        self.assertEqual(pilot.advance(state,snap([changed],15))[1],[])
        blank,_=pilot.advance(state,snap([],55))
        self.assertEqual(pilot.advance(blank,snap([changed],40))[1],[])
        revised={**changed,"starts":(START+timedelta(minutes=10)).isoformat()}
        self.assertEqual(pilot.advance(state,snap([revised],50))[1],[])
        late,_=pilot.advance(state,snap([revised],-1))
        self.assertTrue(next(iter(late["guards"].values()))["blocked"])

    def test_future_stamps_and_nonfinite_prices(self):
        e=event(periods={"num_0":{"status":"open","money_line":{"home":"nan","away":2.1}}})
        self.assertFalse(snap([e],60)["events"])
        state,_=pilot.advance({},snap([event()],40))
        self.assertIs(pilot.advance(state,snap([event()],60))[0],state)


class StoreStub:
    def __init__(self): self.data={}
    def get(self,key): return self.data.get(key)
    def put(self,key,value,replace=False):
        if not replace and key in self.data: return False
        self.data[key]=value
        return True


class EveryDropTest(unittest.TestCase):
    def setUp(self):
        self.t=watch.START+timedelta(hours=1)
        self.game=event(starts=(self.t+timedelta(hours=10)).isoformat())

    def capture(self,home,away,offset=0,swap=False,**kw):
        m=dict(self.game)
        m.update(kw)
        if swap: m["home"],m["away"]=m["away"],m["home"]
        m["periods"]={"num_0":{"status":"open","money_line":{"home":home,"away":away}}}
        return pilot.board_rows({"sport_id":2,"events":[m]}, self.t+timedelta(minutes=offset))

    def test_both_sides_shortened_early_and_no_magnitude_filter(self):
        prior=self.capture(2.13,1.88)
        now=self.capture(1.87,2.12,15,swap=True)
        sample=watch.observe(prior,now)
        self.assertEqual(sample["compared_pairs"],1)
        self.assertEqual({(m["player"],m["old"],m["new"]) for m in sample["moves"]},
                         {("Test Home",2.13,2.12),("Test Away",1.88,1.87)})
        self.assertTrue(all(m["both_shortened"] for m in sample["moves"]))
        self.assertEqual(sample,watch.observe(prior,now))
        self.assertTrue(min(m["move_pp"] for m in sample["moves"])<0)

    def test_baseline_gap_cutoff_and_new_start(self):
        now=self.capture(2.0,1.9,15)
        self.assertFalse(watch.observe(None,now)["moves"])
        self.assertFalse(watch.observe(self.capture(2.2,1.8,-65),now)["moves"])
        self.assertTrue(watch.observe(self.capture(2.2,1.8,-30),now)["too_far_apart"])
        self.assertFalse(watch.observe(self.capture(2.2,1.8),self.capture(2,1.9,15,starts=(self.t+timedelta(hours=11)).isoformat()))["moves"])
        self.assertFalse(watch.observe(self.capture(2.2,1.8),now,blocked={next(iter(now["events"].values()))["fixture"]})["moves"])

    def test_grouped_delivery_no_duplicates(self):
        batch=watch.observe(self.capture(2.13,1.88),self.capture(2.10,1.80,15))
        receipt, calls=StoreStub(),[]
        now=self.t+timedelta(minutes=15)
        def send(method,args):
            calls.append((method,args))
            return {"message_id":19,"date":int(now.timestamp()),"chat":{"id":123}}
        for expected in ("delivered","already delivered"):
            self.assertEqual(watch.deliver(batch,receipt,now=now,get_chat=lambda:"123",send=send),expected)
        self.assertEqual(len(calls),1)
        self.assertIn("2 observed price drops",calls[0][1]["text"])
        self.assertNotRegex(calls[0][1]["text"].lower(),r"pinnacle|pinn[r]adar|oncourt|supabase|https?://")
        self.assertEqual(watch.deliver(batch,StoreStub(),now=now+timedelta(minutes=3),get_chat=lambda:"123",send=send),"quiet")
        self.assertEqual(watch.deliver({**batch,"moves":[]},StoreStub(),now=now,get_chat=lambda:"123",send=send),"quiet")

    def test_uncertain_delivery_is_not_repeated(self):
        batch=watch.observe(self.capture(2.13,1.88),self.capture(2.01,1.88,15))
        store=StoreStub()
        def uncertain(method, args): raise RuntimeError("response lost")
        for error in ("response lost","Uncertain Telegram receipt"):
            with self.assertRaisesRegex(RuntimeError,error):
                watch.deliver(batch,store,now=self.t+timedelta(minutes=15),get_chat=lambda:"123",send=uncertain)


class BoardSummaryTests(unittest.TestCase):
    def test_empty_board_says_the_provider_sent_nothing(self):
        line = pilot.board_summary(snap([], 30))
        self.assertEqual(line, "Tennis sharp feed board: 0 events received; 0 priced pre-match; excluded none; period status none.")

    def test_board_without_open_prices_names_the_reason(self):
        closed = event(periods={"num_0": {"number": 0, "status": "closed", "money_line": {"home": 2.3, "away": 1.65}}})
        line = pilot.board_summary(snap([closed, event(101, league_name="Exhibition X")], 30))
        self.assertIn("2 events received; 0 priced pre-match", line)
        self.assertIn("other_tour 1", line)
        self.assertIn("unavailable_or_unverified_market 1", line)
        self.assertIn("period status closed 1", line)

    def test_priced_board_counts_its_rows(self):
        line = pilot.board_summary(snap([event(), event(101, home="Other Home", away="Other Away")], 30))
        self.assertIn("2 events received; 2 priced pre-match", line)


if __name__ == "__main__":
    unittest.main()
