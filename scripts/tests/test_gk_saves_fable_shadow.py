import gzip
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("gk_saves_fable_shadow", SCRIPTS / "gk-saves-fable-shadow.py")
T = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = T
spec.loader.exec_module(T)
import gk_saves_fable as K

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
KICK = NOW + timedelta(hours=5)
BETA = [-0.0774, 0.2326, 0.1946, 0.3193, -0.1077, 0.1804, 0.0885]
CONFIG = {"model": "gk_saves_fable_5_2", "display_name": "GK Saves Fable 5.2", "status": "ACTIVE_SHADOW", "activated_at": "2026-12-08T09:00:00+00:00",
          "model_version": "t", "parameters": {"k": 3, "half_life_days": 240, "beta": BETA, "alpha": 0.04},
          "allowed_leagues": ["epl"], "minimum_edge": 0.05, "max_price_age_hours": 3, "max_kickoff_hours": 24, "stake_units": 1, "real_stake_units": 0,
          "other_lines": {"min_price": 1.5, "max_price": 3.0}}


def raw_match(i, home_saved=3, away_saved=2, date=None, home_keeper="Hal Home", away_keeper="Abe Away"):
    shot = lambda team, ev, xgot: {"ev": ev, "team": team, "xgot": xgot, "own": False}
    shots = ([shot("H", "AttemptSaved", 0.3)] * home_saved + [shot("H", "AttemptSaved", 0)] * 2 + [shot("H", "Goal", 0.8), shot("H", "Miss", 0)]
             + [shot("A", "AttemptSaved", 0.2)] * away_saved + [shot("A", "Post", 0)])
    side = lambda tid, name: {"id": tid, "name": name, "score": 1}
    line_up = lambda keeper, name: {"starters": [{"id": keeper, "name": name, "pos": 11}, {"id": keeper + "2", "name": "Outfield", "pos": 32}]}
    return {"id": f"m{i:03d}", "date": date or f"2026-{8 + i // 28:02d}-{i % 28 + 1:02d}", "status": "finished", "home": side("H", "Harbour Town"),
            "away": side("A", "Avon Rovers"), "shots": shots, "lineups": {"home": line_up("home", home_keeper), "away": line_up("away", away_keeper)},
            "players": [{"id": "home", "name": home_keeper, "s": {"saves": away_saved}}, {"id": "away", "name": away_keeper, "s": {"saves": home_saved}}]}


def league(extra=()):
    path = Path(tempfile.mkdtemp())
    with gzip.open(path / "epl.json.gz", "wt") as handle:
        json.dump({"matches": {m["id"]: m for m in [*(raw_match(i) for i in range(60)), *extra]}}, handle)
    return K.load_league(path, "epl")


def forms(matches=None):
    return {"epl": K.Form(matches or league(), 3, 240)}


