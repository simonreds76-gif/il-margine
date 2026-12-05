import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pitchapi_player_logs import (  # noqa: E402
    COLUMNS,
    build_crosswalk,
    club_names,
    convert,
    held_matches,
    pair_players,
    player_lines,
)


def shot(player, team, xg, ev="Miss", sit="RegularPlay", own=False):
    return {"p": player, "team": team, "xg": xg, "xgot": 0, "sit": sit, "ev": ev, "min": 10, "own": own}


def line(pid, name, team, minutes, **stats):
    return {"id": pid, "name": name, "team": team, "s": dict(minutes_played=minutes, **stats)}


def match(mid="m1", date="2026-09-12", home=("tH", "Home Town"), away=("tA", "Away United"), players=(), shots=(),
          home_xi=(), away_xi=()):
    def side(xi):
        return {"formation": "4-3-3", "confirmed": True, "type": "standard",
                "starters": [{"id": pid, "name": pid, "pos": pos, "no": "1"} for pid, pos in xi], "subs": []}
    return {"id": mid, "date": date, "time_utc": date + "T14:00:00Z", "status": "finished",
            "home": {"id": home[0], "name": home[1], "score": 1}, "away": {"id": away[0], "name": away[1], "score": 0},
            "players": list(players), "shots": list(shots), "lineups": {"home": side(home_xi), "away": side(away_xi)}}


def old(team, opponent, date, pid, name, position="FW", minutes=90, goals=0, shots=0, is_home=1):
    return {"season": "2026-2027", "competition": "Test League", "match_date": date, "team": team,
            "opponent": opponent, "is_home": str(is_home), "player_id": pid, "player_name": name,
            "position": position, "minutes": str(minutes), "goals": str(goals), "shots": str(shots)}


class PlayerLines(unittest.TestCase):
    def test_penalties_and_non_penalty_xg_come_from_the_players_own_shots(self):
        game = match(players=[line("p1", "Ann Striker", "tH", 95, goals=1, total_shots=3, assists=1, expected_assists=0.2)],
                     shots=[shot("p1", "tH", 0.79, ev="Goal", sit="Penalty"), shot("p1", "tH", 0.25), shot("p1", "tH", 0.05),
                            shot("p9", "tA", 0.4)], home_xi=[("p1", 105)])
        row = player_lines(game)[0]
        self.assertEqual((row["minutes"], row["goals"], row["shots"], row["assists"]), (90, 1, 3, 1))
        self.assertEqual((row["penalties_attempted"], row["penalties_scored"]), (1, 1))
        self.assertAlmostEqual(row["xg"], 1.09)
        self.assertAlmostEqual(row["npxg"], 0.30)
        self.assertEqual((row["big_chances"], row["big_chance_goals"], row["big_chance_misses"]), (1, 0, 1))
        self.assertAlmostEqual(row["big_chance_xg"], 0.25)
        self.assertAlmostEqual(row["team_xg"], 1.09)
        self.assertAlmostEqual(row["team_xga"], 0.4)
        self.assertTrue(row["started"])

    def test_an_own_goal_is_nobodys_shot_and_nobodys_expected_goals(self):
        game = match(players=[line("p1", "Ann Striker", "tH", 90, goals=0), line("p2", "Bo Back", "tA", 90, goals=0)],
                     shots=[shot("p2", "tH", 0, ev="Goal", own=True), shot("p1", "tH", 0.1)])
        rows = {row["pitch_id"]: row for row in player_lines(game)}
        self.assertEqual(rows["p2"]["xg"], 0)
        self.assertAlmostEqual(rows["p1"]["team_xg"], 0.1)
        self.assertEqual(rows["p2"]["team_xga"], rows["p1"]["team_xg"])

    def test_a_player_who_never_came_on_has_no_row(self):
        game = match(players=[line("p1", "Ann Striker", "tH", 90), {"id": "p3", "name": "Cy Bench", "team": "tH", "s": {}}])
        self.assertEqual([row["pitch_id"] for row in player_lines(game)], ["p1"])

    def test_minutes_come_from_the_substitutions_when_the_stat_lines_have_none(self):
        bare = lambda pid, team: {"id": pid, "name": pid, "team": team, "s": {"goals": 0}}
        game = match(players=[bare("p1", "tH"), bare("p2", "tH"), bare("p3", "tH"), bare("p4", "tH"), bare("p5", "tH"),
                              {"id": "p6", "name": "p6", "team": "tH", "s": {}}],
                     home_xi=[("p1", 105), ("p2", 87), ("p5", 34)])
        game["events"] = [{"t": "substitution", "min": 61, "add": 0, "p": "p2", "on": "p3", "team": "tH"},
                          {"t": "substitution", "min": 90, "add": 4, "p": "p1", "on": "p4", "team": "tH"},
                          {"t": "yellowcard", "min": 70, "add": 0, "p": "p5", "on": None, "team": "tH"},
                          {"t": "redcard", "min": 80, "add": 0, "p": "p5", "on": None, "team": "tH"}]
        self.assertEqual(held_matches({"matches": {"m1": game}}), [])
        rows = {row["pitch_id"]: (row["minutes"], row["started"]) for row in player_lines(game)}
        self.assertEqual(rows, {"p1": (90, True), "p2": (61, True), "p3": (29, False), "p4": (1, False), "p5": (80, True)})

    def test_a_match_whose_stat_lines_carry_no_minutes_is_held_not_guessed(self):
        game = match(players=[{"id": "p1", "name": "Ann Striker", "team": "tH", "s": {"goals": 1, "total_shots": 2}}])
        self.assertEqual(held_matches({"matches": {"m1": game}}), ["m1"])
        self.assertEqual(held_matches({"matches": {"m1": match(players=[line("p1", "Ann", "tH", 90)])}}), [])


