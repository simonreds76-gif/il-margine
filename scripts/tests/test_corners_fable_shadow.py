import importlib.util
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("corners_fable_shadow", SCRIPTS / "corners-fable-shadow.py")
T = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = T
spec.loader.exec_module(T)
import corners_fable as C

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
KICK = NOW + timedelta(hours=29)
CONFIG = {"model": "corners_fable_5_2", "display_name": "Corners Fable 5.2", "status": "ACTIVE_SHADOW", "activated_at": "2026-12-07T21:00:00+00:00",
          "model_version": "t", "parameters": {"k": 3, "half_life_days": 240, "beta": [-0.026, 0.334, 0.370, 0.153, -0.122, 0.242, 0.265], "alpha": 0.015},
          "allowed_leagues": ["epl"], "bookmakers": ["Bet365", "Grosvenor", "Paddy Power"], "minimum_edge": 0.05, "max_price_age_hours": 3,
          "max_kickoff_hours": 72, "stake_units": 1, "real_stake_units": 0,
          "history_seasons": ["2025-2026"], "current_season": {"label": "2026-2027", "code": "2627"}}


def results(n=60, corners=("6", "4")):
    out = []
    for i in range(n):
        day = datetime(2026, 8, 15) + timedelta(days=i)
        out.append({"Date": day.strftime("%d/%m/%Y"), "HomeTeam": "Harbour Town", "AwayTeam": "Avon Rovers",
                    "HC": corners[0], "AC": corners[1], "HS": "15", "AS": "10", "FTHG": "1", "FTAG": "0"})
    return out


def forms():
    return {"epl": C.Form(C.read_season(results(), "epl", "2026-2027"), 3, 240)}


def price(book, line, side, odds, minutes_ago=20, kick=KICK, market="MATCH_CORNERS", home="Harbour Town FC"):
    return {"captured_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "kickoff_at": kick.isoformat(), "bookmaker": book,
            "competition": "Premier League", "home_team": home, "away_team": "Avon Rovers", "market": market, "line": str(line),
            "side": side, "odds_decimal": str(odds), "source": "test"}


GOALS = {("epl", "epl|Harbour Town", "epl|Avon Rovers"): (1.7, 1.0, "2026-12-12")}


def scored(rows, config=CONFIG):
    quotes, _ = T.latest_quotes(rows, config, NOW)
    return T.score(quotes, forms(), GOALS, config)


class Quotes(unittest.TestCase):
    def test_the_newest_fresh_price_is_kept_for_each_bookmaker_line_and_side(self):
        rows = [price("Bet365", 9.5, "over", 1.80, 90), price("Bet365", 9.5, "over", 1.90, 20), price("Bet365", 9.5, "under", 1.90, 20)]
        quotes, _ = T.latest_quotes(rows, CONFIG, NOW)
        self.assertEqual(sorted((q["side"], q["odds"]) for q in quotes), [("over", 1.90), ("under", 1.90)])

    def test_stale_started_and_other_market_prices_are_left_out(self):
        rows = [price("Bet365", 9.5, "over", 1.9, 60 * 5), price("Bet365", 9.5, "under", 1.9, 20, kick=NOW - timedelta(minutes=5)),
                price("Bet365", 9.5, "over", 1.9, 20, market="MATCH_CORNERS_ALT"), price("Kambi", 9.5, "over", 1.9, 20)]
        quotes, left_out = T.latest_quotes(rows, CONFIG, NOW)
        self.assertEqual(quotes, [])
        self.assertEqual(left_out["stale_price"], 1)

    def test_a_whole_number_line_is_kept(self):
        quotes, _ = T.latest_quotes([price("Bet365", 10, "over", 1.9), price("Bet365", 10, "under", 1.9)], CONFIG, NOW)
        self.assertEqual({q["line"] for q in quotes}, {10.0})