def board(keeper, venue, line, odds, book="Grosvenor", minutes_ago=20, kick=KICK, status="predicted_starter", home="Harbour Town FC", side="over", blockers=""):
    team, opponent = (home, "Avon Rovers") if venue == "home" else ("Avon Rovers", home)
    return {"generated_at": NOW.isoformat(), "event_id": "777", "match_date": kick.date().isoformat(), "kickoff_at": kick.isoformat(), "league": "epl",
            "home_team": home, "away_team": "Avon Rovers", "team": team, "opponent": opponent, "venue": venue, "goalkeeper": keeper, "bookmaker": book,
            "line": str(line), "side": side, "odds_decimal": f"{odds:.4f}", "lineup_status": status, "blockers": blockers,
            "captured_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "contract_scope": f"team_goalkeeper_{venue}"}


GOALS = {("epl", "H", "A"): (1.6, 1.1, "2026-12-12T09:00")}


def scored(rows, config=CONFIG, goals=GOALS):
    quotes, _ = T.fresh_board(rows, config, NOW)
    return T.score(quotes, forms(), goals, config)


class Board(unittest.TestCase):
    def test_only_fresh_over_prices_for_a_named_starter_before_kick_off_are_read(self):
        rows = [board("Abe Away", "away", 3.5, 1.9), board("Abe Away", "away", 2.5, 1.5, minutes_ago=60 * 5),
                board("Abe Away", "away", 4.5, 2.6, kick=NOW - timedelta(minutes=5)), board("Away goalkeeper", "away", 3.5, 1.9, status="team_contract_name_unconfirmed"),
                board("Abe Away", "away", 3.5, 1.9, side="under"), board("Abe Away", "away", 3.5, 1.9, kick=NOW + timedelta(hours=30)),
                board("Abe Away", "away", 5.5, 2.9, blockers="goalkeeper_team_unresolved")]
        quotes, left_out = T.fresh_board(rows, CONFIG, NOW)
        self.assertEqual([(q["goalkeeper"], q["line"], q["odds"]) for q in quotes], [("Abe Away", 3.5, 1.9)])
        self.assertEqual((left_out["stale_price"], left_out["starter_not_identified"], left_out["outside_capture_window"], left_out["held_on_price_board"]), (1, 1, 1, 1))

    def test_a_bet365_price_the_first_model_holds_as_unverified_is_not_read(self):
        # v1 keeps such rows on its board but will not bet them (6 Nov 2026 line labels); neither does this tracker.
        quotes, left_out = T.fresh_board([board("Abe Away", "away", 3.5, 2.8, book="Bet365"), board("Abe Away", "away", 3.5, 2.6)], CONFIG, NOW)
        self.assertEqual(([q["bookmaker"] for q in quotes], left_out["held_on_price_board"]), (["Grosvenor"], 1))

    def test_a_line_the_bookmaker_no_longer_lists_is_not_read(self):
        # The board keeps a line's last row after the bookmaker drops it; only that bookmaker's latest read of the match counts.
        rows = [board("Abe Away", "away", 3.5, 2.8, minutes_ago=20), board("Abe Away", "away", 4.5, 2.9, minutes_ago=140),
                board("Hal Home", "home", 1.5, 2.1, minutes_ago=21), board("Abe Away", "away", 4.5, 2.7, minutes_ago=140, book="Sisal IT")]
        quotes, left_out = T.fresh_board(rows, CONFIG, NOW)
        self.assertEqual(sorted((q["bookmaker"], q["goalkeeper"], q["line"]) for q in quotes),
                         [("Grosvenor", "Abe Away", 3.5), ("Grosvenor", "Hal Home", 1.5), ("Sisal IT", "Abe Away", 4.5)])
        self.assertEqual(left_out["line_no_longer_offered"], 1)

    def test_a_league_outside_the_registered_five_is_left_out(self):
        quotes, left_out = T.fresh_board([dict(board("Abe Away", "away", 3.5, 1.9), league="eredivisie")], CONFIG, NOW)
        self.assertEqual((quotes, left_out["league_not_registered"]), ([], 1))


class Scoring(unittest.TestCase):
    def test_confirmed_map_and_per_name_fallback_price_the_existing_goalkeeper(self):
        from unittest.mock import patch

        roster = forms()
        pack = {"version": 1, "as_of": "2026-12-11", "players": {},
                "leagues": {"L": {"name": "Premier League", "country": "England", "status": "confirmed"}},
                "clubs": {
                    "C1": {"name": "New Harbour", "current_league": "L", "status": "confirmed",
                           "ids": {"pitchapi": {"value": "H", "status": "confirmed"}}},
                    "C2": {"name": "Avon Rovers", "current_league": "L", "status": "confirmed",
                           "ids": {"pitchapi": {"value": "A", "status": "confirmed"}}}}}
        with tempfile.TemporaryDirectory() as temp:
            snapshot = Path(temp)/"map.json.gz"
            snapshot.write_bytes(gzip.compress(json.dumps(pack).encode()))
            matcher = T.RunMatcher({"epl": roster["epl"].names}, NOW, snapshot, label="GK Saves Fable")
            quotes, _ = T.fresh_board([board("Abe Away", "away", 3.5, 2.1, home="New Harbour")], CONFIG, NOW)
            def price(market, side, odds, line=""):
                return {"competition": "Premier League", "market": market, "side": side, "line": line,
                        "bookmaker": "Grosvenor", "odds_decimal": odds, "home_team": "New Harbour",
                        "away_team": "Avon Rovers", "captured_at": NOW.isoformat(), "kickoff_at": KICK.isoformat()}
            saved = [price("MATCH_ODDS", "home", "1.8"), price("MATCH_ODDS", "draw", "4.2"),
                     price("MATCH_ODDS", "away", "5.5"), price("MATCH_GOALS", "over", "1.8", "2.5"),
                     price("MATCH_GOALS", "under", "2.1", "2.5")]
            with patch.object(T.SHOTS_TRACKER, "expected_goals_for_fixtures", return_value=({}, {})):
                goals, _ = T.expected_goals(roster, {}, saved, NOW, team_matcher=matcher)
            self.assertEqual(set(goals), set(GOALS))
            rows, _ = T.score(quotes, roster, goals, CONFIG, team_matcher=matcher)
            self.assertEqual([r["goalkeeper"] for r in rows], ["Abe Away"])
            legacy_quotes, _ = T.fresh_board([board("Abe Away", "away", 3.5, 2.1)], CONFIG, NOW)
            with patch("builtins.print") as log:
                rows, _ = T.score(legacy_quotes, roster, goals, CONFIG, team_matcher=matcher)
                self.assertEqual([r["goalkeeper"] for r in rows], ["Abe Away"])
                log.assert_called_once_with("legacy-fallback: Harbour Town FC")
            self.assertEqual(matcher.counts(), {"source": "confirmed-only", "matched": 3, "lookups": 3,
                                                "legacy_fallbacks": 1})
            with patch("builtins.print") as log:
                missing = T.RunMatcher({"epl": roster["epl"].names}, NOW, snapshot.parent/"missing",
                                       label="GK Saves Fable")
                rows, _ = T.score(legacy_quotes, roster, goals, CONFIG, team_matcher=missing)
                self.assertEqual([r["goalkeeper"] for r in rows], ["Abe Away"])
                log.assert_called_once()
                self.assertIn("GK Saves Fable club snapshot missing", log.call_args.args[0])

    def test_the_away_keeper_is_priced_on_the_home_side_shots_by_the_frozen_model(self):
        candidates, _ = scored([board("Abe Away", "away", 3.5, 2.10)])
        self.assertEqual(len(candidates), 1)
        row = candidates[0]
        mean = forms()["epl"].saves_mean("A", "H", "away", KICK.date().toordinal(), 1.1, 1.6, BETA)
        self.assertAlmostEqual(float(row["model_mean"]), mean, places=5)
        self.assertAlmostEqual(float(row["edge"]), K.prob_over(3.5, mean, 0.04) * 2.10 - 1, places=5)
        self.assertEqual((row["selection"], row["goalkeeper"], row["team"], row["opponent"], row["venue"], row["side"]),
                         ("Abe Away over 3.5", "Abe Away", "Avon Rovers", "Harbour Town FC", "away", "over"))
        self.assertEqual((row["match"], row["event_id"], row["stake_units"], row["real_stake_units"]), ("Harbour Town FC vs Avon Rovers", "777", 1, 0))
        self.assertEqual((row["market_fair_probability"], row["probability_reference_bookmaker"]), ("", ""))

    def test_the_home_keeper_gets_the_away_side_shots(self):
        row = scored([board("Hal Home", "home", 2.5, 2.10)])[0][0]
        mean = forms()["epl"].saves_mean("H", "A", "home", KICK.date().toordinal(), 1.6, 1.1, BETA)
        self.assertAlmostEqual(float(row["model_mean"]), mean, places=5)

    def test_each_line_is_priced_at_the_highest_price_among_the_bookmakers(self):
        rows = [board("Abe Away", "away", 3.5, 1.90), board("Abe Away", "away", 3.5, 2.05, book="Sisal IT"), board("Abe Away", "away", 4.5, 2.80)]
        by_line = {c["line"]: c for c in scored(rows)[0]}
        self.assertEqual(sorted(by_line), ["3.5", "4.5"])
        self.assertEqual((by_line["3.5"]["bookmaker"], float(by_line["3.5"]["book_odds"])), ("Sisal IT", 2.05))

    def test_prices_outside_the_range_and_whole_number_lines_are_not_priced(self):
        rows = [board("Abe Away", "away", 1.5, 1.20), board("Abe Away", "away", 6.5, 7.00), board("Abe Away", "away", 3, 1.90), board("Abe Away", "away", 3.5, 1.50),
                board("Abe Away", "away", 4.5, 3.00)]
        candidates, left_out = scored(rows)
        self.assertEqual(sorted(c["line"] for c in candidates), ["3.5", "4.5"])
        self.assertEqual((left_out["price_outside_range"], left_out["unsupported_line"]), (2, 1))

    def test_an_unknown_club_or_missing_match_odds_is_reported_not_priced(self):
        candidates, left_out = scored([board("Abe Away", "away", 3.5, 1.9, home="Somewhere Else")])
        self.assertEqual((candidates, left_out["club_not_recognised"]), ([], 1))
        self.assertEqual(scored([board("Abe Away", "away", 3.5, 1.9)], goals={})[1]["no_match_odds_yet"], 1)

    def test_a_club_with_fewer_than_six_earlier_matches_is_not_priced(self):
        quotes, _ = T.fresh_board([board("Abe Away", "away", 3.5, 1.9)], CONFIG, NOW)
        thin = {"epl": K.Form(league()[:24], 3, 240)}   # the league gets a level after 20 matches; each club has four counted after that
        self.assertEqual(T.score(quotes, thin, GOALS, CONFIG)[1]["fewer_than_six_prior_matches"], 1)


class Registering(unittest.TestCase):
    def rows(self):
        return [board("Abe Away", "away", 2.5, 1.55), board("Abe Away", "away", 3.5, 2.80), board("Abe Away", "away", 4.5, 3.00), board("Hal Home", "home", 1.5, 2.10)]

    def test_one_selection_per_keeper_at_the_best_edge_and_both_keepers_of_a_match_can_register(self):
        candidates, _ = scored(self.rows())
        ledger, new = T.register([], candidates, CONFIG, NOW)
        self.assertEqual(sorted(row["goalkeeper"] for row in new), ["Abe Away", "Hal Home"])
        away = next(row for row in new if row["goalkeeper"] == "Abe Away")
        best = max((c for c in candidates if c["goalkeeper"] == "Abe Away"), key=lambda c: float(c["edge"]))
        self.assertEqual(away["pick_id"], best["pick_id"])
        self.assertGreaterEqual(float(away["edge"]), 0.05)
        self.assertEqual((away["book_price_at_publication"], away["result"]), (away["book_odds"], "pending"))
        self.assertEqual(len(ledger), 2)
        again, newer = T.register(ledger, candidates, CONFIG, NOW + timedelta(minutes=30))
        self.assertEqual((len(again), newer), (2, []))

    def test_a_keeper_already_registered_under_another_spelling_is_not_registered_twice(self):
        ledger, _ = T.register([], scored([board("Abe Away", "away", 3.5, 2.80)])[0], CONFIG, NOW)
        again, newer = T.register(ledger, scored([board("A. Away", "away", 3.5, 2.90, book="Sisal IT")])[0], CONFIG, NOW + timedelta(minutes=30))
        self.assertEqual((len(again), newer), (1, []))

    def test_a_different_keeper_named_later_for_the_same_club_is_a_new_selection(self):
        ledger, _ = T.register([], scored([board("Abe Away", "away", 3.5, 2.80)])[0], CONFIG, NOW)
        again, newer = T.register(ledger, scored([board("Rex Reserve", "away", 3.5, 2.80, status="confirmed_starter")])[0], CONFIG, NOW + timedelta(minutes=30))
        self.assertEqual((len(again), [row["goalkeeper"] for row in newer]), (2, ["Rex Reserve"]))

    def test_nothing_below_five_percent_nothing_after_kick_off_and_nothing_when_switched_off(self):
        self.assertEqual(T.register([], scored([board("Abe Away", "away", 3.5, 1.50)])[0], CONFIG, NOW)[1], [])
        candidates, _ = scored(self.rows())
        self.assertEqual(T.register([], candidates, CONFIG, KICK + timedelta(minutes=1))[1], [])
        self.assertEqual(T.register([], candidates, dict(CONFIG, status="NOT_STARTED", activated_at=None), NOW)[1], [])
        self.assertEqual(T.register([], candidates, dict(CONFIG, activated_at="2026-12-13T00:00:00+00:00"), NOW)[1], [])


def history_price(player, line, odds, minutes_before, book="Grosvenor", source="grosvenor_direct:team_goalkeeper_away:odds_payload:offer=1", event="777"):
    return {"captured_at": (KICK - timedelta(minutes=minutes_before)).isoformat(), "event_id": event, "kickoff_at": KICK.isoformat(), "bookmaker": book,
            "player": player, "line": str(line), "side": "over", "odds_decimal": str(odds), "source": source}


class Following(unittest.TestCase):
    def bet(self, keeper="Abe Away", book="Grosvenor"):
        return T.register([], scored([board(keeper, "away", 3.5, 2.80, book=book)])[0], CONFIG, NOW)[0]

    def test_the_closing_price_is_the_last_one_before_kick_off_for_that_keeper_line_and_bookmaker(self):
        ledger = self.bet()
        prices = [history_price("Away goalkeeper", 3.5, 2.20, 30), history_price("Away goalkeeper", 3.5, 2.00, -5), history_price("Away goalkeeper", 4.5, 3.10, 10),
                  history_price("Home goalkeeper", 3.5, 1.70, 10, source="grosvenor_direct:team_goalkeeper_home:odds_payload:offer=2"),
                  history_price("Away goalkeeper", 3.5, 2.10, 10, book="Sisal IT"), history_price("Away goalkeeper", 3.5, 2.30, 10, event="778")]
        T.follow_closing(ledger, prices, KICK + timedelta(hours=1))
        self.assertEqual((float(ledger[0]["closing_odds"]), ledger[0]["true_close"], float(ledger[0]["close_lag_minutes"])), (2.20, "true", 30.0))
        self.assertAlmostEqual(float(ledger[0]["published_to_close_clv"]), 2.80 / 2.20 - 1, places=5)

    def test_a_bookmaker_naming_the_keeper_is_followed_by_name(self):
        ledger = self.bet(book="Bet365Test")
        T.follow_closing(ledger, [history_price("Abe Away", 3.5, 2.50, 200, book="Bet365Test", source="display:reference"),
                                  history_price("Hal Home", 3.5, 1.60, 20, book="Bet365Test", source="display:reference")], KICK + timedelta(hours=1))
        self.assertEqual((float(ledger[0]["closing_odds"]), ledger[0]["true_close"]), (2.50, "false"))

    def test_the_other_keeper_is_not_followed_when_his_first_name_is_this_keeper_surname(self):
        # Moritz Nicolas and Nicolas Kristof kept goal against each other on 5 Sep 2026.
        ledger = T.register([], scored([board("Moritz Nicolas", "away", 3.5, 2.80, book="Bet365Test")])[0], CONFIG, NOW)[0]
        named = lambda player, odds, minutes: history_price(player, 3.5, odds, minutes, book="Bet365Test", source="display:reference")
        T.follow_closing(ledger, [named("Moritz Nicolas", 2.60, 40), named("Nicolas Kristof", 1.40, 10)], KICK + timedelta(hours=1))
        self.assertEqual(float(ledger[0]["closing_odds"]), 2.60)
        # a longer spelling is still followed when it is the only name in that match it can mean
        ledger = T.register([], scored([board("Abe Away", "away", 3.5, 2.80, book="Bet365Test")])[0], CONFIG, NOW)[0]
        T.follow_closing(ledger, [named("Abe Away Junior", 2.50, 30), named("Hal Home", 1.50, 10)], KICK + timedelta(hours=1))
        self.assertEqual(float(ledger[0]["closing_odds"]), 2.50)
        # two names in the match that it could mean: no closing price rather than a guess
        ledger = T.register([], scored([board("Abe Away", "away", 3.5, 2.80, book="Bet365Test")])[0], CONFIG, NOW)[0]
        T.follow_closing(ledger, [named("Abe Away Junior", 2.50, 30), named("Away Zed", 1.50, 10)], KICK + timedelta(hours=1))
        self.assertFalse(ledger[0].get("closing_odds"))

    def test_nothing_is_followed_before_kick_off(self):
        ledger = self.bet()
        T.follow_closing(ledger, [history_price("Away goalkeeper", 3.5, 2.20, 30)], KICK - timedelta(minutes=1))
        self.assertFalse(ledger[0].get("closing_odds"))


class Settling(unittest.TestCase):
    def bet(self, line=3.5):
        return T.register([], scored([board("Abe Away", "away", line, 2.80)])[0], CONFIG, NOW)[0]

    def settle(self, ledger, match):
        from football_count_results import identity
        now = KICK + timedelta(hours=4)
        keeper = match["lineups"]["away"]["starters"][0]
        saves = next(p["s"]["saves"] for p in match["players"] if p["id"] == keeper["id"])
        result = {} if match["date"] != KICK.date().isoformat() else {
            identity(ledger[0]): {"fixture_kickoff": KICK.isoformat(), "observed_at":now.isoformat(),
                "keepers":{"away":{"name":keeper["name"], "saves":saves, "source":"private-feed"}}}}
        return T.settle(ledger, result, now)

    def test_the_bet_is_settled_on_the_starting_keeper_own_saves(self):
        ledger = self.bet()
        # the away keeper made four saves (the home side's saved shots)
        self.assertEqual(self.settle(ledger, raw_match(900, home_saved=4, date=KICK.date().isoformat())), 1)
        self.assertEqual((ledger[0]["result"], float(ledger[0]["pnl_units"]), int(ledger[0]["actual_saves"]), ledger[0]["started_goalkeeper"]), ("won", 1.8, 4, "Abe Away"))
        lost = self.bet()
        self.settle(lost, raw_match(900, home_saved=3, date=KICK.date().isoformat()))
        self.assertEqual((lost[0]["result"], float(lost[0]["pnl_units"])), ("lost", -1.0))

    def test_void_when_the_named_keeper_did_not_start(self):
        ledger = self.bet()
        self.settle(ledger, raw_match(900, home_saved=6, date=KICK.date().isoformat(), away_keeper="Rex Reserve"))
        self.assertEqual((ledger[0]["result"], float(ledger[0]["pnl_units"]), ledger[0]["started_goalkeeper"]), ("void", 0.0, "Rex Reserve"))
        self.assertEqual(self.settle(ledger, raw_match(900, home_saved=6, date=KICK.date().isoformat())), 0)   # a void stays a void

    def test_a_longer_or_accented_spelling_of_the_same_keeper_still_settles(self):
        ledger = T.register([], scored([board("Abe Away", "away", 3.5, 2.80)])[0], CONFIG, NOW)[0]
        self.settle(ledger, raw_match(900, home_saved=5, date=KICK.date().isoformat(), away_keeper="Abé Away Junior"))
        self.assertEqual(ledger[0]["result"], "won")

    def test_pending_until_that_match_is_in_the_saved_event_data(self):
        ledger = self.bet()
        self.assertEqual(self.settle(ledger, raw_match(900, home_saved=9, date=(KICK - timedelta(days=9)).date().isoformat())), 0)
        self.assertEqual(ledger[0]["result"], "pending")


class Record(unittest.TestCase):
    def test_a_void_is_counted_apart_and_never_as_a_settled_bet(self):
        rows = [{"result": "won", "pnl_units": "1.4", "true_close": "true", "published_to_close_clv": "0.05"}, {"result": "lost", "pnl_units": "-1"},
                {"result": "void", "pnl_units": "0"}, {"result": "pending"}]
        record = T.summary(rows)
        self.assertEqual((record["signals"], record["settled"], record["void"], record["pending"], record["wins"], record["losses"]), (4, 2, 1, 1, 1, 1))
        self.assertAlmostEqual(record["pnl_units"], 0.4)
        self.assertAlmostEqual(record["roi"], 0.2)
        self.assertEqual((record["true_close_count"], record["mean_clv"]), (1, 0.05))


class Overdue(unittest.TestCase):
    def test_a_bet_still_open_three_days_after_kick_off_is_counted_as_overdue(self):
        rows = [{"result": "pending", "kickoff_utc": "2026-12-08T15:00:00Z"}, {"result": "pending", "kickoff_utc": "2026-12-11T15:00:00Z"},
                {"result": "won", "kickoff_utc": "2026-12-01T15:00:00Z"}, {"result": "void", "kickoff_utc": "2026-12-01T15:00:00Z"}]
        self.assertEqual(T.overdue(rows, NOW), 1)


class Alerts(unittest.TestCase):
    def test_the_message_reads_as_a_bet_in_uk_time(self):
        row = T.register([], scored([board("Abe Away", "away", 3.5, 2.80)])[0], CONFIG, NOW)[1][0]
        text = T.signal_text(row, "GK Saves Fable 5.2")
        self.assertIn("GK Saves Fable 5.2 | Harbour Town FC vs Avon Rovers", text)
        self.assertIn("Abe Away over 3.5 saves @ 2.80 (Grosvenor)", text)
        self.assertIn(f"Model {float(row['model_mean']):.1f} saves, fair {float(row['model_fair_odds']):.2f}, edge {float(row['edge']) * 100:+.1f}%", text)
        self.assertIn("1u paper, kick-off 12 Dec 15:00 UK time", text)
        self.assertNotIn("—", text)


class Wiring(unittest.TestCase):
    def test_the_admin_snapshot_carries_the_record(self):
        spec = importlib.util.spec_from_file_location("team_shots_live_snapshot_for_gk_fable", SCRIPTS / "team-shots-live-snapshot.py")
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = loaded
        spec.loader.exec_module(loaded)
        for name in ("shadow.csv", "candidates.csv", "status.json"):
            self.assertIn(f"data/goalkeeper-saves/gk-saves-fable-{name}", loaded.SNAPSHOT_FILES)

    def test_the_frozen_config_is_switched_on_for_paper_tracking_only(self):
        config = json.loads(T.CONFIG.read_text("utf-8"))
        self.assertEqual((config["status"], config["real_stake_units"], config["stake_units"], config["minimum_edge"]), ("ACTIVE_SHADOW", 0, 1, 0.05))
        self.assertTrue(config["activated_at"].startswith("2026-12-08T"))
        self.assertEqual(config["other_lines"], {"min_price": 1.5, "max_price": 3.0})

    def test_the_files_sit_beside_the_first_goalkeeper_model(self):
        self.assertEqual([path.relative_to(T.ROOT).as_posix() for path in (T.BOARD, T.LEDGER, T.CANDIDATES, T.STATUS, T.PRICE_HISTORY)],
                         ["data/goalkeeper-saves/gk-saves-v1-candidates.csv", "data/goalkeeper-saves/gk-saves-fable-shadow.csv",
                          "data/goalkeeper-saves/gk-saves-fable-candidates.csv", "data/goalkeeper-saves/gk-saves-fable-status.json",
                          "data/goalkeeper-saves/gk-saves-odds-history.csv"])


if __name__ == "__main__":
    unittest.main()