class Crosswalk(unittest.TestCase):
    def setUp(self):
        self.export = {"matches": {
            "m1": match("m1", "2026-09-12", players=[line("p1", "Ann Striker", "tH", 90, goals=1, total_shots=2),
                                                     line("p2", "B. Winger", "tH", 60, total_shots=1),
                                                     line("p7", "Zed Other", "tA", 90)],
                        home_xi=[("p1", 105), ("p2", 87)], away_xi=[("p7", 34)]),
            "m2": match("m2", "2026-09-19", home=("tA", "Away United"), away=("tH", "Home Town"),
                        players=[line("p1", "Ann Striker", "tH", 90, total_shots=4), line("p2", "B. Winger", "tH", 30),
                                 line("p7", "Zed Other", "tA", 90)],
                        home_xi=[("p7", 34)], away_xi=[("p1", 105)]),
        }}
        self.old = [
            old("Hometown FC", "Away Utd", "2026-09-12", "11", "Ann Striker", "FW", 90, 1, 2),
            old("Hometown FC", "Away Utd", "2026-09-12", "12", "Bernardo Winger", "AML", 61, 0, 1),
            old("Away Utd", "Hometown FC", "2026-09-12", "17", "Zed Other", "DC", 90, is_home=0),
            old("Hometown FC", "Away Utd", "2026-09-20", "11", "Ann Striker", "FW", 90, 0, 4, is_home=0),
            old("Hometown FC", "Away Utd", "2026-09-20", "12", "Bernardo Winger", "Sub", 29, is_home=0),
            old("Away Utd", "Hometown FC", "2026-09-20", "17", "Zed Other", "DC", 90),
        ]

    def test_clubs_are_recognised_by_their_fixture_list_whatever_the_spelling(self):
        self.assertEqual(club_names(self.export, self.old), {"tH": "Hometown FC", "tA": "Away Utd"})

    def test_clubs_with_the_same_dates_and_venues_are_told_apart_by_their_opponents(self):
        def game(mid, day, home, away):
            return match(mid, day, home=(home, home.upper()), away=(away, away.upper()))
        export = {"matches": {"a": game("a", "2026-09-12", "t1", "t2"), "b": game("b", "2026-09-12", "t3", "t4"),
                              "c": game("c", "2026-09-19", "t2", "t3"), "d": game("d", "2026-09-19", "t4", "t1"),
                              "e": game("e", "2026-09-26", "t1", "t3"), "f": game("f", "2026-09-26", "t2", "t4")}}
        rows = []
        for day, home, away in [("2026-09-12", "One", "Two"), ("2026-09-12", "Three", "Four"), ("2026-09-19", "Two", "Three"),
                                ("2026-09-19", "Four", "One"), ("2026-09-26", "One", "Three"), ("2026-09-26", "Two", "Four")]:
            rows += [old(home, away, day, "1", "x"), old(away, home, day, "2", "y", is_home=0)]
        self.assertEqual(club_names(export, rows), {"t1": "One", "t2": "Two", "t3": "Three", "t4": "Four"})

    def test_players_pair_by_name_first_and_by_what_they_did_when_the_name_differs(self):
        lines = [row for row in player_lines(self.export["matches"]["m1"]) if row["team_id"] == "tH"]
        pairs = pair_players([row for row in self.old if row["team"] == "Hometown FC" and row["match_date"] == "2026-09-12"], lines)
        self.assertEqual(sorted((o["player_id"], l["pitch_id"], how) for o, l, how in pairs),
                         [("11", "p1", "name"), ("12", "p2", "name")])

    def test_crosswalk_maps_clubs_players_and_positions(self):
        walk = build_crosswalk(self.export, self.old)
        self.assertEqual(walk["players"]["p1"], {"id": "11", "name": "Ann Striker"})
        self.assertEqual(walk["players"]["p2"], {"id": "12", "name": "Bernardo Winger"})
        self.assertEqual(walk["positions"], {"105": "FW", "87": "AML", "34": "DC"})
        self.assertEqual(walk["conflicts"], [])

    def test_a_player_who_points_at_two_old_ids_is_left_unmapped_and_listed(self):
        self.old[3]["player_id"] = "99"
        walk = build_crosswalk(self.export, self.old)
        self.assertNotIn("p1", walk["players"])
        self.assertEqual([c["pitch_id"] for c in walk["conflicts"]], ["p1"])

    def test_a_player_absent_from_the_overlap_takes_his_id_from_earlier_seasons_by_exact_name(self):
        self.export["matches"]["m3"] = match("m3", "2026-11-07", players=[
            line("p5", "Néw Signing", "tH", 90), line("p6", "Common Name", "tH", 90), line("p8", "Ann Striker", "tA", 90)])
        history = [old("Elsewhere", "Nowhere", "2025-10-01", "55", "New Signing"),
                   old("Elsewhere", "Nowhere", "2025-10-01", "61", "Common Name"),
                   old("Hometown FC", "Nowhere", "2026-03-01", "62", "Common Name"),
                   old("Hometown FC", "Away Utd", "2025-10-01", "11", "Ann Striker")]
        walk = build_crosswalk(self.export, self.old, history)
        self.assertEqual(walk["players"]["p5"], {"id": "55", "name": "New Signing"})
        self.assertEqual(walk["players"]["p6"], {"id": "62", "name": "Common Name"})
        self.assertNotIn("p8", walk["players"])  # id 11 already belongs to p1
        self.assertEqual(walk["from_earlier_seasons"], ["p5", "p6"])

    def test_a_shared_name_with_no_club_to_separate_it_stays_unmapped(self):
        self.export["matches"]["m3"] = match("m3", "2026-11-07", players=[line("p6", "Common Name", "tH", 90)])
        history = [old("Elsewhere", "Nowhere", "2025-10-01", "61", "Common Name"),
                   old("Other Place", "Nowhere", "2026-03-01", "62", "Common Name")]
        self.assertNotIn("p6", build_crosswalk(self.export, self.old, history)["players"])