class Scoring(unittest.TestCase):
    def test_confirmed_snapshot_drives_both_corners_inputs_and_fallback_uses_legacy(self):
        import gzip
        import json
        from unittest.mock import patch

        roster = forms()
        pack = {"version": 1, "as_of": "2026-12-11", "players": {},
                "leagues": {"L": {"name": "Premier League", "country": "England", "status": "confirmed"}},
                "clubs": {"C1": {"name": "Harbour Town", "current_league": "L", "status": "confirmed",
                                 "spellings": [{"text": "New Harbour", "status": "confirmed"},
                                               {"text": "Harbour Town FC", "status": "probable"}]},
                          "C2": {"name": "Avon Rovers", "current_league": "L", "status": "confirmed"}}}
        with tempfile.TemporaryDirectory() as temp:
            snapshot = Path(temp)/"clubs.json.gz"
            snapshot.write_bytes(gzip.compress(json.dumps(pack).encode()))
            matcher = T.club_matcher(roster, NOW, snapshot)
            quotes, _ = T.latest_quotes([price("Bet365", 9.5, side, 1.9, home="New Harbour")
                                         for side in ("over", "under")], CONFIG, NOW)
            odds = [price("Bet365", 0, side, value, market="MATCH_ODDS", home="New Harbour")
                    for side, value in (("home", 1.8), ("draw", 4.2), ("away", 5.5))]
            odds += [price("Bet365", 2.5, side, value, market="MATCH_GOALS", home="New Harbour")
                     for side, value in (("over", 1.8), ("under", 2.1))]
            with patch.object(T.SHOTS, "team_id", side_effect=AssertionError("Legacy resolver used")):
                goals, _ = T.expected_goals(roster, odds, NOW, fetch=lambda _: [], team_matcher=matcher)
                self.assertEqual(set(goals), set(GOALS))
                candidates, _ = T.score(quotes, roster, goals, CONFIG, team_matcher=matcher)
                self.assertEqual(len(candidates), 2)
            with patch("builtins.print") as warning:
                self.assertEqual(matcher("epl", "Harbour Town FC"), "epl|Harbour Town")
                warning.assert_called_once_with("legacy-fallback: Harbour Town FC")
            self.assertEqual(matcher.counts(), {"source": "confirmed-only", "matched": 3, "lookups": 3,
                                                "legacy_fallbacks": 1})
            for age, file, warning in ((0, snapshot.parent/"missing", "missing"), (3, snapshot, "stale")):
                with patch("builtins.print") as log:
                    fallback = T.club_matcher(roster, NOW + timedelta(days=age), file)
                    self.assertEqual(fallback("epl", "Harbour Town FC"), "epl|Harbour Town")
                    self.assertEqual(fallback.counts(), {"source": "legacy", "matched": 1, "lookups": 1, "legacy_fallbacks": 0})
                    log.assert_called_once()
                    self.assertIn(f"Corners Fable club snapshot {warning}", log.call_args.args[0])

    def test_each_bookmaker_main_line_is_priced_on_both_sides(self):
        rows = [price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 1.90), price("Bet365", 10.5, "over", 2.60), price("Bet365", 10.5, "under", 1.50)]
        candidates, _ = scored(rows)
        self.assertEqual(sorted((c["side"], c["line"]) for c in candidates), [("over", "9.5"), ("under", "9.5")])
        over = next(c for c in candidates if c["side"] == "over")
        mean = forms()["epl"].match_mean("epl|Harbour Town", "epl|Avon Rovers", KICK.date().toordinal(), 1.7, 1.0, CONFIG["parameters"]["beta"])
        win, _, lose = C.chances(9.5, mean, 0.015)
        self.assertAlmostEqual(float(over["model_mean"]), mean, places=5)
        self.assertAlmostEqual(float(over["edge"]), C.expected_return(1.90, win, lose), places=5)
        self.assertEqual(over["team"], "")
        self.assertEqual(over["match"], "Harbour Town FC vs Avon Rovers")

    def test_the_highest_price_on_the_line_is_taken_even_from_a_bookmaker_quoting_one_side(self):
        rows = [price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 1.90), price("Grosvenor", 9.5, "over", 2.05)]
        over = next(c for c in scored(rows)[0] if c["side"] == "over")
        self.assertEqual((over["bookmaker"], float(over["book_odds"])), ("Grosvenor", 2.05))
        self.assertEqual(over["probability_reference_bookmaker"], "Bet365")
        self.assertAlmostEqual(float(over["market_fair_probability"]), 0.5, places=6)

    def test_bookmakers_with_different_main_lines_are_all_candidates(self):
        rows = [price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 1.90),
                price("Paddy Power", 10.5, "over", 2.00), price("Paddy Power", 10.5, "under", 1.80), price("Paddy Power", 9.5, "over", 1.50), price("Paddy Power", 9.5, "under", 2.50)]
        self.assertEqual(sorted({c["line"] for c in scored(rows)[0]}), ["10.5", "9.5"])

    def test_every_line_in_the_price_range_is_priced_and_tagged(self):
        config = dict(CONFIG, other_lines={"min_price": 1.5, "max_price": 3.0})
        rows = [price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 1.90),
                price("Paddy Power", 10.5, "over", 2.80), price("Paddy Power", 10.5, "under", 1.40), price("Paddy Power", 9.5, "over", 1.85), price("Paddy Power", 9.5, "under", 1.95),
                price("Paddy Power", 13.5, "over", 7.50), price("Paddy Power", 13.5, "under", 1.05), price("Grosvenor", 8.5, "over", 1.55)]
        candidates, _ = scored(rows, config)
        by_line = {(c["line"], c["side"]): c for c in candidates}
        self.assertEqual(sorted(by_line), [("10.5", "over"), ("8.5", "over"), ("9.5", "over"), ("9.5", "under")])   # 13.5 and under 10.5 at 1.40 are out of range
        self.assertEqual((by_line[("9.5", "over")]["line_role"], by_line[("10.5", "over")]["line_role"], by_line[("8.5", "over")]["line_role"]), ("main", "other", "other"))
        self.assertAlmostEqual(float(by_line[("10.5", "over")]["market_fair_probability"]), (1 / 2.80) / (1 / 2.80 + 1 / 1.40), places=6)
        self.assertEqual(by_line[("10.5", "over")]["probability_reference_bookmaker"], "Paddy Power")
        self.assertEqual((by_line[("8.5", "over")]["market_fair_probability"], by_line[("8.5", "over")]["probability_reference_bookmaker"]), ("", ""))
        self.assertEqual(by_line[("9.5", "under")]["bookmaker"], "Paddy Power")

    def test_a_whole_line_counts_the_push_as_stake_back(self):
        rows = [price("Bet365", 10, "over", 1.95), price("Bet365", 10, "under", 1.85)]
        over = next(c for c in scored(rows)[0] if c["side"] == "over")
        mean = float(over["model_mean"])
        win, push, lose = C.chances(10, mean, 0.015)
        self.assertGreater(push, 0.05)
        self.assertAlmostEqual(float(over["edge"]), win * 0.95 - lose, places=5)
        self.assertAlmostEqual(float(over["model_fair_odds"]), 1 + lose / win, places=4)

    def test_a_fixture_without_match_odds_or_a_known_club_is_reported_not_priced(self):
        rows = [price("Bet365", 9.5, "over", 1.9, home="Somewhere Else"), price("Bet365", 9.5, "under", 1.9, home="Somewhere Else")]
        candidates, left_out = scored(rows)
        self.assertEqual(candidates, [])
        self.assertEqual(left_out["club_not_recognised"], 1)
        quotes, _ = T.latest_quotes([price("Bet365", 9.5, "over", 1.9), price("Bet365", 9.5, "under", 1.9)], CONFIG, NOW)
        self.assertEqual(T.score(quotes, forms(), {}, CONFIG)[1]["no_match_odds_yet"], 1)


