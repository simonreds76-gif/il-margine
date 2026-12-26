import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shots_fable as S


def season(n=30, name="s1", shots=(14, 10), year=2025):
    out = []
    for i in range(n):
        date = f"{year}-{9 + (i + 1) // 28:02d}-{(i + 1) % 28 + 1:02d}"
        out.append({"id": f"{name}{i}", "league": "x", "date": date, "season": name,
                    "home": {"tid": "H", "name": "Home Town", "score": 1, "shots": shots[0]},
                    "away": {"tid": "A", "name": "Away United", "score": 0, "shots": shots[1]}})
    return sorted(out, key=lambda m: (m["date"], m["id"]))


class Model(unittest.TestCase):
    def test_level_starts_from_last_season_and_follows_this_one(self):
        first = S.League(season(30, "s1", (14, 10)) + season(1, "s2", (20, 16), 2026), 10, 120)
        later = S.League(season(30, "s1", (14, 10)) + season(30, "s2", (20, 16), 2026), 10, 120)
        self.assertAlmostEqual(first.level(), (36 + 60 * 12) / 62, places=6)
        self.assertGreater(later.level(), 14.5)

    def test_a_strong_shooting_side_is_priced_above_the_league_level(self):
        league = S.League(season(), 10, 120)
        day = 739600
        base, attack, defence = league.parts("H", "A", "home", day)
        self.assertGreater(base, league.level())           # home side
        self.assertAlmostEqual(attack, 1.0, delta=0.05)     # ratios are relative to this pairing's own history
        beta = [0.0, 0.66, 0.62, 0.27, -0.12]
        self.assertGreater(S.mean_shots((base, attack, defence), 2.2, 0.8, beta), S.mean_shots((base, attack, defence), 0.8, 2.2, beta))

    def test_no_price_before_the_league_has_a_level(self):
        self.assertIsNone(S.League(season(5), 10, 120).parts("H", "A", "home", 739600))

    def test_probability_of_over_is_the_upper_tail(self):
        total = sum(math.exp(S.nb_logpmf(count, 13.0, 0.049)) for count in range(150))
        self.assertAlmostEqual(total, 1.0, places=6)
        self.assertAlmostEqual(S.prob_over(12.5, 13.0, 0.049), sum(math.exp(S.nb_logpmf(count, 13.0, 0.049)) for count in range(13, 150)), places=6)

    def test_match_odds_give_back_sensible_goals(self):
        home, away = S.expected_goals(1.42, 4.5, 7.5, 1.8, 2.0)
        self.assertGreater(home, away * 1.8)
        self.assertAlmostEqual(home + away, 2.83, delta=0.15)


class Names(unittest.TestCase):
    NAMES = {"t1": "Manchester United", "t2": "Manchester City", "t3": "Sevilla", "t4": "Wolverhampton Wanderers", "t5": "Real Madrid", "t6": "Atlético Madrid"}

    def test_bookmaker_spellings_find_one_club(self):
        self.assertEqual(S.team_id("Sevilla FC", self.NAMES), "t3")
        self.assertEqual(S.team_id("Wolves", self.NAMES), "t4")
        self.assertEqual(S.team_id("Manchester United", self.NAMES), "t1")
        self.assertEqual(S.team_id("Atletico Madrid", self.NAMES), "t6")

    def test_an_ambiguous_spelling_finds_none(self):
        self.assertIsNone(S.team_id("Manchester", self.NAMES))
        self.assertIsNone(S.team_id("Madrid", self.NAMES))

    def test_bookmaker_spellings_the_word_match_cannot_settle_use_the_shared_club_key(self):
        # Until 8 Dec 2026 these six clubs were never recognised, so no match of theirs was priced.
        names = {"b1": "Bayern München", "b2": "1. FC Köln", "s1": "Espanyol", "s2": "Barcelona", "s3": "Real Betis", "s4": "Sevilla",
                 "f1": "Rennes", "i1": "Inter", "i2": "Milan"}
        for spelling, club in (("Bayern Munich", "b1"), ("1. FC Cologne", "b2"), ("Espanyol Barcelona", "s1"), ("Real Betis Seville", "s3"),
                               ("Stade Rennais FC", "f1"), ("Inter Milano", "i1"), ("FC Barcelona", "s2"), ("AC Milan", "i2"), ("Sevilla FC", "s4")):
            self.assertEqual(S.team_id(spelling, names), club, spelling)
        self.assertIsNone(S.team_id("Rovers United", names))

    def test_line_file_names_are_learned_from_played_matches(self):
        matches = [dict(m, date=f"2025-09-{7 * i + 1:02d}") for i, m in enumerate(season(3))]   # a week apart
        rows = [{"Date": f"{m['date'][8:]}/{m['date'][5:7]}/{m['date'][:4]}", "HomeTeam": "Home T", "AwayTeam": "Away Utd", "FTHG": "1", "FTAG": "0"} for m in matches]
        self.assertEqual(S.learn_line_names(matches, rows), {"Home T": "H", "Away Utd": "A"})
        goals = S.upcoming_goals([{"Div": "E0", "Date": "07/12/2026", "HomeTeam": "Home T", "AwayTeam": "Away Utd", "B365H": "1.42", "B365D": "4.5", "B365A": "7.5",
                                   "B365>2.5": "1.8", "B365<2.5": "2"}], {"epl": {"Home T": "H", "Away Utd": "A"}})
        self.assertEqual(list(goals), [("epl", "H", "A")])
        self.assertEqual(goals[("epl", "H", "A")][2], "2026-12-07")


