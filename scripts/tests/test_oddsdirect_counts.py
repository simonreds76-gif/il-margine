import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddsdirect_count_prices as counts
from football_count_markets import build_control_odds_rows

NOW = datetime(2026, 12, 12, 9, 54, tzinfo=timezone.utc)
TARGET = {"id": 72478800, "home": "Fulham FC", "away": "Brentford FC", "date": "2026-12-12T15:00:00Z", "league": {"slug": "england-premier-league"}}


def price(market, key, name, line, odds, team=None, period="ft", player=None, suspended=False):
    return {"market": market, "market_key": key, "period": period, "team": team, "name": name, "line": line,
            "player": player, "odds": odds, "suspended": suspended}


def three_way(market, line, over, exactly, under, **extra):
    return [price(market, "total_corners", name, line, odds, **extra) for name, odds in (("Over", over), ("Exactly", exactly), ("Under", under))]


CORNERS = (three_way("Corners", 9.0, 1.8, 8.0, 2.75)
           + three_way("Alternative Corners", 8.0, 1.4, 8.5, 4.0)
           + three_way("Alternative Corners", 10.0, 2.4, 8.5, 1.9)
           + three_way("Alternative Corners", 11.0, 3.4, 9.5, 1.5))
SHOTS = [price("Fulham Total Shots", "total_shots", "Over", 13.5, 1.909, team="home"), price("Fulham Total Shots", "total_shots", "Under", 13.5, 1.909, team="home"),
         price("Brentford Total Shots", "total_shots", "Over", 11.5, 1.8, team="away"), price("Brentford Total Shots", "total_shots", "Under", 11.5, 2.0, team="away"),
         price("Total Shots", "total_shots", "Over", 25.5, 1.909), price("Total Shots", "total_shots", "Under", 25.5, 1.909)]


def entry(rows, **changes):
    return {"fixture_id": "501", "competition": "England Premier League", "name": "Fulham v Brentford", "home": "Fulham", "away": "Brentford",
            "kickoff": "2026-12-12T15:00:00Z", "captured_at": "2026-12-12T09:40:10Z", "slot": "open", "rows": rows, **changes}


def markets(rows, **changes):
    events, skipped = counts.normalize({"fixtures": [entry(rows, **changes)]}, NOW, [TARGET])
    return {market["name"]: market for event in events for market in event["bookmakers"]["Bet365"]}, skipped


def lines(market):
    return {item["hdp"]: {side: item[side] for side in ("over", "under") if side in item} for item in market["odds"]}