class Registering(unittest.TestCase):
    def rows(self):
        return [price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 2.60), price("Grosvenor", 9.5, "under", 2.70)]

    def test_one_selection_per_match_at_the_best_edge(self):
        candidates, _ = scored(self.rows())
        ledger, new = T.register([], candidates, CONFIG, NOW)
        self.assertEqual(len(new), 1)
        self.assertEqual((new[0]["side"], new[0]["bookmaker"]), ("under", "Grosvenor"))
        self.assertGreaterEqual(float(new[0]["edge"]), 0.05)
        self.assertEqual(ledger[0]["book_price_at_publication"], new[0]["book_odds"])
        again, newer = T.register(ledger, candidates, CONFIG, NOW + timedelta(minutes=30))
        self.assertEqual((len(again), newer), (1, []))

    def test_nothing_below_five_percent_and_nothing_when_switched_off(self):
        fair, _ = scored([price("Bet365", 9.5, "over", 1.60), price("Bet365", 9.5, "under", 1.60)])
        self.assertEqual(T.register([], fair, CONFIG, NOW)[1], [])
        candidates, _ = scored(self.rows())
        self.assertEqual(T.register([], candidates, dict(CONFIG, status="PAUSED"), NOW)[1], [])


class Following(unittest.TestCase):
    def bet(self):
        candidates, _ = scored([price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 2.60)])
        return T.register([], candidates, CONFIG, NOW)[0]

    def test_the_closing_price_is_the_last_one_before_kick_off_on_the_same_terms(self):
        ledger = self.bet()
        later = [dict(price("Bet365", 9.5, "under", 2.40), captured_at=(KICK - timedelta(minutes=30)).isoformat()),
                 dict(price("Bet365", 9.5, "under", 2.00), captured_at=(KICK + timedelta(minutes=5)).isoformat()),
                 dict(price("Bet365", 10.5, "under", 1.50), captured_at=(KICK - timedelta(minutes=10)).isoformat())]
        T.follow_closing(ledger, later, KICK + timedelta(hours=1))
        self.assertEqual(float(ledger[0]["closing_odds"]), 2.40)
        self.assertEqual(ledger[0]["true_close"], "true")
        self.assertAlmostEqual(float(ledger[0]["published_to_close_clv"]), 2.60 / 2.40 - 1, places=5)

    def test_an_early_last_price_is_not_called_a_close(self):
        ledger = self.bet()
        T.follow_closing(ledger, [dict(price("Bet365", 9.5, "under", 2.50), captured_at=(KICK - timedelta(hours=6)).isoformat())], KICK + timedelta(hours=1))
        self.assertEqual(ledger[0]["true_close"], "false")

    def test_settlement_uses_the_total_and_pushes_on_a_whole_line(self):
        candidates, _ = scored([price("Bet365", 10, "over", 1.60), price("Bet365", 10, "under", 2.90)])
        ledger, _ = T.register([], candidates, CONFIG, NOW)
        after = KICK + timedelta(hours=4)
        ident = (ledger[0]["match_date"], "epl", T.key("Harbour Town FC"), T.key("Avon Rovers"))
        T.settle(ledger, {ident: {"total_corners": 10, "observed_at": after.isoformat()}}, after)
        self.assertEqual((ledger[0]["result"], float(ledger[0]["pnl_units"]), int(ledger[0]["actual_total_corners"])), ("push", 0.0, 10))
        candidates, _ = scored([price("Bet365", 9.5, "over", 1.60), price("Bet365", 9.5, "under", 2.90)])
        ledger, _ = T.register([], candidates, CONFIG, NOW)
        T.settle(ledger, {ident: {"total_corners": 8, "observed_at": after.isoformat()}}, after)
        self.assertEqual((ledger[0]["result"], float(ledger[0]["pnl_units"])), ("won", 1.9))


