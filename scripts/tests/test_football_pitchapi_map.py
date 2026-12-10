import copy
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import football_pitchapi_map as pitch


class PitchMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gold = Path(self.tmp.name)
        self.base = self.gold / "data/goalscorer/pitchapi"
        self.base.mkdir(parents=True)
        self.cross = {"epl": {"players": {"p_a": {"id": "91", "name": "Alex Jones"}},
                              "teams": {"t_h": "North", "t_a": "South"}, "conflicts": []}}
        self.leagues = {"L1": {"name": "Premier League", "country": "england"},
                        "L2": {"name": "Premier League", "country": "elsewhere"}}
        self.clubs = {k: {"id": k, "ids":{"feed": i}, "name": n, "national": False,
                          "current_league": league, "spellings":[]}
                      for k,i,n,league in [("C1",10,"North","L1"),("C2",20,"South","L1"),("C3",30,"North","L2")]}
        self.people = {k: {"id": k, "ids":{"feed":i}, "name":n, "status":"confirmed", "spellings":[],
                           "clubs":[{"club":c,"from":"2026-01-01","to":None,"status":"confirmed"}]}
                       for k,i,n,c in [("P1",101,"Álex Jones","C1"),("P2",102,"Sam West","C2")]}
        self.review = {}
        self.sheets = {"10":["2026-06-01",{"home":[10,[[101,"Álex Jones","FW"]]],
                                             "away":[20,[[102,"Sam West","MF"]]]}]}
        self.game = {"date":"2026-06-01", "home":{"id":"t_h","name":"North"}, "away":{"id":"t_a","name":"South"},
                     "lineups":{"home":{"confirmed":True,"starters":[{"id":"p_a","name":"Alex Jones"}],"subs":[]},
                               "away":{"confirmed":True,"starters":[{"id":"p_b","name":"Sam West"}],"subs":[]}},
                     "players":[]}

    def write(self):
        (self.base / "crosswalk.json").write_text(json.dumps(self.cross))
        folder = self.base / "epl"
        folder.mkdir(exist_ok=True)
        (folder / "2026-06.json.gz").write_bytes(gzip.compress(json.dumps({"matches":{"m":self.game}}).encode()))

    def run_map(self):
        self.write()
        return pitch.enrich(self.gold, self.people, self.clubs, self.leagues, self.review, self.sheets, "2026-06-02")

    def test_cross_league_log_collision_is_quarantined_and_prior_automatic_bridge_is_withdrawn(self):
        self.run_map()
        self.assertEqual(self.people["P1"]["ids"]["logs"], "91")
        self.cross["ligue-1"] = {"players":{"p_b":{"id":"91","name":"Sam West"}}, "teams":{}, "conflicts":[]}
        self.run_map()
        self.assertTrue(all("logs" not in r["ids"] for r in self.people.values()))
        item = self.review["pitchapi-old-log-collision/91"]
        self.assertEqual(item["status"], "review")
        self.assertEqual(item["claimants"], ["p_a","p_b"])
        self.assertEqual(self.people["P1"]["ids"]["pitchapi"], "p_a")
        self.assertEqual(self.people["P2"]["ids"]["pitchapi"], "p_b")
        before = copy.deepcopy((self.people,self.clubs,self.review))
        self.run_map()
        self.assertEqual(before,(self.people,self.clubs,self.review))

    def test_repeated_pair_across_leagues_is_one_link_and_names_alone_never_confirm_it(self):
        self.cross["ligue-1"] = {"players":{"p_a":{"id":"91","name":"Alex Jones"}}, "teams":{}, "conflicts":[]}
        self.run_map()
        first = self.people["P1"]
        self.assertEqual(first["ids"], {"feed":101,"pitchapi":"p_a","logs":"91"})
        self.assertEqual({first["links"][s]["status"] for s in ("pitchapi","logs")}, {"probable"})
        self.assertEqual(self.clubs["C1"]["ids"]["pitchapi"], "t_h")
        self.assertNotIn("pitchapi", self.clubs["C3"]["ids"])
        alias = next(r for r in first["spellings"] if r["source"] == "pitchapi")
        self.assertEqual((alias["first_seen"],alias["last_seen"],alias["text"]), ("2026-06-01","2026-06-01","Alex Jones"))
        self.run_map()
        self.assertEqual(first["links"]["pitchapi"]["status"], "probable")

    def test_clean_existing_log_bridge_can_match_without_a_sheet_and_preserves_manual_link(self):
        self.people["P1"]["ids"]["logs"] = "91"
        self.people["P1"]["links"] = {"logs":{"status":"confirmed","automatic":False,"rule":"admin"}}
        self.game["lineups"]["home"]["starters"] = []
        self.run_map()
        self.assertEqual(self.people["P1"]["links"]["logs"]["rule"], "admin")
        self.assertEqual(self.people["P1"]["links"]["pitchapi"]["status"], "confirmed")

    def test_ambiguity_disputed_spell_and_expired_membership_never_supply_a_name_only_link(self):
        self.sheets = {}
        self.people["P3"] = copy.deepcopy(self.people["P1"])
        self.people["P3"].update(id="P3",ids={"feed":103})
        self.people["P2"]["clubs"][0]["to"] = "2026-05-31"
        self.run_map()
        self.assertTrue(all("pitchapi" not in row["ids"] for row in self.people.values()))
        self.assertEqual(len(self.review["pitchapi-player/p_a"]["candidates"]), 2)
        self.people.pop("P3")
        self.people["P1"]["clubs"][0]["status"]="review"
        self.run_map()
        self.assertNotIn("pitchapi", self.people["P1"]["ids"])

    def test_a_held_sheet_cannot_supply_a_surname_link_and_equal_surnames_are_held(self):
        self.game["lineups"]["home"]["starters"][0]["name"] = "A. Jones"
        self.cross["epl"]["players"] = {}
        self.review["bad-sheet/10"]={"kind":"bad-sheet","active_failure":True,"status":"review"}
        self.run_map()
        self.assertNotIn("pitchapi", self.people["P1"]["ids"])
        self.review["bad-sheet/10"]["active_failure"]=False
        self.run_map()
        self.assertEqual(self.people["P1"]["ids"]["pitchapi"],"p_a")
        self.people["P3"]=copy.deepcopy(self.people["P1"])
        self.people["P3"].update(id="P3",name="Owen Jones",ids={"feed":103},links={},spellings=[])
        self.sheets["10"][1]["home"][1].append([103,"Owen Jones","MF"])
        self.run_map()
        self.assertNotIn("pitchapi",self.people["P1"]["ids"])
        self.assertEqual(self.review["pitchapi-player/p_a"]["status"], "review")

    def test_different_pitch_ids_claiming_one_native_player_are_both_held(self):
        self.game["lineups"]["home"]["subs"]=[{"id":"p_other","name":"Alex Jones"}]
        self.run_map()
        self.assertNotIn("pitchapi",self.people["P1"]["ids"])
        self.assertEqual(self.review["pitchapi-player/p_a"]["status"], "review")
        self.assertEqual(self.review["pitchapi-player/p_other"]["status"], "review")

    def test_optional_upcoming_sheet_requires_confirmation_and_a_scoped_player_alias(self):
        self.cross["epl"]["players"]={}
        self.game["lineups"]["home"]["starters"]=[]
        entry = {"league":"epl","time_utc":"2026-06-03T12:00:00Z","fetched_at":"2026-06-02T11:00:00Z",
                 "home":{"team_id":"t_h","name":"North","confirmed":False,"starters":[{"id":"p_u","name":"Alex Jones"}]},
                 "away":{"team_id":"t_a","name":"South","confirmed":False,"starters":[]}}
        path = self.base.parent / "pitchapi-upcoming-lineups.json"
        path.write_text(json.dumps({"fixtures":[entry]}))
        self.run_map()
        self.assertNotIn("pitchapi",self.people["P1"]["ids"])
        entry["home"]["confirmed"]=True
        path.write_text(json.dumps({"fixtures":[entry]}))
        self.run_map()
        self.assertEqual(self.people["P1"]["ids"]["pitchapi"], "p_u")

    def test_spelling_tables_import_text_only_and_repeat_without_duplicates(self):
        target=self.gold/"src/data/club-badges.json"
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps({"leagues":{"epl":{"teams":{"North":{"aliases":["North Town"],
            "logo_path":"https://example.invalid/a.png","id":123456}}}}}))
        self.run_map()
        aliases=[s for s in self.clubs["C1"]["spellings"] if s["text"]=="North Town"]
        self.assertEqual(len(aliases),1)
        self.assertNotIn("example.invalid",json.dumps(self.clubs))
        self.assertNotIn("123456",json.dumps(self.clubs))
        self.assertNotIn("North Town",json.dumps(self.clubs["C3"]))

    def test_workflow_checks_out_only_reviewed_inputs_and_runs_the_real_entry_point_behind_player_gate(self):
        flow=yaml.safe_load((ROOT/".github/workflows/football-identity-map.yml").read_text())
        steps=flow["jobs"]["map"]["steps"]
        golden=next(s for s in steps if s.get("with",{}).get("ref")=="golden-with-speed-insights")
        self.assertFalse(golden["with"]["persist-credentials"])
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",golden["if"])
        build=next(s for s in steps if "--pitchapi-root" in s.get("run",""))
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",build["if"])
        self.assertIn("test_football_pitchapi_map.py",str(flow["jobs"]["test"]))
