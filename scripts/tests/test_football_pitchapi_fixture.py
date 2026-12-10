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

    def test_private_pc_sheet_supplies_kit_and_old_projection_keeps_name_evidence(self):
        from football_shots_extract import verified_roster
        body = {"event_id": 41, "lineup_status": "confirmed", "lineups": {
            "home": {"team_id": 10, "players": self.home}, "away": {"team_id": 20, "players": self.away}}}
        kit = {}
        sheets = verified_roster(41, 10, 20, body, kit=kit)
        game = {"id":"41", "kickoff":self.time, "home":"C1", "away":"C2",
                "sheet":{"C1":sheets["home"], "C2":sheets["away"]}, "kit":{"C1":kit["home"], "C2":kit["away"]}}
        proj = self.root/"identity/prop-name-evidence.json.gz"
        def save():
            proj.write_bytes(gzip.compress(json.dumps({"version":1, "names":[], "fixtures":[game]}).encode()))
        save()
        self.check_rule("confirmed", "fixture-name-shirt")
        game.pop("kit")
        save()
        self.check_rule("probable", "fixture-name")


    def test_rotating_source_sheet_cannot_keep_a_link_after_native_evidence_changes(self):
        self.native()
        self.check_rule("confirmed", "fixture-name-shirt")
        self.game["lineups"]["home"]["starters"] = []
        self.check_rule("confirmed", "fixture-name-shirt")
        self.home[0]["name"] = "Jamie Brooks"
        self.native()
        self.assertNotIn("p1", self.run_map())
        item = self.review["pitchapi-player/p1"]
        self.assertEqual((item["status"], item["reason"]), ("review", "shirt-only"))
        self.assertEqual(item["evidence"]["native_name"], "Jamie Brooks")


    def test_private_replay_reads_confirmed_sheets_for_fixtures_without_any_price_board(self):
        from fable_dataset import pitchapi_requests
        self.native()
        self.run_map()
        clubs = json.loads((self.root/"identity/clubs.json").read_bytes())
        self.assertEqual(pitchapi_requests(self.root, clubs, "2026-06-03"), {(self.time, "C1", "C2")})
        game = {"id": "41", "kickoff": self.time, "home": "C1", "away": "C2",
                "sheet": {"C1": [[101, "Álex García"]], "C2": [[102, "Sam West"]]},
                "kit": {"C1": [["Álex García", "F", 9]], "C2": [["Sam West", "D", 9]]}}
        proj = self.root/"identity/prop-name-evidence.json.gz"
        proj.write_bytes(gzip.compress(json.dumps({"version":1, "names":[], "fixtures":[],
                                                   "pitchapi_fixtures":[game]}).encode()))
        # The PC projection supplies the only native copy in this replay.
        (self.root/"match-evidence-v1/fixtures/41/current.json").unlink()
        (self.root/"identity/verified-lineups.json.gz").unlink()
        self.check_rule("confirmed", "fixture-name-shirt")


    def test_partial_golden_checkout_still_allows_the_existing_price_build(self):
        from fable_dataset import pitchapi_requests
        clubs = {"C1":{"ids":{"pitchapi":"t1"},"links":{"pitchapi":{"status":"probable"}}}}
        self.assertEqual(pitchapi_requests(self.root, clubs, "2026-06-03"), set())

    def test_currently_unverified_pc_fixture_supersedes_the_older_priced_sheet(self):
        from fable_dataset import split_native_fixtures
        row = {"id":"41", "home":"C1", "away":"C2", "kickoff":self.time, "sheet":None}
        board = dict(row, id="42", kickoff="2026-06-03T13:00:00Z")
        priced, extra = split_native_fixtures([row, board], {(board["kickoff"], "C1", "C2")})
        self.assertEqual(priced, [board])
        self.assertEqual(extra, {"41":row})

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