class Convert(unittest.TestCase):
    def test_rows_take_the_old_spellings_and_ids_and_new_players_get_a_marked_id(self):
        export = {"matches": {"m3": match("m3", "2026-11-07", players=[
            line("p1", "Ann Striker", "tH", 90, goals=1, total_shots=1), line("p2", "B. Winger", "tH", 20),
            line("p5", "New Signing", "tH", 70), line("p7", "Zed Other", "tA", 90)],
            shots=[shot("p1", "tH", 0.5, ev="Goal")], home_xi=[("p1", 105), ("p5", 87)], away_xi=[("p7", 34)])}}
        walk = {"teams": {"tH": "Hometown FC", "tA": "Away Utd"},
                "players": {"p1": {"id": "11", "name": "Ann Striker"}, "p2": {"id": "12", "name": "Bernardo Winger"},
                            "p7": {"id": "17", "name": "Zed Other"}},
                "positions": {"105": "FW", "87": "AML", "34": "DC"}}
        rows = convert(export, walk, "2026-2027", "Test League")
        self.assertEqual(list(rows[0]), COLUMNS)
        by = {row["player_id"]: row for row in rows}
        self.assertEqual(set(by), {"11", "12", "17", "pitchapi:p5"})
        ann = by["11"]
        self.assertEqual((ann["team"], ann["opponent"], ann["is_home"], ann["position"], ann["match_date"]),
                         ("Hometown FC", "Away Utd", 1, "FW", "2026-11-07"))
        self.assertEqual((ann["goals"], ann["shots"], ann["xg"], ann["team_xg"], ann["team_xga"]), (1, 1, 0.5, 0.5, 0.0))
        self.assertEqual((ann["started"], ann["shots_on_target"]), ("", ""))
        self.assertEqual(by["12"]["position"], "Sub")
        self.assertEqual((by["pitchapi:p5"]["player_name"], by["pitchapi:p5"]["position"]), ("New Signing", "AML"))
        self.assertEqual(by["17"]["is_home"], 0)

    def test_a_match_with_an_unknown_club_or_missing_minutes_is_left_out(self):
        export = {"matches": {
            "m4": match("m4", "2026-11-07", home=("tX", "Mystery"), players=[line("p1", "Ann", "tX", 90)]),
            "m5": match("m5", "2026-11-08", players=[{"id": "p1", "name": "Ann", "team": "tH", "s": {"goals": 1}}])}}
        walk = {"teams": {"tH": "Hometown FC", "tA": "Away Utd"}, "players": {}, "positions": {}}
        self.assertEqual(convert(export, walk, "2026-2027", "Test League"), [])


if __name__ == "__main__":
    unittest.main()
