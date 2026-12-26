import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_squad_registry as registry

LEAGUES = [
    {"id": 50, "name": "Liga Profesional", "country": "Argentina"},
    {"id": 7, "name": "Championship", "country": "England"},
    {"id": 1, "name": "Premier League", "country": "England"},
    {"id": 3, "name": "Serie A", "country": "Italy"},
    {"id": 40, "name": "Eredivisie", "country": "Netherlands"},
    {"id": 90, "name": "J1 League", "country": "Japan"},
    {"id": 2, "name": "Women's Super League", "country": "England", "is_women": True},
]


class Api:
    def __init__(self, remaining=5000):
        self.calls = []
        self.remaining = remaining

    def __call__(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        self.remaining -= 1
        if path == "/api/v2/leagues/":
            offset = (params or {}).get("offset", 0)
            page = LEAGUES[offset:offset + 4]
            return {"count": len(LEAGUES), "results": page}, self.remaining
        if path == "/api/v2/teams/":
            league = params["league_id"]
            return {"count": 2, "results": [{"id": league * 100 + 1, "name": f"Club {league}A"},
                                            {"id": league * 100 + 2, "name": f"Club {league}B"}]}, self.remaining
        if path.startswith("/api/v2/teams/") and path.endswith("/squad/"):
            team = int(path.split("/")[4])
            return {"players": [{"id": team * 10 + 1, "name": f"P{team}a", "position": "F", "date_of_birth": "2000-01-01"},
                                {"id": team * 10 + 2, "name": f"P{team}b", "position": "D"}]}, self.remaining
        if path == "/api/v2/events/":
            return dict(count=104, results=finals()), self.remaining
        if path == "/api/v2/worldcup/squads/900/":
            return {"players": [{"id": 777, "player_id": 1011, "name": "P101a", "status": "official", "team_id": 900},
                                {"id": 1012, "player_id": 5555, "name": "Keeper", "status": "official", "team_id": 900},
                                {"id": 888, "player_id": None, "name": "Unassigned", "team_id": 900},
                                {"id": 999, "name": "No player key", "team_id": 900}]}, self.remaining
        if path.startswith("/api/v2/worldcup/squads/"):
            team = int(path.split("/")[-2])
            return [dict(id=team, player_id=team+10000, team_id=team, status="official")], self.remaining
        return None, self.remaining


def finals():
    return [dict(id=i+1, league_id=27, season_id=188, status="finished",
                 home_team_id=900+i%48, away_team_id=900+(i+1)%48) for i in range(104)]


class NationalListing(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.now = "2026-12-20T00:00:00Z"
        self.state = self.out / "registry/state.json"
        registry.write(self.state, dict(leagues=[LEAGUES[1]], leagues_listed_at=self.now,
                       teams={"7": dict(listed_at=self.now, clubs=[])}, squads={},
                       worldcup=dict(ids=[80], listed_at="2026-12-01T00:00:00Z")))
        self.calls = []

    def api(self, path, params=None):
        self.calls.append((path, params))
        if path == "/api/v2/events/":
            start = (params or {}).get("offset", 0)
            data = finals()
            return dict(count=104, results=data[start:start+50]), 5000
        self.assertNotEqual(path, "/api/v2/worldcup/squads/")
        team = int(path.split("/")[-2])
        return [dict(id=1, player_id=team+100, team_id=team, status="official")], 5000

    def test_collects_unique_teams_across_actual_page_lengths(self):
        registry.crawl(self.api, self.out, self.now)
        self.assertEqual(registry.read(self.state, {})["worldcup"]["ids"], list(range(900, 948)))
        self.assertEqual(len(self.calls), 51)

    def test_budget_stop_cannot_publish_the_first_page_as_complete(self):
        registry.crawl(self.api, self.out, self.now, max_requests=1)
        current = registry.read(self.state, {})["worldcup"]
        self.assertEqual(current, dict(ids=[80], listed_at="2026-12-01T00:00:00Z"))

    def test_club_timestamp_must_not_suppress_national_squad(self):
        state = registry.read(self.state, {})
        state["squads"]["900"] = self.now
        registry.write(self.state, state)
        registry.crawl(self.api, self.out, self.now)
        self.assertTrue((self.out / "registry/worldcup/900.json").is_file())

    def test_failed_team_read_leaves_previous_snapshot_and_club_stamps_alone(self):
        def failed(path, params=None):
            if path.endswith("/901/"):
                return None, 5000
            return self.api(path, params)
        registry.crawl(failed, self.out, self.now)
        saved = registry.read(self.state, {})
        self.assertEqual(saved["worldcup"]["ids"], [80])
        self.assertEqual(saved["squads"], {})
        self.assertFalse((self.out / "registry/worldcup/900.json").exists())

    def test_invalid_finalist_does_not_block_other_competitions(self):
        state = registry.read(self.state, {})
        state["teams"] = {}
        registry.write(self.state, state)
        def damaged(path, params=None):
            if path == "/api/v2/teams/":
                return {"results": [{"id": 12, "name": "Club"}]}, 5000
            if path.endswith("/901/"):
                return [dict(team_id=900, player_id=5, status="official")], 5000
            if path.endswith("/squad/"):
                return [dict(id=6, name="Club player")], 5000
            return self.api(path, params)
        report = registry.crawl(damaged, self.out, self.now)
        self.assertIn("worldcup_held", report)
        self.assertTrue((self.out / "registry/squads/12.json").is_file())

    def test_never_drop_the_last_good_national_membership_on_budget_stop(self):
        state = registry.read(self.state, {})
        state["worldcup"]["ids"] = [80, 81] * 25
        registry.write(self.state, state)
        base = self.out / "registry"
        for t in [80, 81]:
            registry.write(base / f"worldcup/{t}.json", [dict(player_id=9, team_id=t, status="official")])
        registry.write(base / "players.json", {"9": {"national_team_id": 81}})
        registry.crawl(self.api, self.out, self.now, max_requests=1)
        self.assertEqual(registry.read(base / "players.json", {})["9"]["national_team_id"], 81)

    def test_partial_repeated_or_wrong_tournament_holds_previous_list(self):
        for mutation in [dict(id=2), dict(league_id=5), dict(season_id=888), dict(replaced_by=4),
                         dict(status="cancelled"), dict(home_team_id=7777)]:
            games = finals()
            games[0].update(mutation)
            def bad(path, params):
                return dict(count=104, results=games), 5000
            registry.crawl(bad, self.out, self.now)
            self.assertEqual(registry.read(self.state, {})["worldcup"]["ids"], [80])

    def test_roster_status_ambiguous_player_and_retired_team_are_excluded(self):
        base = self.out / "registry"
        for team in [900, 901, 9757]:
            registry.write(base / "worldcup" / f"{team}.json", [
                dict(id=1, player_id=team, team_id=team, status="official"),
                dict(id=2, player_id=2000, team_id=team, status="official"),
                dict(id=3, player_id=3000, team_id=team, status="dropped"),
                dict(id=4, player_id=4000, team_id=team, status="preliminary")])
        registry.build_master(base, dict(teams={}, worldcup=dict(ids=[900, 901])))
        self.assertEqual(set(registry.read(base / "players.json", {})), {"900", "901"})

    def test_ordinary_squad_file_cannot_assign_a_finals_call_up(self):
        from football_player_map import collect
        base = self.out / "registry"
        state = dict(teams={}, squads={"900":self.now}, worldcup=dict(ids=[900], season_id=188))
        registry.write(base / "state.json", state)
        registry.write(base / "squads/900.json", [dict(id=42, name="Ordinary listing")])
        registry.write(base / "worldcup/900.json", [
            dict(id=42, player_id=52, team_id=900, status="official", name="Finalist")])
        registry.build_master(base, state)
        clubs = {"IMC-00001":dict(id="IMC-00001", national=True, ids=dict(feed=900))}
        profiles, events, _, _ = collect(self.out, clubs, {}, "2026-12-20", {}, False)
        self.assertEqual(profiles[52]["national_team"], "IMC-00001")
        self.assertNotIn(42, profiles)
        self.assertFalse(events)


class Order(unittest.TestCase):
    def test_top_five_first_then_europe_then_south_america_then_the_rest_and_no_womens_leagues(self):
        ordered = [l["id"] for l in registry.ordered_leagues(LEAGUES)]
        self.assertEqual(ordered, [1, 3, 7, 40, 50, 90])


class Crawl(unittest.TestCase):
    def test_a_first_run_lists_leagues_clubs_and_squads_and_writes_the_master_file(self):
        api = Api()
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            report = registry.crawl(api, out, now="2026-12-06T23:00:00Z", max_requests=100, reserve=10)
            players = json.loads((out / "registry" / "players.json").read_text())
            teams = json.loads((out / "registry" / "teams.json").read_text())
            self.assertEqual(report["stopped"], None)
            self.assertEqual(len(teams), 60)  # 6 leagues x 2 clubs + 48 national teams
            self.assertEqual(players["1011"]["name"], "P101a")
            self.assertEqual(players["1011"]["team_id"], 101)  # his club, kept when he is also in a World Cup squad
            self.assertEqual(players["1011"]["national_team_id"], 900)
            self.assertEqual(players["5555"]["national_team_id"], 900)
            self.assertNotIn("national_team_id", players["1012"])
            self.assertFalse({"777", "888", "999"}.intersection(players))
            self.assertEqual(players["1011"]["position"], "F")
            self.assertEqual(teams["101"]["league_id"], 1)
            first_squads = [p for p, _ in api.calls if p.endswith("/squad/")][:2]
            self.assertEqual(first_squads, ["/api/v2/teams/101/squad/", "/api/v2/teams/102/squad/"])

    def test_a_run_stops_at_its_limit_and_the_next_run_carries_on(self):
        api = Api()
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            first = registry.crawl(api, out, now="2026-12-06T23:00:00Z", max_requests=6, reserve=10)
            self.assertEqual(first["stopped"], "request limit")
            done = len(json.loads((out / "registry" / "state.json").read_text())["squads"])
            second = registry.crawl(api, out, now="2026-12-07T23:00:00Z", max_requests=100, reserve=10)
            self.assertEqual(second["stopped"], None)
            self.assertGreater(len(json.loads((out / "registry" / "state.json").read_text())["squads"]), done)

    def test_it_stops_before_the_shared_allowance_reaches_the_reserve(self):
        api = Api(remaining=8)
        with tempfile.TemporaryDirectory() as folder:
            report = registry.crawl(api, Path(folder), now="2026-12-06T23:00:00Z", max_requests=100, reserve=5)
        self.assertEqual(report["stopped"], "provider reserve")
        self.assertLessEqual(len(api.calls), 4)

    def test_a_club_in_our_saved_matches_is_added_when_no_list_has_it(self):
        """The feed cuts its club lists at 200, so four clubs of this season's European cups were in none of them."""
        def fixture(number, league, home, away):
            return {"fixture": {"id": number, "league_id": league, "home_team_id": home[0], "home_team": home[1],
                                "away_team_id": away[0], "away_team": away[1]}}
        with tempfile.TemporaryDirectory() as folder:
            out, api = Path(folder), Api()
            queue = out / "match-evidence-v1" / "queue.json"
            registry.write(queue, {"1": fixture(1, 7, (701, "Listed"), (406, "Celje")),
                                   "2": fixture(2, 2, (55, "Women"), (56, "Women B")),
                                   "3": {"fixture": None}, "4": fixture(4, 7, (None, "No id"), (True, "Bad id"))})
            registry.crawl(api, out, now="2026-12-06T23:00:00Z", max_requests=100, reserve=10)
            teams = json.loads((out / "registry" / "teams.json").read_text())
            self.assertEqual(teams["406"], {"name": "Celje", "league_id": 7})
            self.assertEqual(teams["701"]["name"], "Club 7A")
            self.assertFalse({"55", "56"} & set(teams))
            self.assertTrue((out / "registry" / "squads" / "406.json").is_file())
            queue.unlink()      # the match leaves the queue after a while; the club stays
            registry.crawl(api, out, now="2026-12-14T23:00:00Z", max_requests=100, reserve=10)
            self.assertIn("406", json.loads((out / "registry" / "teams.json").read_text()))
            self.assertEqual(sum(path.endswith("/406/squad/") for path, _ in api.calls), 2)

    def test_squads_are_refreshed_after_a_week_not_before(self):
        api = Api()
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            registry.crawl(api, out, now="2026-12-06T23:00:00Z", max_requests=100, reserve=10)
            api.calls.clear()
            registry.crawl(api, out, now="2026-12-08T23:00:00Z", max_requests=100, reserve=10)
            self.assertEqual([p for p, _ in api.calls if p.endswith("/squad/")], [])
            registry.crawl(api, out, now="2026-12-14T23:00:00Z", max_requests=100, reserve=10)
            self.assertEqual(len([p for p, _ in api.calls if p.endswith("/squad/")]), 12)
            self.assertIn("/api/v2/worldcup/squads/900/", [p for p, _ in api.calls])


if __name__ == "__main__":
    unittest.main()