class Corners(unittest.TestCase):
    def test_three_way_prices_are_written_as_the_half_lines_they_settle_like(self):
        found, _ = markets(CORNERS)
        # "Over 9" wins on 10 or more, so it is over 9.5; "Under 10" wins on 9 or fewer, so it is under 9.5.
        self.assertEqual(lines(found["Corners Totals"]), {7.5: {"under": 4.0}, 8.5: {"over": 1.4, "under": 2.75}, 9.5: {"over": 1.8, "under": 1.9},
                                                         10.5: {"over": 2.4, "under": 1.5}, 11.5: {"over": 3.4}})

    def test_rows_reach_the_history_file_format_as_bet365_match_corners_with_the_time_of_the_read(self):
        events, _ = counts.normalize({"fixtures": [entry(CORNERS)]}, NOW, [TARGET])
        rows = build_control_odds_rows(events, "Premier League", "WRONG_TIME")
        self.assertEqual(len(rows), 8)
        self.assertEqual({(row["market"], row["bookmaker"], row["source"], row["captured_at"], row["event_id"], row["home_team"], row["kickoff_at"]) for row in rows},
                         {("MATCH_CORNERS", "Bet365", "oddsdirect_bet365", "2026-12-12T09:40:10Z", "72478800", "Fulham FC", "2026-12-12T15:00:00Z")})
        self.assertIn(("9.5", "over", "1.8000"), {(row["line"], row["side"], row["odds_decimal"]) for row in rows})
        self.assertTrue(all(float(row["line"]) % 1 == 0.5 for row in rows))          # never a whole-number line: those would push in the models

    def test_a_whole_number_line_without_its_exactly_price_is_not_guessed(self):
        found, skipped = markets([row for row in CORNERS if row["name"] != "Exactly"])
        self.assertNotIn("Corners Totals", found)
        self.assertEqual(skipped["corner_line_not_understood"], 8)

    def test_two_way_half_lines_are_taken_as_they_are(self):
        found, _ = markets([price("Corners", "total_corners", "Over", 9.5, 1.83), price("Corners", "total_corners", "Under", 9.5, 1.83)])
        self.assertEqual(lines(found["Corners Totals"]), {9.5: {"over": 1.83, "under": 1.83}})

    def test_half_team_and_suspended_prices_are_left_out(self):
        rows = (CORNERS + three_way("Corners - 1st Half", 4.0, 1.9, 5.0, 2.6, period="h1") + three_way("Fulham Corners", 5.0, 2.3, 6.0, 1.9, team="home")
                + three_way("Alternative Corners", 12.0, 5.0, 12.0, 1.2, suspended=True))
        found, _ = markets(rows)
        self.assertEqual(sorted(lines(found["Corners Totals"])), [7.5, 8.5, 9.5, 10.5, 11.5])

    def test_a_ladder_that_does_not_run_in_order_is_dropped_whole(self):
        found, skipped = markets(CORNERS + three_way("Alternative Corners", 12.0, 1.2, 12.0, 1.3))
        self.assertNotIn("Corners Totals", found)
        self.assertEqual(skipped["corner_ladder_out_of_order"], 1)

    def test_a_pair_that_adds_up_to_an_impossible_margin_is_dropped(self):
        found, skipped = markets(three_way("Corners", 9.0, 2.4, 8.0, 2.75) + three_way("Alternative Corners", 10.0, 3.4, 8.5, 2.5))
        self.assertEqual(lines(found["Corners Totals"]), {8.5: {"under": 2.75}, 10.5: {"over": 3.4}})    # over 9.5 at 2.4 with under 9.5 at 2.5 cannot both be right
        self.assertEqual(skipped["corner_pair_margin_out_of_range"], 1)


