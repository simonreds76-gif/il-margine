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
        if path == "/api/v2/worldcup/squads/":
            return [{"team_id": 900, "team": "Italy"}], self.remaining
        if path == "/api/v2/worldcup/squads/900/":
            return {"players": [{"id": 777, "player_id": 1011, "name": "P101a"},
                                {"id": 1012, "player_id": 5555, "name": "Keeper"},
                                {"id": 888, "player_id": None, "name": "Unassigned"},
                                {"id": 999, "name": "No player key"}]}, self.remaining
        return None, self.remaining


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
            self.assertEqual(len(teams), 13)  # 6 leagues x 2 clubs + the national team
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
