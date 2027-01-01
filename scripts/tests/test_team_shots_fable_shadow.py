import importlib.util
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("team_shots_fable_shadow", SCRIPTS / "team-shots-fable-shadow.py")
T = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = T
spec.loader.exec_module(T)
import shots_fable as S

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
KICK = NOW + timedelta(hours=5)
CONFIG = {"model": "shots_fable_5_2", "display_name": "Shots Fable 5.2", "status": "ACTIVE_SHADOW", "activated_at": "2026-12-07T16:30:00+00:00",
          "model_version": "t", "parameters": {"k": 10, "half_life_days": 120, "carry_team_matches": 60, "beta": [-0.0574, 0.6594, 0.6164, 0.2708, -0.1208], "alpha": 0.049},
          "allowed_leagues": ["epl"], "bookmakers": ["Bet365"], "minimum_edge": 0.05, "stake_units": 1, "real_stake_units": 0}


def league():
    matches = []
    for i in range(60):
        date = (datetime(2026, 8, 15) + timedelta(days=3 * i)).date().isoformat()
        matches.append({"id": f"m{i}", "league": "epl", "date": date, "season": "epl.json.gz",
                        "home": {"tid": "H", "name": "Home Town", "score": 1, "shots": 15}, "away": {"tid": "A", "name": "Away United", "score": 0, "shots": 11}})
    return S.League(matches, 10, 120)


def pair(team, line, over, under, book="Bet365"):
    def side(name, odds):
        return {"league_slug": "epl", "home_team": "Home Town FC", "away_team": "Away United", "team": team, "line_label": str(line), "side": name, "odds": odds,
                "kickoff": KICK, "captured_at_dt": NOW - timedelta(minutes=20), "bookmaker": book, "competition": "Premier League",
                "captured_at": "2026-12-12T09:40:00Z", "kickoff_at": "2026-12-12T15:00:00Z", "market": "TEAM_SHOTS", "line": str(line), "odds_decimal": str(odds)}
    return {"over": side("over", over), "under": side("under", under)}


GOALS = {("epl", "H", "A"): (1.9, 0.9, "2026-12-12")}


