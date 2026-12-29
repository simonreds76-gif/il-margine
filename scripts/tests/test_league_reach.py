"""No network. The one-off look at more leagues: what counts as covered, and that one refusal never hides the rest."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import league_reach as reach


class Spread(unittest.TestCase):
    def test_first_middle_last_and_short_lists(self):
        self.assertEqual(reach.spread(list(range(9)), 3), [0, 4, 8])
        self.assertEqual(reach.spread([1, 2], 3), [1, 2])


class Stats(unittest.TestCase):
    def docs(self, **change):
        player = dict(minutes_played=90, total_shots=1, shots_on_target=0, fouls=1, was_fouled=0, total_tackle=2, saves=0, yellow_card=0)
        player.update(change)
        eleven = [dict(id=i, position="D") for i in range(11)]
        return {"player-stats": dict(player_stats=[player] * 22),
                "lineups": dict(lineup_status="confirmed", lineups=dict(home=dict(players=eleven, formation="4-4-2"), away=dict(players=eleven, formation="4-3-3")))}

    def test_full_match(self):
        self.assertEqual(reach.stats_of(self.docs()), {"players": 22, "missing": [], "official_teams": True, "formation": True})

    def test_missing_field_is_named_and_an_empty_answer_is_no_stats(self):
        self.assertEqual(reach.stats_of(self.docs(was_fouled=None))["missing"], ["fouls won"])
        self.assertEqual(reach.stats_of({"player-stats": None, "lineups": None})["players"], 0)

    def test_players_who_did_not_play_do_not_count(self):
        self.assertEqual(reach.stats_of(self.docs(minutes_played=0))["players"], 0)


class Odds(unittest.TestCase):
    def test_other_tournament_under_the_id_is_refused(self):
        rows = [dict(fixtureId="a", tournamentId=18, tournamentName="Championship", statusId=2, startTime="2026-12-20T15:00:00Z")]
        self.assertEqual(len(reach.played(rows, 18, "championship")), 1)
        self.assertEqual(reach.played([dict(rows[0], tournamentName="Eliteserien")], 18, "championship"), [])
        self.assertEqual(reach.played([dict(rows[0], statusId=1)], 18, "championship"), [])

    def test_kinds_only_count_with_a_price_before_kickoff(self):
        # The provider's own words: the whole match is "result" for shots and fouls, and "fulltime" for goalscorers.
        look = {"players-shots (result)": {"players": 20, "first_active_hours_before": 30.5}, "players-tackles (result)": {"players": 3, "first_active_hours_before": None},
                "players-shots (p1)": {"players": 9, "first_active_hours_before": 9.0}, "players-anytimegoalscorer (fulltime)": {"players": 50, "first_active_hours_before": 72.5}}
        self.assertEqual(reach.kinds(look), {"players-shots": [20, 30.5], "players-anytimegoalscorer": [50, 72.5]})


class Grosvenor(unittest.TestCase):
    def test_counts_matches_with_player_overs(self):
        feed = mock.Mock(KIND={})
        feed.get.side_effect = lambda path: {"events": [{"event": {"id": 1, "homeName": "A", "awayName": "B", "start": "x"}}, {"event": {"id": 2, "homeName": "C", "awayName": "D", "start": "x"}}]} if "listView" in path else {"id": path}
        feed.overs.side_effect = lambda doc: {("shots", .5, "P"): 2.0, ("fouls_committed", .5, "P"): 1.5} if "/1" in doc["id"] else {}
        self.assertEqual(reach.grosvenor(feed, "england/the_championship"), {"listed": 2, "asked": 2, "with": {"fouls_committed": 1, "shots": 1}})


class Safe(unittest.TestCase):
    def test_one_failure_is_reported_by_type_only(self):
        def broken():
            raise RuntimeError("https://secret.example/key=abc")
        out = reach.safe(broken)
        self.assertEqual(out, {"failed": "RuntimeError"})
        self.assertNotIn("secret", json.dumps(out))


class Workflow(unittest.TestCase):
    def test_by_hand_read_only_and_feed_blocked_first(self):
        text = (Path(__file__).resolve().parents[2] / ".github/workflows/league-reach.yml").read_text(encoding="utf-8")
        for word in ("schedule:", "workflow_run:", "contents: write", "git push"):
            self.assertNotIn(word, text)
        self.assertTrue(text.split("    steps:\n", 1)[1].startswith("      - name: Block retired football feed on this runner"))
        self.assertIn("group: oddspapi-backfill", text)


if __name__ == "__main__":
    unittest.main()