class TeamShots(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("team_shots_scrape_odds", Path(__file__).resolve().parents[1] / "team-shots-scrape-odds.py")
        self.scrape = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.scrape)

    def test_each_teams_two_way_line_is_written_when_it_agrees_with_the_match_line(self):
        events, _ = counts.normalize({"fixtures": [entry(SHOTS)]}, NOW, [TARGET])
        found = {market["name"]: market for market in events[0]["bookmakers"]["Bet365"]}
        self.assertEqual(lines(found["Total Shots Home"]), {13.5: {"over": 1.909, "under": 1.909}})
        self.assertEqual(lines(found["Total Shots Away"]), {11.5: {"over": 1.8, "under": 2.0}})
        rows = self.scrape._extract_odds_api_rows(events, {"competition": "Premier League"}, "WRONG_TIME")
        self.assertEqual({(row["team"], row["line"], row["side"], row["odds_decimal"]) for row in rows},
                         {("Fulham FC", 13.5, "over", "1.9090"), ("Fulham FC", 13.5, "under", "1.9090"),
                          ("Brentford FC", 11.5, "over", "1.8000"), ("Brentford FC", 11.5, "under", "2.0000")})
        self.assertEqual({(row["market"], row["bookmaker"], row["source"], row["captured_at"], row["event_id"]) for row in rows},
                         {("TEAM_SHOTS", "Bet365", "oddsdirect_bet365", "2026-12-12T09:40:10Z", "72478800")})

    def test_team_lines_that_do_not_add_up_to_the_match_line_are_not_written(self):
        # Seen on 8 Dec: one side at 14.5, the other at 8.5, the match at 30.5.
        rows = [dict(row, line=8.5) if row["team"] == "away" else row for row in SHOTS[:4]] + [dict(row, line=30.5) for row in SHOTS[4:]]
        found, skipped = markets(rows + CORNERS)
        self.assertEqual(sorted(found), ["Corners Totals"])
        self.assertEqual(skipped["team_shots_disagree_with_match_line"], 1)

    def test_no_match_line_to_check_against_means_no_team_rows(self):
        found, skipped = markets(SHOTS[:4])
        self.assertEqual(found, {})
        self.assertEqual(skipped["team_shots_without_match_line"], 1)

    def test_a_side_that_is_not_one_clean_over_under_pair_stops_both(self):
        for broken in (SHOTS[:3] + SHOTS[4:],                                                      # under missing
                       SHOTS[:3] + [dict(SHOTS[3], line=12.5)] + SHOTS[4:],                       # two different lines
                       SHOTS[:3] + [dict(SHOTS[3], suspended=True)] + SHOTS[4:],                  # suspended
                       SHOTS[:2] + [dict(row, line=11.0) for row in SHOTS[2:4]] + SHOTS[4:],      # whole-number line
                       SHOTS[:2] + [dict(SHOTS[2], odds=1.2), dict(SHOTS[3], odds=1.2)] + SHOTS[4:]):   # impossible margin
            found, skipped = markets(broken)
            self.assertEqual(found, {})
            self.assertEqual(skipped["team_shots_not_a_clean_pair"], 1)

    def test_alternative_shots_on_target_and_half_markets_are_ignored(self):
        extra = [price("Fulham Alternative Total Shots", "total_shots", "Over", 2.5, 1.05, team="home"),
                 price("Fulham Total Shots on Target", "total_shots_on_target", "Over", 4.5, 1.9, team="home"),
                 price("Fulham Total Shots - 1st Half", "total_shots", "Over", 6.5, 1.9, team="home", period="h1")]
        found, _ = markets(SHOTS + extra)
        self.assertEqual(lines(found["Total Shots Home"]), {13.5: {"over": 1.909, "under": 1.909}})


class Fixtures(unittest.TestCase):
    def test_only_the_exact_fresh_pre_match_fixture_is_used(self):
        for changes, reason in (({"kickoff": "2026-12-12T17:30:00Z"}, "fixture_not_matched"),
                                ({"home": "Brentford", "away": "Fulham"}, "fixture_not_matched"),
                                ({"competition": "UEFA Champions League"}, "competition_not_modelled"),
                                ({"captured_at": "2026-12-12T03:40:00Z"}, "stale_read"),
                                ({"captured_at": "2026-12-12T10:40:00Z"}, "not_a_pre_match_read"),
                                ({"captured_at": "nonsense"}, "not_a_pre_match_read")):
            found, skipped = markets(CORNERS, **changes)
            self.assertEqual(found, {})
            self.assertEqual(skipped[reason], 1, reason)
        late = datetime(2026, 12, 12, 15, 1, tzinfo=timezone.utc)
        self.assertEqual(counts.normalize({"fixtures": [entry(CORNERS, captured_at="2026-12-12T14:54:00Z")]}, late, [TARGET])[0], [])

    def test_two_candidate_targets_for_one_fixture_are_refused(self):
        events, skipped = counts.normalize({"fixtures": [entry(CORNERS)]}, NOW, [TARGET, dict(TARGET, id=2)])
        self.assertEqual((events, skipped["fixture_not_matched"]), ([], 1))


