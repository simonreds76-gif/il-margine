import copy
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from football_player_map import build
from hosted_match_store import save_observation
from test_football_player_map import Archive


class FixtureLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Archive(self.root)
        self.put = self.store.put
        self.time = "2026-06-01T19:00:00Z"
        self.put("identity/leagues.json", {"L": {"name": "Premier League", "country": "england"}})
        self.put("identity/clubs.json", {
            key: {"id": key, "name": name, "ids": {"feed": native}, "current_league": "L",
                  "spellings": [], "national": False} for key, name, native in
            (("C1", "North", 10), ("C2", "South", 20))})
        self.put("registry/state.json", {"squads": {}})
        self.put("registry/players.json", {"101": {"name": "Alex García"}, "102": {"name": "Sam West"}})
        self.put("data/goalscorer/pitchapi/crosswalk.json", {
            "epl": {"players": {}, "conflicts": [], "teams": {"t1": "North", "t2": "South"}}})
        self.p = {"id": "p1", "name": "Garcia Alex", "no": "9", "pos": 105}
        self.game = {"id": "game1", "date": "2026-06-01", "time_utc": self.time,
                     "home": {"id": "t1", "name": "North"}, "away": {"id": "t2", "name": "South"},
                     "lineups": {"home": {"confirmed": True, "starters": [self.p]},
                                "away": {"confirmed": True, "starters": [{"id": "p2", "name": "Sam West"}]}}}
        self.home = [{"name": "Álex García", "id": 101, "jersey_number": 9, "position": "F"}]
        self.away = [{"name": "Sam West", "id": 102, "jersey_number": 9, "position": "D"}]

    def native(self, *, key=41, kickoff=None, status="confirmed"):
        kickoff = kickoff or self.time
        ptr = {"fixture": {"id": key, "event_date": kickoff, "home_team_id": 10, "away_team_id": 20},
               "resources": {}, "lineup_stages": {}}
        body = {"event_id": key, "lineup_status": status, "lineups": {
            "home": {"team_id": 10, "players": self.home}, "away": {"team_id": 20, "players": self.away}}}
        save_observation(self.store, ptr, "lineups", body, kickoff, "match", status)

    def run_map(self, extra=None):
        path = self.root/"data/goalscorer/pitchapi/epl/2026-06.json.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(json.dumps({"matches": dict(g=self.game, **(extra or {}))}).encode()))
        build(self.root, "2026-06-03", pitchapi_root=self.root)
        data = json.loads((self.root/"identity/players.json").read_bytes())
        self.review = json.loads((self.root/"identity/review.json").read_bytes())
        return {r["ids"]["pitchapi"]:r for r in data.values() if "pitchapi" in r["ids"]}

    def check_rule(self, status, rule):
        row = self.run_map()["p1"]
        self.assertEqual(row["ids"]["feed"], 101)
        link = row["links"]["pitchapi"]
        self.assertEqual((link["status"], link["rule"]), (status, rule))
        self.assertEqual((link["fixture"], link["side"], link["kickoff"]), ("41", "home", self.time))

    def test_confirmation_uses_real_sheet_shirt_or_position(self):
        self.native()
        self.check_rule("confirmed", "fixture-name-shirt")
        self.p.pop("no")
        self.check_rule("confirmed", "fixture-name-position")
        self.p["pos"] = 999
        self.check_rule("probable", "fixture-name")

    def test_unique_shirt_requires_compatible_name_and_never_confirms_it(self):
        self.native()
        for name in ("García", "Garcia A.", "A. G.", "Alejandro García"):
            self.p["name"] = name
            self.check_rule("probable", "fixture-shirt-compatible-name")
        self.p["name"] = "Jamie Brooks"
        self.assertNotIn("p1", self.run_map())
        self.assertEqual(self.review["pitchapi-player/p1"]["reason"], "shirt-only")

    def test_wrong_kickoff_side_or_unconfirmed_sheet_cannot_supply_a_link(self):
        self.p.update(name="Álex García")
        self.native(kickoff="2026-06-01T21:00:00Z")
        self.assertNotIn("p1", self.run_map())
        self.game["time_utc"] = "2026-06-01T21:00:00Z"
        self.game["lineups"]["away"]["starters"] = [self.p]
        self.game["lineups"]["home"]["starters"] = [{"id":"other", "name":"Other"}]
        self.assertNotIn("p1", self.run_map())
        self.game["lineups"]["home"]["starters"] = [self.p]
        self.game["lineups"]["away"]["starters"] = [{"id":"other", "name":"Other"}]
        self.game["lineups"]["home"]["confirmed"] = False
        self.assertNotIn("p1", self.run_map())

    def test_duplicate_native_fixtures_or_two_players_with_the_name_are_held(self):
        self.native()
        self.native(key=42)
        self.assertNotIn("p1", self.run_map())
        self.native(key=42, kickoff="2026-06-02T12:00:00Z")
        self.home.append(dict(self.home[0], id=None, jersey_number=33))
        self.native()
        self.assertNotIn("p1", self.run_map())

    def test_nonunique_shirt_and_reverse_claim_do_not_link(self):
        self.p["name"] = "A García"
        self.home.append({"id": 103, "name":"Owen Hall", "jersey_number":9, "position":"M"})
        self.native()
        self.assertNotIn("p1", self.run_map())
        self.home.pop()
        self.native()
        self.game["lineups"]["home"]["starters"].append(dict(self.p, id="rival", name="Álex García"))
        self.assertNotIn("p1", self.run_map())

    def test_conflicting_targets_on_two_exact_fixtures_are_held(self):
        self.native()
        self.home[0]["id"] = 111
        self.native(key=42, kickoff="2026-06-02T12:00:00Z")
        other = dict(copy.deepcopy(self.game), id="g2", date="2026-06-02", time_utc="2026-06-02T12:00:00Z")
        self.assertNotIn("p1", self.run_map({"second": other}))