class LiveLines(unittest.TestCase):
    NAMES = {"epl": {"H": "Home Town", "A": "Away United"}}

    def row(self, market, side, price, book="Bet365", captured="2026-12-12T09:40:00Z", line="", home="Home Town FC"):
        return {"captured_at": captured, "kickoff_at": "2026-12-12T15:00:00Z", "bookmaker": book, "competition": "Premier League",
                "home_team": home, "away_team": "Away United", "market": market, "line": line, "side": side, "odds_decimal": str(price)}

    def book(self, book="Bet365", captured="2026-12-12T09:40:00Z", home=1.5):
        return [self.row("MATCH_ODDS", "home", home, book, captured), self.row("MATCH_ODDS", "draw", 4.5, book, captured), self.row("MATCH_ODDS", "away", 6.5, book, captured),
                self.row("MATCH_GOALS", "over", 1.8, book, captured, "2.5"), self.row("MATCH_GOALS", "under", 2.0, book, captured, "2.5"),
                self.row("MATCH_GOALS", "over", 1.3, book, captured, "1.5"), self.row("MATCH_GOALS", "under", 3.4, book, captured, "1.5")]

    def test_latest_capture_before_now_gives_each_sides_goals(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 12, 10, 0, tzinfo=dt.timezone.utc)
        rows = self.book(captured="2026-12-12T07:40:00Z", home=1.9) + self.book(captured="2026-12-12T09:40:00Z", home=1.5) + self.book(captured="2026-12-12T11:00:00Z", home=3.0)
        goals = S.live_goals(rows, self.NAMES, now)
        home, away, when = goals[("epl", "H", "A")]
        want = S.expected_goals(1.5, 4.5, 6.5, 1.8, 2.0)
        self.assertAlmostEqual(home, want[0], places=6); self.assertAlmostEqual(away, want[1], places=6)
        self.assertEqual(when, "2026-12-12T09:40")

    def test_bet365_is_preferred_and_another_book_fills_in(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 12, 10, 0, tzinfo=dt.timezone.utc)
        both = S.live_goals(self.book("Paddy Power", home=1.9) + self.book("Bet365", home=1.5), self.NAMES, now)
        self.assertAlmostEqual(both[("epl", "H", "A")][0], S.expected_goals(1.5, 4.5, 6.5, 1.8, 2.0)[0], places=6)
        only = S.live_goals(self.book("Paddy Power", home=1.9), self.NAMES, now)
        self.assertAlmostEqual(only[("epl", "H", "A")][0], S.expected_goals(1.9, 4.5, 6.5, 1.8, 2.0)[0], places=6)

    def test_live_goals_uses_same_team_resolver_as_the_runner(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 12, 10, 0, tzinfo=dt.timezone.utc)
        def resolver(league, name):
            self.assertEqual(league, "epl")
            return "H" if name == self.book()[0]["home_team"] else None
        self.assertEqual(S.live_goals(self.book(), self.NAMES, now, team_matcher=resolver), {})

    def test_no_goals_line_or_no_result_price_means_no_live_line(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 12, 10, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(S.live_goals([r for r in self.book() if r["market"] == "MATCH_ODDS"], self.NAMES, now), {})
        self.assertEqual(S.live_goals([r for r in self.book() if r["line"] != "2.5"], self.NAMES, now), {})
        self.assertEqual(S.live_goals(self.book(captured="2026-12-12T15:30:00Z"), self.NAMES, now.replace(hour=16)), {})   # in play


if __name__ == "__main__":
    unittest.main()