class Merge(unittest.TestCase):
    def write(self, folder, rows):
        path = Path(folder) / "counts.json"
        path.write_text(json.dumps({"fixtures": [entry(rows)]}))
        return path

    def test_bet365_markets_are_added_and_everything_else_is_kept(self):
        payload = [{**TARGET, "bookmakers": {"Kambi": [{"name": "Corners Totals", "odds": [{"hdp": 9.5, "over": 1.85, "under": 1.85}]}],
                                             "Bet365": [{"name": "Corners Totals", "odds": [{"hdp": 10, "over": 2.0, "under": 1.8}]},
                                                        {"name": "Goalkeeper Saves", "odds": []}]}}]
        with tempfile.TemporaryDirectory() as folder:
            merged, receipt = counts.capture_and_merge(payload, [TARGET], now=NOW, path=self.write(folder, CORNERS + SHOTS))
        self.assertEqual(receipt["status"], "OK")
        self.assertEqual((receipt["corners_quotes"], receipt["team_shots_quotes"], receipt["errors"], receipt["requests"]), (8, 4, [], 0))
        books = merged[0]["bookmakers"]
        self.assertEqual(books["Kambi"], payload[0]["bookmakers"]["Kambi"])
        self.assertEqual(sorted(market["name"] for market in books["Bet365"]), ["Corners Totals", "Goalkeeper Saves", "Total Shots Away", "Total Shots Home"])
        self.assertEqual(next(m for m in books["Bet365"] if m["name"] == "Corners Totals")["source"], "oddsdirect_bet365")
        self.assertEqual(payload[0]["bookmakers"]["Bet365"][0]["odds"][0]["hdp"], 10)       # the caller's payload is not altered

    def test_a_fixture_the_scan_did_not_fetch_is_added_from_its_target(self):
        with tempfile.TemporaryDirectory() as folder:
            merged, receipt = counts.capture_and_merge([], [TARGET], now=NOW, path=self.write(folder, CORNERS))
        self.assertEqual([(event["id"], event["home"], sorted(event["bookmakers"])) for event in merged], [(72478800, "Fulham FC", ["Bet365"])])

    def test_without_the_file_the_scan_goes_on_unchanged(self):
        payload = [{**TARGET, "bookmakers": {}}]
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(counts.capture_and_merge(payload, [TARGET], now=NOW, path=Path(folder) / "none.json"), (payload, {
                "source": "oddsdirect_bet365", "requests": 0, "errors": [], "team_shots_quotes": 0, "corners_quotes": 0, "status": "NO_FILE"}))
            self.assertEqual(counts.capture_and_merge(payload, [TARGET], now=NOW, path="")[1]["status"], "DISABLED")
            self.assertEqual(counts.capture_and_merge(payload, [], now=NOW, path=Path(folder) / "none.json")[1]["status"], "NO_TARGETS")
            broken = Path(folder) / "broken.json"
            broken.write_text("{not json")
            merged, receipt = counts.capture_and_merge(payload, [TARGET], now=NOW, path=broken)
            self.assertEqual((merged, receipt["status"], receipt["errors"]), (payload, "SOURCE_FAILED", ["oddsdirect_counts_file_unreadable"]))

    def test_stale_reads_are_reported_not_treated_as_a_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            late = datetime(2026, 12, 12, 14, 54, tzinfo=timezone.utc)
            self.assertEqual(counts.capture_and_merge([], [TARGET], now=late, path=self.write(folder, CORNERS))[0], [])    # corners: three hours
            shots, _ = counts.capture_and_merge([], [TARGET], now=late, path=self.write(folder, SHOTS))
            self.assertEqual({market["name"] for market in shots[0]["bookmakers"]["Bet365"]}, {"Total Shots Home", "Total Shots Away"})   # team shots: six
            old = Path(folder) / "old.json"
            old.write_text(json.dumps({"fixtures": [entry(SHOTS, captured_at="2026-12-12T08:40:00Z")]}))
            merged, receipt = counts.capture_and_merge([], [TARGET], now=late, path=old)
        self.assertEqual((merged, receipt["status"], receipt["skipped"], receipt["errors"]), ([], "NO_FRESH_MARKETS", {"stale_read": 1}, []))


if __name__ == "__main__":
    unittest.main()
