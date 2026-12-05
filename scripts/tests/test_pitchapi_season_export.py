import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pitchapi_season_export as export


def player(pid, team, minutes=90):
    return dict(player=dict(id=pid, name="Player " + pid), team_id=team, stats=[
        dict(key="top_stats", stats={"Minutes played": dict(key="minutes_played", stat=dict(type="integer", value=minutes)),
                                     "Accurate passes": dict(key="accurate_passes", stat=dict(type="fractionWithPercentage", value=20, total=25)),
                                     "Rating": dict(key="rating_title", stat=dict(type="double", value=None))}),
        dict(key="attack", stats={"xG": dict(key="expected_goals", stat=dict(type="double", value=0.31))})])


class Answers:
    """Stands in for the HTTP session: fixed answers, counts every request."""
    def __init__(self, match_status="finished"):
        self.calls, self.params, self.headers, self.status, self.minutes = [], [], {}, match_status, 90
        self.match = dict(id="m1", time_utc="2026-12-04T19:30:00Z", date="2026-12-04", status=match_status,
                          home_team=dict(id="tH", name="Home"), away_team=dict(id="tA", name="Away"), score_home=2, score_away=1)

    def get(self, url, params=None, timeout=None):
        self.calls.append(url.rsplit("/v1", 1)[1])
        self.params.append(params)
        path = self.calls[-1]
        if path.endswith("/matches") and "/leagues/" in path:
            data = dict(season="2026/2027", matches=[self.match])
        elif path.endswith("/players"):
            data = [player(f"h{i}", "tH", self.minutes) for i in range(11)] + [player(f"a{i}", "tA", self.minutes) for i in range(11)]
        elif path.endswith("/events"):
            data = dict(match_id="m1", events=[dict(event_type="substitution", minute=61, minute_added=0, period="SecondHalf",
                                                    team_id="tH", player=dict(id="h3", name="Player h3"),
                                                    sub_in_player=dict(id="h12", name="Player h12"), is_penalty=False)])
        elif path.endswith("/shots"):
            data = dict(match_id="m1", periods=[dict(period="FirstHalf", shots=[dict(
                id="s1", player=dict(id="h9", name="Player h9"), team_id="tH", expected_goals=0.79, expected_goals_on_target=0.9,
                situation="Penalty", event_type="Goal", minute=28)])])
        else:
            side = lambda t: dict(formation="4-3-3", confirmed=True, lineup_type="standard",
                                  starters=[dict(player_id=f"{t}{i}", name=f"Player {t}{i}", position_id=i, shirt_number=str(i)) for i in range(11)], subs=[])
            data = dict(match_id="m1", home=side("h"), away=side("a"))
        return type("R", (), dict(status_code=200, headers={}, json=lambda self: dict(data=data)))()


class SeasonExportTests(unittest.TestCase):
    def run_once(self, http, folder, limit=50, now="2026-12-05T16:00:00+00:00"):
        feed = export.Feed("secret", limit, http=http, pause=lambda _: None)
        export.export_league(feed, "epl", Path(folder), now)
        return feed

    def saved(self, folder):
        with gzip.open(Path(folder) / "epl.json.gz", "rt", encoding="utf-8") as handle:
            return json.load(handle)

    def test_a_played_match_is_saved_once_and_never_requested_again(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            self.assertEqual(self.run_once(http, folder).used, 4)
            match = self.saved(folder)["matches"]["m1"]
            self.assertEqual((match["home"]["score"], match["away"]["score"], len(match["players"])), (2, 1, 22))
            self.assertEqual(match["players"][0]["s"], {"minutes_played": 90, "accurate_passes": [20, 25], "expected_goals": 0.31})
            self.assertEqual(match["shots"], [dict(p="h9", team="tH", xg=0.79, xgot=0.9, sit="Penalty", ev="Goal", min=28, own=False)])
            self.assertEqual(match["lineups"]["home"]["type"], "standard")
            before = (Path(folder) / "epl.json.gz").read_bytes()
            self.assertEqual(self.run_once(http, folder).used, 1)
            self.assertEqual((Path(folder) / "epl.json.gz").read_bytes(), before)

    def test_a_match_saved_without_minutes_keeps_its_substitutions_and_is_asked_again_while_recent(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.minutes = None
            self.assertEqual(self.run_once(http, folder).used, 5)
            match = self.saved(folder)["matches"]["m1"]
            self.assertNotIn("minutes_played", match["players"][0]["s"])
            self.assertEqual(match["events"], [dict(t="substitution", min=61, add=0, per="SecondHalf", team="tH", p="h3", on="h12")])
            http.minutes = 90
            self.assertEqual(self.run_once(http, folder).used, 4)
            match = self.saved(folder)["matches"]["m1"]
            self.assertEqual(match["players"][0]["s"]["minutes_played"], 90)
            self.assertEqual(len(match["events"]), 1)
            self.assertEqual(self.run_once(http, folder).used, 1)

    def test_an_old_match_without_minutes_is_not_asked_for_again_once_its_substitutions_are_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.minutes = None
            later = "2026-12-12T16:00:00+00:00"
            self.assertEqual(self.run_once(http, folder, now=later).used, 5)
            before = (Path(folder) / "epl.json.gz").read_bytes()
            self.assertEqual(self.run_once(http, folder, now=later).used, 1)
            self.assertEqual((Path(folder) / "epl.json.gz").read_bytes(), before)

    def test_an_earlier_season_is_asked_for_by_name_and_saved_in_its_own_file(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            feed = export.Feed("secret", 50, http=http, pause=lambda _: None)
            export.export_league(feed, "epl", Path(folder), "2026-12-05T16:00:00+00:00", season="2025/2026")
            self.assertEqual(http.params[0], {"status": "played", "season": "2025/2026"})
            self.assertTrue((Path(folder) / "epl-2025-2026.json.gz").exists())
            self.assertFalse((Path(folder) / "epl.json.gz").exists())
            self.run_once(http, folder)
            self.assertEqual(http.params[-4], {"status": "played"})

    def test_a_match_that_is_not_finished_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_once(Answers("live"), folder).used, 1)
            self.assertEqual(self.saved(folder)["matches"], {})

    def test_the_request_allowance_stops_the_run_and_keeps_what_was_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(export.Stop):
                self.run_once(Answers(), folder, limit=2)
            self.assertEqual(self.saved(folder)["matches"], {})

    def test_the_key_never_reaches_the_saved_file(self):
        with tempfile.TemporaryDirectory() as folder:
            self.run_once(Answers(), folder)
            self.assertNotIn(b"secret", gzip.decompress((Path(folder) / "epl.json.gz").read_bytes()))


if __name__ == "__main__":
    unittest.main()