class HistoryFiles(unittest.TestCase):
    def test_the_saved_copy_is_used_when_the_results_site_is_away(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            T.save_season(root, "epl", "2026-2027", results(12))

            def away(path):
                raise OSError("down")
            matches, note = T.season_results(root, "epl", CONFIG, fetch=away)
            self.assertEqual(len(matches), 12)
            self.assertIn("saved copy", note)

    def test_a_fuller_download_replaces_the_saved_copy_and_a_shorter_one_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            T.save_season(root, "epl", "2026-2027", results(12))
            self.assertEqual(len(T.season_results(root, "epl", CONFIG, fetch=lambda path: results(14))[0]), 14)
            self.assertEqual(len(T.season_results(root, "epl", CONFIG, fetch=lambda path: results(3))[0]), 14)
            self.assertEqual(len(T.season_results(root, "epl", CONFIG, fetch=lambda path: (_ for _ in ()).throw(OSError("down")))[0]), 14)


class Record(unittest.TestCase):
    def test_the_record_is_split_by_main_and_other_lines(self):
        rows = [{"result": "won", "pnl_units": "0.9", "line_role": "main"}, {"result": "push", "pnl_units": "0", "line_role": "other"}, {"result": "pending", "line_role": "other"}]
        split = T.summary(rows)["line_roles"]
        self.assertEqual((split["main"]["settled"], split["other"]["settled"], split["other"]["pending"]), (1, 1, 1))


class Alerts(unittest.TestCase):
    def test_the_message_reads_as_a_bet_in_uk_time(self):
        candidates, _ = scored([price("Bet365", 9.5, "over", 1.90), price("Bet365", 9.5, "under", 2.60)])
        row = T.register([], candidates, CONFIG, NOW)[1][0]
        text = T.signal_text(row, "Corners Fable 5.2")
        self.assertIn("Corners Fable 5.2 | Harbour Town FC vs Avon Rovers", text)
        self.assertIn("under 9.5 corners @ 2.60 (Bet365)", text)
        self.assertIn("1u paper, kick-off 13 Dec 15:00 UK time", text)
        self.assertNotIn("—", text)


class Wiring(unittest.TestCase):
    def load(self, filename):
        spec = importlib.util.spec_from_file_location(filename.replace("-", "_")[:-3], SCRIPTS / filename)
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = loaded
        spec.loader.exec_module(loaded)
        return loaded

    def test_the_admin_snapshot_carries_the_corners_record(self):
        files = self.load("team-shots-live-snapshot.py").SNAPSHOT_FILES
        for name in ("shadow.csv", "candidates.csv", "status.json"):
            self.assertIn(f"data/football-form/corners-fable-{name}", files)

    def test_pending_corners_selections_ask_for_their_results(self):
        self.assertIn("corners-fable-shadow.csv", self.load("fetch-results-snapshot.py").COUNT_LEDGER_NAMES)


if __name__ == "__main__":
    unittest.main()