class Tracker(unittest.TestCase):
    def test_only_the_most_even_line_is_scored_for_each_team(self):
        pairs = [pair("Home Town FC", 12.5, 1.4, 2.8), pair("Home Town FC", 14.5, 1.85, 1.9), pair("Away United", 10.5, 1.9, 1.85)]
        rows, skipped = T.score_pairs(pairs, {"epl": league()}, GOALS, CONFIG)
        self.assertEqual(sorted({(r["team"], r["line"]) for r in rows}), [("Away United", "10.5"), ("Home Town FC", "14.5")])
        self.assertEqual(len(rows), 4)

    def test_a_side_is_eligible_only_from_five_percent_edge(self):
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        over = next(r for r in rows if r["side"] == "over")
        under = next(r for r in rows if r["side"] == "under")
        self.assertGreater(float(over["model_mean"]), 14)
        self.assertEqual(over["blocked_reason"], "")
        self.assertEqual(under["blocked_reason"], "edge_below_5pct")
        self.assertAlmostEqual(float(over["edge"]), float(over["model_implied_prob"]) * 1.9 - 1, places=6)

    def test_fresh_map_drives_scoring_and_falls_back_only_for_unconfirmed_names(self):
        import gzip
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        history = league()
        pack = {"version": 1, "as_of": "2026-12-11", "players": {},
                "leagues": {"L": {"name": "Premier League", "country": "England", "status": "confirmed"}},
                "clubs": {
                    "C1": {"name": "New Source Name", "current_league": "L", "status": "confirmed",
                           "ids": {"pitchapi": {"value": "H", "status": "confirmed"}},
                           "spellings": [{"text": "Home Town FC", "status": "probable"}]},
                    "C2": {"name": "Away United", "current_league": "L", "status": "confirmed",
                           "ids": {"pitchapi": {"value": "A", "status": "confirmed"}}}}}
        with TemporaryDirectory() as root:
            snapshot = Path(root)/"map.json.gz"
            snapshot.write_bytes(gzip.compress(json.dumps(pack).encode()))
            matcher = T.RunMatcher({"epl": history.names}, NOW, snapshot)
            price = pair("New Source Name", 12.5, 1.9, 1.9)
            for side in price.values():
                side["home_team"] = side["team"]
            with patch.object(S, "team_id", side_effect=AssertionError("Unexpected legacy lookup")):
                rows, _ = T.score_pairs([price], {"epl": history}, GOALS, CONFIG, team_matcher=matcher)
                self.assertEqual(len(rows), 2)
            with patch("builtins.print") as warning, patch.object(S, "team_id", wraps=S.team_id) as legacy:
                self.assertEqual(matcher("epl", "Home Town FC"), "H")
                self.assertEqual(matcher("epl", "Home Town FC"), "H")
                self.assertEqual(matcher("epl", "New Source Name"), "H")
                legacy.assert_called_once_with("Home Town FC", history.names)
                warning.assert_called_once_with("legacy-fallback: Home Town FC")
            self.assertEqual(matcher.counts(), {"source": "confirmed-only", "matched": 3, "lookups": 3,
                                                "legacy_fallbacks": 1})
            with patch("builtins.print") as warning:
                self.assertEqual(T.RunMatcher({"epl": history.names}, NOW, snapshot.parent/"missing")
                                 ("epl", "Home Town FC"), "H")
                warning.assert_called_once()
                self.assertIn("missing", warning.call_args.args[0])
            with patch("builtins.print") as warning:
                fallback = T.RunMatcher({"epl": history.names}, NOW + timedelta(days=1), snapshot)
                self.assertEqual(fallback("epl", "Home Town FC"), "H")
                self.assertEqual(fallback.counts(), {"source": "legacy", "matched": 1, "lookups": 1, "legacy_fallbacks": 0})
                warning.assert_called_once()
                self.assertIn("stale", warning.call_args.args[0])

    def test_no_match_odds_means_no_price(self):
        rows, skipped = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, {}, CONFIG)
        self.assertEqual((rows, skipped["no_match_odds_yet"]), ([], 1))

    def test_one_selection_per_team_and_match_and_it_never_changes(self):
        lg = {"epl": league()}
        first, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], lg, GOALS, CONFIG)
        ledger, new = T.register([], first, CONFIG, NOW)
        self.assertEqual([r["selection"] for r in new], ["Home Town FC over 12.5"])
        later, _ = T.score_pairs([pair("Home Town FC", 13.5, 2.3, 1.6)], lg, GOALS, CONFIG)     # line moved, still value
        ledger2, new2 = T.register(ledger, later, CONFIG, NOW + timedelta(hours=1))
        self.assertEqual(new2, [])
        self.assertEqual([(r["selection"], r["book_odds"]) for r in ledger2], [(r["selection"], r["book_odds"]) for r in ledger])

    def test_both_teams_of_a_match_register_and_the_alert_list_is_what_was_saved(self):
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9), pair("Away United", 8.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        ledger, new = T.register([], rows, CONFIG, NOW)
        self.assertEqual(sorted(r["team"] for r in ledger), ["Away United", "Home Town FC"])
        self.assertEqual(sorted(r["pick_id"] for r in new), sorted(r["pick_id"] for r in ledger))
        again, newer = T.register(ledger, rows, CONFIG, NOW + timedelta(hours=1))
        self.assertEqual((len(again), newer), (2, []))

    def test_a_match_moved_to_another_day_is_not_a_second_selection_for_the_same_team(self):
        lg = {"epl": league()}
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], lg, GOALS, CONFIG)
        ledger, _ = T.register([], rows, CONFIG, NOW)
        moved = pair("Home Town FC", 12.5, 1.9, 1.9)
        for side in moved.values():
            side.update(kickoff=KICK + timedelta(days=3), kickoff_at="2026-12-15T15:00:00Z")
        later, _ = T.score_pairs([moved, dict(pair("Away United", 8.5, 1.9, 1.9))], lg, GOALS, CONFIG)
        ledger2, new2 = T.register(ledger, later, CONFIG, NOW + timedelta(hours=1))
        self.assertEqual([r["team"] for r in new2], ["Away United"])
        self.assertEqual(len(ledger2), 2)

    def test_nothing_registers_before_activation_or_after_kick_off(self):
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        self.assertEqual(T.register([], rows, CONFIG, datetime(2026, 12, 1, tzinfo=timezone.utc))[1], [])
        self.assertEqual(T.register([], rows, CONFIG, KICK + timedelta(minutes=1))[1], [])

    def test_the_best_price_across_bookmakers_is_the_one_registered(self):
        pairs = [pair("Home Town FC", 12.5, 1.80, 2.00), pair("Home Town FC", 12.5, 1.95, 1.85, "Kambi"), pair("Home Town FC", 13.5, 1.90, 1.90, "Grosvenor")]
        rows, _ = T.score_pairs(pairs, {"epl": league()}, GOALS, CONFIG)
        self.assertEqual(len(rows), 6)                                   # each bookmaker's own main line, both sides
        _, new = T.register([], rows, CONFIG, NOW)
        self.assertEqual([(r["bookmaker"], r["selection"], r["book_odds"]) for r in new], [("Kambi", "Home Town FC over 12.5", 1.95)])

    def test_a_bookmaker_quoting_only_overs_can_still_be_the_best_price(self):
        config = {**CONFIG, "bookmakers": ["Bet365", "Grosvenor"]}
        two_way = pair("Home Town FC", 12.5, 1.9, 1.9)
        overs_only = pair("Home Town FC", 12.5, 2.0, 9, "Grosvenor")["over"]
        prices = [two_way["over"], two_way["under"], overs_only]
        rows, _ = T.score_pairs([two_way], {"epl": league()}, GOALS, config, prices)
        over = next(r for r in rows if r["side"] == "over")
        under = next(r for r in rows if r["side"] == "under")
        self.assertEqual((over["bookmaker"], float(over["book_odds"])), ("Grosvenor", 2.0))
        self.assertAlmostEqual(float(over["edge"]), float(over["model_implied_prob"]) * 2.0 - 1, places=6)
        self.assertAlmostEqual(float(over["market_fair_probability"]), 0.5, places=6)     # still from the two-way prices
        self.assertEqual(over["probability_reference_bookmaker"], "Bet365")
        self.assertEqual((under["bookmaker"], float(under["book_odds"])), ("Bet365", 1.9))

    def test_a_one_sided_price_is_ignored_when_worse_or_on_another_line_or_bookmaker_not_listed(self):
        config = {**CONFIG, "bookmakers": ["Bet365", "Grosvenor"]}
        two_way = pair("Home Town FC", 12.5, 1.9, 1.9)
        worse = pair("Home Town FC", 12.5, 1.8, 9, "Grosvenor")["over"]
        other_line = pair("Home Town FC", 13.5, 2.4, 9, "Grosvenor")["over"]
        unlisted = pair("Home Town FC", 12.5, 2.2, 9, "Somebook")["over"]
        rows, _ = T.score_pairs([two_way], {"epl": league()}, GOALS, config, [worse, other_line, unlisted])
        over = next(r for r in rows if r["side"] == "over")
        self.assertEqual((over["bookmaker"], float(over["book_odds"]), over["line"]), ("Bet365", 1.9, "12.5"))

    def test_every_line_on_offer_is_priced_and_the_best_edge_is_the_bet(self):
        config = {**CONFIG, "bookmakers": ["Bet365", "Grosvenor"], "other_lines": {"min_price": 1.5, "max_price": 3.0}}
        two_way = pair("Home Town FC", 12.5, 1.80, 2.00)
        ladder = [pair("Home Town FC", line, odds, 9, "Grosvenor")["over"] for line, odds in ((12.5, 1.75), (13.5, 2.60), (16.5, 6.50), (10.5, 1.20))]
        rows, _ = T.score_pairs([two_way], {"epl": league()}, GOALS, config, [two_way["over"], two_way["under"], *ladder])
        by_line = {(r["line"], r["side"]): r for r in rows}
        self.assertEqual(sorted(by_line), [("12.5", "over"), ("12.5", "under"), ("13.5", "over")])      # 16.5 and 10.5 are outside the price range
        other, main = by_line[("13.5", "over")], by_line[("12.5", "over")]
        self.assertEqual((main["line_role"], other["line_role"]), ("main", "other"))
        self.assertEqual((other["bookmaker"], float(other["book_odds"])), ("Grosvenor", 2.60))
        self.assertAlmostEqual(float(other["edge"]), float(other["model_implied_prob"]) * 2.60 - 1, places=5)
        self.assertEqual((other["market_fair_probability"], other["probability_reference_bookmaker"]), ("", ""))
        self.assertGreater(float(other["edge"]), float(main["edge"]))
        _, new = T.register([], rows, config, NOW)
        self.assertEqual([(r["selection"], r["line_role"]) for r in new], [("Home Town FC over 13.5", "other")])

    def test_without_the_setting_only_main_lines_are_priced(self):
        config = {**CONFIG, "bookmakers": ["Bet365", "Grosvenor"]}
        two_way = pair("Home Town FC", 12.5, 1.80, 2.00)
        rows, _ = T.score_pairs([two_way], {"epl": league()}, GOALS, config, [pair("Home Town FC", 13.5, 2.60, 9, "Grosvenor")["over"]])
        self.assertEqual(sorted({r["line"] for r in rows}), ["12.5"])

    def test_the_record_is_split_by_main_and_other_lines(self):
        rows = [{"result": "won", "pnl_units": "0.9", "line_role": "main"}, {"result": "lost", "pnl_units": "-1", "line_role": "other"},
                {"result": "won", "pnl_units": "0.7"}, {"result": "pending", "line_role": "other"}]
        split = T.summary(rows)["line_roles"]
        self.assertEqual((split["main"]["settled"], round(split["main"]["pnl_units"], 2)), (2, 1.6))    # an untagged older bet was a main line
        self.assertEqual((split["other"]["settled"], split["other"]["pending"], split["other"]["pnl_units"]), (1, 1, -1.0))

    def read(self, minutes_ago, line=12.5, over=1.9, under=1.9, team="Home Town FC", book="Bet365", source="feed"):
        when = NOW - timedelta(minutes=minutes_ago)
        both = pair(team, line, over, under, book)
        return [dict(row, captured_at_dt=when, captured_at=when.strftime("%Y-%m-%dT%H:%M:%SZ"), source=source) for row in both.values()]

    def test_odds_count_for_six_hours_and_not_a_minute_more(self):
        real = T.json.loads(T.CONFIG.read_text("utf-8"))
        self.assertEqual(real["max_price_age_hours"], 6)
        fresh, rejected = T.OPP.fresh_prices(self.read(359) + self.read(361, 13.5), real, NOW)
        self.assertEqual({row["line"] for row in fresh}, {"12.5"})
        self.assertEqual(rejected["stale_price"], 2)

    def test_a_line_the_bookmaker_has_since_moved_or_taken_down_is_not_a_bet(self):
        old, new = self.read(300, 12.5), self.read(20, 13.5)
        kept = T.still_offered(old + new + self.read(300, 12.5, team="Away United") + self.read(300, 12.5, book="Kambi") + self.read(300, 11.5, source="second feed"))
        self.assertEqual(sorted((row["bookmaker"], row["team"], row["line"]) for row in kept if row["side"] == "over"),
                         [("Bet365", "Away United", "12.5"), ("Bet365", "Home Town FC", "11.5"), ("Bet365", "Home Town FC", "13.5"), ("Kambi", "Home Town FC", "12.5")])

    def test_each_selection_says_which_read_it_came_from_and_if_it_was_the_first(self):
        def tags(held, now=NOW):
            rows, _ = T.score_pairs([dict(over=held[-2], under=held[-1])], {"epl": league()}, GOALS, CONFIG)
            return {(row["read_slot"], row["first_look"]) for row in T.tag_reads(rows, [dict(over=held[-2], under=held[-1])], held, now, dict(CONFIG, max_kickoff_hours=24, max_price_age_hours=6))}
        self.assertEqual(tags(self.read(20)), {("morning", "yes")})
        self.assertEqual(tags(self.read(200) + self.read(20)), {("morning", "no")})
        self.assertEqual(tags(self.read(200, team="Away United") + self.read(20)), {("morning", "yes")})      # another team's read
        self.assertEqual(tags(self.read(200, book="Ladbrokes") + self.read(20)), {("morning", "yes")})        # another bookmaker's read
        self.assertEqual(tags(self.read(35 * 60) + self.read(20)), {("morning", "yes")})                      # 40 hours before kick-off: no scan could use it
        self.assertEqual(tags(self.read(24 * 60) + self.read(20)), {("morning", "no")})                       # 29 hours: one could
        self.assertEqual(tags(self.read(16 * 60)), {("day before", "yes")})
        self.assertEqual(tags(self.read(12 * 60 + 30)), {("late evening", "yes")})
        self.assertEqual(tags(self.read(-4 * 60), NOW + timedelta(hours=4)), {("line-ups", "yes")})
        split = T.summary([{"result": "won", "pnl_units": "0.9"}, {"result": "won", "pnl_units": "0.8", "first_look": "yes"}, {"result": "lost", "pnl_units": "-1", "first_look": "no"}])["reads"]
        self.assertEqual((split["first"]["pnl_units"], split["later"]["pnl_units"]), (0.8, -1.0))             # an older, untagged one is in neither

    def test_later_reads_alone_stop_when_two_hundred_of_them_lose_for_sure(self):
        good = self.bets([1, 1, 0] * 80)
        bad = [dict(row, pick_id="z" + row["pick_id"], first_look="no") for row in self.bets([1, 0, 0] * 67)]
        self.assertTrue(T.telegram_gate(good + bad[:199])["later_reads"])
        self.assertFalse(T.telegram_gate(good + bad[:200])["later_reads"])
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        gate = dict(settled=104, units=4.68, roi=4.5, later_reads=False)
        self.assertEqual(T.messages([dict(rows[0], first_look="no")], gate), [])
        self.assertEqual(len(T.messages([dict(rows[0], first_look="yes"), dict(rows[1], first_look="no")], gate)), 1)

    def test_waiting_alerts_are_kept_outside_the_repository(self):
        self.assertNotIn(str(T.ROOT), str(T.NEW_SIGNALS))

    def test_the_message_names_the_bet_the_floor_and_the_record(self):
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        row = dict(next(r for r in rows if r["side"] == "over"), model_fair_odds=1.978871, book_odds="1.9", edge=0.137)
        gate = dict(settled=104, units=4.68, roi=4.5)
        text, = T.messages([row], gate)
        self.assertTrue(text.startswith("PAPER TEST, team shots. Not a tip. Odds can be up to 6 hours old: check them first."))
        for part in ("Home Town FC Over 12.5 team shots", "12 Dec 15:00", "1.90 Bet365 (read 12 Dec ", "fair 1.98, edge +14%", "Take 2.08 or more",
                     "half the edge", "0.25u at most", "no other line or bookmaker", "104 settled, +4.7u, ROI +4.5%"):
            self.assertIn(part, text)
        self.assertNotIn("UTC", text)
        self.assertNotIn("h ago", T.messages([row], gate, NOW)[0])
        self.assertIn(", 4 h ago)", T.messages([row], gate, NOW + timedelta(hours=4))[0])
        many = T.messages([row] * 40, gate)
        self.assertGreater(len(many), 1)
        self.assertTrue(all(len(m) <= 3500 for m in many))
        self.assertEqual(sum(m.count("team shots\n") for m in many), 40)

    def bets(self, results, start=datetime(2026, 12, 30, 15, tzinfo=timezone.utc), odds=2.0, clv="0.01"):
        return [dict(pick_id=f"{i:04}", match_id=f"m{i // 2}", kickoff_utc=(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), result="won" if won else "lost",
                     pnl_units=str(odds - 1 if won else -1), book_odds=str(odds), true_close="True", published_to_close_clv=clv) for i, won in enumerate(results)]

    def test_an_old_open_bet_says_why_it_waits(self):
        """Elche v Sevilla, 11 Dec 2026, stayed open for three weeks and no run said why."""
        row = lambda day, **k: dict(kickoff_utc=f"2026-12-{day}T20:00:00Z", match_date=f"2026-12-{day}", league="la-liga", home_team="Elche CF", away_team="Sevilla FC",
                                    match="Elche CF vs Sevilla FC", selection="Elche CF over 13.5", result="pending") | k
        now = datetime(2026, 12, 13, 10, tzinfo=timezone.utc)
        fixture = ("2026-12-11", "la-liga", "elche", "sevilla")
        index = {fixture: {"pending_counts": {"shots": "approved sources disagree"}}}
        reads = [{"fixture": list(fixture), "private-feed": {"counts": {"shots": [14, 9]}}, "pitchapi": {"counts": {"shots": [13, 9]}}}]
        self.assertEqual(T.waiting([row(11), row(13), row(11, result="won")], index, reads, now),
                         ["Shots Fable waiting: Elche CF vs Sevilla FC 2026-12-11, Elche CF over 13.5: approved sources disagree (private-feed 14-9, pitchapi 13-9)"])
        self.assertEqual(T.waiting([row(11)], {}, [], now), ["Shots Fable waiting: Elche CF vs Sevilla FC 2026-12-11, Elche CF over 13.5: no verified result found"])

    def test_signals_go_out_only_while_the_record_is_in_profit(self):
        old = datetime(2026, 12, 7, 15, tzinfo=timezone.utc)
        on = lambda rows: (T.telegram_gate(rows)["on"], T.telegram_gate(rows)["final"])
        self.assertEqual(on([]), (False, False))
        self.assertEqual(on(self.bets([1, 1], old)), (False, False))                                   # +2 is not enough to start
        self.assertEqual(on(self.bets([1, 1, 1, 0, 0], old)), (True, False))                           # started at +3, still above zero
        self.assertEqual(on(self.bets([1, 1, 1, 0, 0, 0], old)), (False, False))                       # level is not profit
        self.assertEqual(on(self.bets([1, 1, 1, 0, 0, 0, 1, 1], old)), (False, False))                 # +2 again: still paused
        self.assertEqual(on(self.bets([1, 1, 1, 0, 0, 0, 1, 1], old) + self.bets([1])), (True, False))
        same = [dict(row, kickoff_utc="2026-12-08T15:00:00Z") for row in self.bets([1, 1, 1, 0, 0, 0, 1, 1, 1], old)]
        self.assertEqual(on(same), (True, False))                                                      # one kick-off time is one step
        waiting = dict(self.bets([1])[0], result="pending", pnl_units="")
        self.assertEqual(T.telegram_gate(self.bets([1], old) + [waiting])["settled"], 1)

    def test_fables_limits_switch_it_off_for_good(self):
        rich = self.bets([1] * 90, datetime(2026, 12, 7, 15, tzinfo=timezone.utc))
        state = lambda rows: T.telegram_gate(rich + rows)
        self.assertEqual((state(self.bets([1, 0] * 60))["on"], state(self.bets([1, 0] * 99))["on"]), (True, True))
        self.assertIn("20 units below", state(self.bets([1] * 5 + [0] * 20 + [1] * 60))["why"])          # it recovered, still off
        self.assertIn("odds moved against", state(self.bets([1, 0] * 60, clv="-0.01"))["why"])
        slow = self.bets([1, 0, 0, 1, 0, 0, 1, 0, 0, 1] * 10, odds=2.0)
        self.assertTrue(state(slow)["final"])
        after = state(self.bets([1, 0] * 100))
        self.assertEqual((after["on"], after["final"], after["why"]), (False, True, "no profit after 200 bets"))
        self.assertTrue(state(self.bets([1, 0, 1, 1, 0] * 40))["on"])
        self.assertEqual(state(self.bets([1, 0] * 100 + [1] * 40))["why"], "no profit after 200 bets")   # stays off

    def test_a_stop_and_a_return_are_told_once(self):
        on, paused, off = (dict(on=o, final=f, why="x", units=1.0, settled=3) for o, f in ((True, False), (False, False), (False, True)))
        self.assertIsNone(T.change_text(None, on)); self.assertIsNone(T.change_text(on, on)); self.assertIsNone(T.change_text(off, off))
        self.assertIn("paused", T.change_text(on, paused)); self.assertIn("switched off", T.change_text(on, off)); self.assertIn("switched off", T.change_text(paused, off)); self.assertIn("back on Telegram", T.change_text(paused, on))

    def test_nothing_is_ever_sent_twice(self):
        import json, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(T, "NEW_SIGNALS", Path(folder) / "new.json"):
            T.NEW_SIGNALS.write_text(json.dumps({"texts": ["a", "b"]}))
            sent = []
            with mock.patch.object(T, "telegram", sent.append):
                T.notify(); T.notify()
            self.assertEqual(sent, ["a", "b"])
            T.NEW_SIGNALS.write_text(json.dumps({"texts": ["a", "b"]}))
            with mock.patch.object(T, "telegram", side_effect=[OSError("x"), None]), mock.patch("builtins.print") as said:
                T.notify()                                                                             # one lost message is told and does not stop the next
            self.assertIn("::warning::", said.call_args_list[0].args[0]); self.assertIn("1 message(s) sent, 1 not confirmed", said.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
