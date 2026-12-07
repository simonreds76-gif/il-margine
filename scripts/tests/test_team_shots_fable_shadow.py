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

    def test_alert_shows_uk_time(self):
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        text = T.signal_text(next(r for r in rows if r["side"] == "over"), "Shots Fable 5.2")
        self.assertIn("kick-off 12 Dec 15:00 UK time", text)
        self.assertNotIn("UTC", text)

    def test_waiting_alerts_are_kept_outside_the_repository(self):
        self.assertNotIn(str(T.ROOT), str(T.NEW_SIGNALS))

    def test_alert_text_names_the_bet(self):
        rows, _ = T.score_pairs([pair("Home Town FC", 12.5, 1.9, 1.9)], {"epl": league()}, GOALS, CONFIG)
        text = T.signal_text(next(r for r in rows if r["side"] == "over"), "Shots Fable 5.2")
        self.assertIn("Shots Fable 5.2", text); self.assertIn("Home Town FC over 12.5 @ 1.90 (Bet365)", text); self.assertIn("1u paper", text)


if __name__ == "__main__":
    unittest.main()
