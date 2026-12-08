import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pitchapi_season_export as export
import pitchapi_store as STORE


def player(pid, team, minutes=90):
    return dict(player=dict(id=pid, name="Player " + pid), team_id=team, stats=[
        dict(key="top_stats", stats={"Minutes played": dict(key="minutes_played", stat=dict(type="integer", value=minutes)),
                                     "Accurate passes": dict(key="accurate_passes", stat=dict(type="fractionWithPercentage", value=20, total=25)),
                                     "Rating": dict(key="rating_title", stat=dict(type="double", value=None))}),
        dict(key="attack", stats={"xG": dict(key="expected_goals", stat=dict(type="double", value=0.31))})])


class Answers:
    """Stands in for the HTTP session: fixed answers, counts every request."""
    def __init__(self, match_status="finished"):
        self.calls, self.params, self.headers, self.status, self.minutes, self.no_data = [], [], {}, match_status, 90, False
        self.pen_minute, self.pen_added = 28, {}
        self.match = dict(id="m1", time_utc="2026-12-04T19:30:00Z", date="2026-12-04", status=match_status,
                          home_team=dict(id="tH", name="Home"), away_team=dict(id="tA", name="Away"), score_home=2, score_away=1)

    def get(self, url, params=None, timeout=None):
        self.calls.append(url.rsplit("/v1", 1)[1])
        self.params.append(params)
        path = self.calls[-1]
        if path.endswith("/matches") and "/leagues/" in path:
            data = dict(season="2026/2027", matches=[self.match])
        elif self.no_data:                  # the feed lists the match as played but has nothing on it
            return type("R", (), dict(status_code=404, headers={}, json=lambda self: {}))()
        elif path.endswith("/players"):
            data = [player(f"h{i}", "tH", self.minutes) for i in range(11)] + [player(f"a{i}", "tA", self.minutes) for i in range(11)]
        elif path.endswith("/events"):
            data = dict(match_id="m1", events=[dict(event_type="substitution", minute=61, minute_added=0, period="SecondHalf",
                                                    team_id="tH", player=dict(id="h3", name="Player h3"),
                                                    sub_in_player=dict(id="h12", name="Player h12"), is_penalty=False)])
        elif path.endswith("/shots"):
            data = dict(match_id="m1", periods=[dict(period="FirstHalf", shots=[dict(
                id="s1", player=dict(id="h9", name="Player h9"), team_id="tH", expected_goals=0.79, expected_goals_on_target=0.9,
                situation="Penalty", event_type="Goal", minute=self.pen_minute, **self.pen_added)])])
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
        return STORE.read(Path(folder) / "epl.json.gz") or {"matches": {}}

    def december(self, folder):
        return Path(folder) / "epl" / "2026-12.json.gz"

    def test_a_played_match_is_saved_once_and_never_requested_again(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            self.assertEqual(self.run_once(http, folder).used, 4)
            match = self.saved(folder)["matches"]["m1"]
            self.assertEqual((match["home"]["score"], match["away"]["score"], len(match["players"])), (2, 1, 22))
            self.assertEqual(match["players"][0]["s"], {"minutes_played": 90, "accurate_passes": [20, 25], "expected_goals": 0.31})
            self.assertEqual(match["shots"], [dict(p="h9", team="tH", xg=0.79, xgot=0.9, sit="Penalty", ev="Goal", min=28, own=False)])
            self.assertEqual(match["lineups"]["home"]["type"], "standard")
            self.assertFalse((Path(folder) / "epl.json.gz").exists())       # a month file, not one file for the season
            before = self.december(folder).read_bytes()
            self.assertEqual(self.run_once(http, folder).used, 1)
            self.assertEqual(self.december(folder).read_bytes(), before)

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
            before = self.december(folder).read_bytes()
            self.assertEqual(self.run_once(http, folder, now=later).used, 1)
            self.assertEqual(self.december(folder).read_bytes(), before)

    def test_an_earlier_season_is_asked_for_by_name_and_saved_in_its_own_file(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            feed = export.Feed("secret", 50, http=http, pause=lambda _: None)
            export.export_league(feed, "epl", Path(folder), "2026-12-05T16:00:00+00:00", season="2025/2026")
            self.assertEqual(http.params[0], {"status": "played", "season": "2025/2026"})
            self.assertTrue((Path(folder) / "epl-2025-2026" / "2026-12.json.gz").exists())
            self.assertFalse(STORE.exists(Path(folder) / "epl.json.gz"))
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
            self.assertNotIn(b"secret", gzip.decompress(self.december(folder).read_bytes()))

    def test_a_season_still_in_one_file_is_split_by_month_once_and_only_the_new_month_changes_after(self):
        with tempfile.TemporaryDirectory() as folder:
            old = {f"m_{n}": dict(id=f"m_{n}", date=date, time_utc=date + "T15:00:00Z", status="finished",
                                  home=dict(id="tH", name="Home", score=1), away=dict(id="tA", name="Away", score=0),
                                  players=[dict(id=f"p{i}", name="P", team="tH", s={"minutes_played": 90}) for i in range(22)],
                                  shots=[], lineups={side: dict(starters=[dict(id=i) for i in range(11)], subs=[]) for side in ("home", "away")})
                   for n, date in enumerate(("2026-10-03", "2026-11-07", "2026-11-08"))}
            single = Path(folder) / "epl.json.gz"
            with gzip.open(single, "wt", encoding="utf-8") as handle:
                json.dump(dict(league="epl", league_id="l_4WFCIZ", season=None, exported_at="2026-11-09T06:31:00+00:00", matches=old), handle)
            self.run_once(Answers(), folder)
            self.assertFalse(single.exists())
            self.assertEqual(sorted(file.name for file in (Path(folder) / "epl").iterdir()),
                             ["2026-10.json.gz", "2026-11.json.gz", "2026-12.json.gz"])
            saved = self.saved(folder)["matches"]
            self.assertEqual(sorted(saved), ["m1", "m_0", "m_1", "m_2"])
            self.assertEqual({key: saved[key] for key in old}, old)              # nothing about an old match changed
            earlier = {name: (Path(folder) / "epl" / name).read_bytes() for name in ("2026-10.json.gz", "2026-11.json.gz")}
            http = Answers()
            http.match = dict(http.match, id="m2", date="2026-12-06", time_utc="2026-12-06T14:00:00Z")
            self.run_once(http, folder, now="2026-12-07T06:31:00+00:00")
            self.assertEqual(sorted(self.saved(folder)["matches"]), ["m1", "m2", "m_0", "m_1", "m_2"])
            self.assertEqual({name: (Path(folder) / "epl" / name).read_bytes() for name in earlier}, earlier)


class AddedTimeTests(unittest.TestCase):
    """A penalty in added time keeps its added minutes (90+4 is saved as min 90, add 4)."""

    def run_once(self, http, folder, now="2026-12-05T16:00:00+00:00"):
        feed = export.Feed("secret", 50, http=http, pause=lambda _: None)
        export.export_league(feed, "epl", Path(folder), now)
        return feed

    def penalty(self, folder):
        return STORE.read(Path(folder) / "epl.json.gz")["matches"]["m1"]["shots"][0]

    def test_a_new_match_keeps_the_added_minutes_of_its_penalty(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.pen_minute, http.pen_added = 90, {"minute_added": 4}
            self.run_once(http, folder)
            self.assertEqual((self.penalty(folder)["min"], self.penalty(folder)["add"]), (90, 4))

    def test_a_shot_in_normal_time_carries_no_added_minutes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.run_once(Answers(), folder)
            self.assertNotIn("add", self.penalty(folder))

    def test_matches_saved_before_are_asked_once_for_the_added_minutes_of_a_penalty_at_45_or_90(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.pen_minute = 90
            self.run_once(http, folder)                                   # saved the old way: no added minutes
            self.assertNotIn("add", self.penalty(folder))
            http.pen_added = {"minute_added": 4}
            feed = export.Feed("secret", 50, http=http, pause=lambda _: None)
            self.assertEqual(export.backfill_added_time(feed, "epl", Path(folder), "2026-12-08T12:00:00+00:00"), 1)
            self.assertEqual(http.calls[-1], "/matches/m1/shots")
            self.assertEqual(self.penalty(folder)["add"], 4)
            before = len(http.calls)
            self.assertEqual(export.backfill_added_time(feed, "epl", Path(folder), "2026-12-08T12:00:00+00:00"), 0)
            self.assertEqual(len(http.calls), before)                     # never asked twice

    def test_the_daily_export_does_the_lookup_by_itself(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.pen_minute = 90
            self.run_once(http, folder)
            http.pen_added = {"minute_added": 7}
            export.run_export(export.Feed("secret", 50, http=http, pause=lambda _: None), ["epl"], Path(folder), "2026-12-08T12:00:00+00:00")
            self.assertEqual(self.penalty(folder)["add"], 7)

    def test_a_penalty_at_90_with_no_added_minutes_is_marked_so_it_is_not_asked_again(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.pen_minute = 90
            self.run_once(http, folder)
            feed = export.Feed("secret", 50, http=http, pause=lambda _: None)
            export.backfill_added_time(feed, "epl", Path(folder), "2026-12-08T12:00:00+00:00")
            self.assertEqual(self.penalty(folder)["add"], 0)
            self.assertEqual(STORE.read(Path(folder) / "epl.json.gz")["matches"]["m1"]["shots"][0]["min"], 90)


class FallingBehindTests(unittest.TestCase):
    """A finished league match older than 36 hours with no saved data makes the job fail loudly."""

    def run_all(self, http, folder, now, limit=50):
        feed = export.Feed("secret", limit, http=http, pause=lambda _: None)
        return export.run_export(feed, ["epl"], Path(folder), now)

    def test_a_match_the_feed_has_nothing_on_is_a_failure_after_36_hours_and_not_before(self):
        with tempfile.TemporaryDirectory() as folder:
            http = Answers()
            http.no_data = True                                               # kick-off 4 Dec 19:30
            self.assertIsNone(self.run_all(http, folder, "2026-12-06T07:00:00+00:00"))        # 35.5 hours
            problem = self.run_all(http, folder, "2026-12-06T08:00:00+00:00")                 # 36.5 hours
            self.assertEqual(problem, "PitchAPI season export: 1 finished match older than 36 hours has no saved data (epl 1).")

    def test_a_saved_match_is_never_a_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(self.run_all(Answers(), folder, "2026-12-20T08:00:00+00:00"))

    def test_a_refusal_by_the_feed_is_a_failure_but_this_runs_own_request_cap_is_not(self):
        class Refused(Answers):
            def get(self, url, params=None, timeout=None):
                return type("R", (), dict(status_code=401, headers={}, json=lambda self: {}))()
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_all(Refused(), folder, "2026-12-06T08:00:00+00:00"),
                             "PitchAPI season export stopped early: feed refused the request (HTTP 401).")
            self.assertIsNone(self.run_all(Answers(), folder, "2026-12-05T08:00:00+00:00", limit=2))


if __name__ == "__main__":
    unittest.main()
