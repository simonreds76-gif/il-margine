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
        self.extra_games = {}
        self.game = {"id":"m", "date":"2026-06-01", "time_utc":"2026-06-01T12:00:00Z", "home":{"id":"t_h","name":"North"}, "away":{"id":"t_a","name":"South"},
                     "lineups":{"home":{"confirmed":True,"starters":[{"id":"p_a","name":"Alex Jones"}],"subs":[]},
                               "away":{"confirmed":True,"starters":[{"id":"p_b","name":"Sam West"}],"subs":[]}},
                     "players":[]}

    def write(self):
        (self.base / "crosswalk.json").write_text(json.dumps(self.cross))
        folder = self.base / "epl"
        folder.mkdir(exist_ok=True)
        (folder / "2026-06.json.gz").write_bytes(gzip.compress(json.dumps({"matches":{"m":self.game, **self.extra_games}}).encode()))

    def run_map(self, as_of="2026-06-02"):
        self.write()
        fixtures = []
        for ref, (day, sides) in self.sheets.items():
            sheet, kit = {}, {}
            for side, club in (("home", "C1"), ("away", "C2")):
                sheet[club] = [[pid, name] for pid, name, role in sides[side][1]]
                kit[club] = [[name, role, 9] for pid, name, role in sides[side][1]]
            fixtures.append({"id": ref, "kickoff": day + "T12:00:00Z", "home": "C1", "away": "C2",
                             "sheet": sheet, "kit": kit,
                             "error": self.review.get("bad-sheet/" + ref, {}).get("active_failure")})
        return pitch.enrich(self.gold, self.people, self.clubs, self.leagues, self.review, fixtures, as_of)

    def second_club_fixture(self):
        game = copy.deepcopy(self.game)
        game.update(id="second", date="2026-06-02", time_utc="2026-06-02T12:00:00Z")
        self.extra_games["second"] = game
        self.sheets["20"] = ("2026-06-02", self.sheets["10"][1])
        return game

    def test_two_confirmed_ordered_fixtures_promote_both_clubs(self):
        self.run_map()
        self.assertEqual(self.clubs["C1"]["links"]["pitchapi"]["status"], "probable")
        self.second_club_fixture()
        report = self.run_map()
        self.assertEqual(report["pitchapi_clubs_confirmed_by_fixture"], 2)
        for key in ("C1", "C2"):
            link = self.clubs[key]["links"]["pitchapi"]
            self.assertEqual(link["status"], "confirmed")
            self.assertEqual(link["rule"], "verified-club-fixtures")
            self.assertEqual(link["fixtures"], ["10", "20"])
            self.assertTrue(any(s["status"] == "confirmed" for s in self.clubs[key]["spellings"]
                                if s["source"] == "pitchapi"))
        snapshot = copy.deepcopy((self.clubs, self.review))
        self.run_map()
        self.assertEqual((self.clubs, self.review), snapshot)

    def test_club_fixture_requires_exact_kickoff_two_sheets_and_distinct_matches(self):
        second = self.second_club_fixture()
        original = copy.deepcopy(second)
        for change in ("kickoff", "source-sheet", "held", "sides", "repeat", "duplicate-kickoff"):
            with self.subTest(change=change):
                second.clear()
                second.update(copy.deepcopy(original))
                self.review.pop("bad-sheet/20", None)
                self.extra_games.pop("copy", None)
                if change == "kickoff":
                    second["time_utc"] = "2026-06-02T12:01:00Z"
                elif change == "source-sheet":
                    second["lineups"]["away"]["confirmed"] = False
                elif change == "held":
                    self.review["bad-sheet/20"] = {"active_failure": True, "kind": "bad-sheet"}
                elif change == "sides":
                    second["home"], second["away"] = second["away"], second["home"]
                elif change == "repeat":
                    second["id"] = self.game["id"]
                else:
                    self.extra_games["copy"] = dict(second, id="duplicate")
                self.run_map()
                self.assertEqual(self.clubs["C1"]["links"]["pitchapi"]["status"], "probable")
                self.assertEqual(self.clubs["C2"]["links"]["pitchapi"]["status"], "probable")

    def test_unverified_club_name_and_manual_link_do_not_get_promoted(self):
        self.second_club_fixture()
        self.cross["epl"]["teams"]["t_h"] = "Unverified alias"
        self.clubs["C2"]["ids"]["pitchapi"] = "t_a"
        manual = {"status": "probable", "automatic": False, "rule": "admin"}
        self.clubs["C2"]["links"] = {"pitchapi": manual}
        self.run_map()
        self.assertEqual(self.clubs["C1"]["links"]["pitchapi"]["status"], "confirmed")
        self.assertEqual(self.clubs["C2"]["links"]["pitchapi"], manual)
        alias, = [s for s in self.clubs["C1"]["spellings"] if s["text"] == "Unverified alias"]
        self.assertEqual(alias["status"], "probable")

    def test_only_empty_candidates_without_a_covered_lineup_leave_open_review(self):
        names = self.cross["epl"]["players"]
        for number, pid in enumerate(("outside", "stats", "bench", "manual", "stored"), 100):
            names[pid] = {"id": str(number), "name": "Unmatched"}
        # An entry on an uncovered competition's sheet and a covered match-stat row
        # both lack a covered team-sheet listing.
        outside = copy.deepcopy(self.game)
        outside["lineups"]["home"]["starters"] = [{"id": "outside", "name": "Unmatched"}]
        folder = self.base / "championship"
        folder.mkdir()
        (folder / "2026-06.json.gz").write_bytes(gzip.compress(json.dumps({"matches": {"m": outside}}).encode()))
        self.game["players"] = [{"team": "t_h", "id": "stats", "name": "Unmatched", "s": {"minutes_played": 5}}]
        self.game["lineups"]["away"]["subs"].append({"id": "bench", "name": "Unmatched"})
        self.review["pitchapi-player/manual"] = {"kind": "pitchapi-player", "candidates": [],
                                                "status": "resolved", "resolution": "manual"}
        self.review["pitchapi-player/stored"] = {"kind": "pitchapi-player", "candidates": ["P2"], "status": "review"}
        self.review["other"] = {"kind": "other"}
        report = self.run_map()
        for pid in ("outside", "stats"):
            self.assertEqual(self.review["pitchapi-player/" + pid]["status"], "out-of-scope")
        for pid in ("bench", "stored"):
            self.assertEqual(self.review["pitchapi-player/" + pid]["status"], "review")
        self.assertEqual(self.review["pitchapi-player/manual"]["status"], "resolved")
        self.assertEqual(report["review_by_kind"]["pitchapi-player"], 2)
        self.assertEqual(report["review_by_kind"]["other"], 1)
        self.assertEqual(self.run_map(), report)

    def test_rotating_sheet_reopens_an_existing_item_without_linking_by_name(self):
        self.cross["epl"]["players"]["reserve"] = {"id": "92", "name": "Unmatched"}
        self.run_map()
        key = "pitchapi-player/reserve"
        self.assertEqual(self.review[key]["status"], "out-of-scope")
        path = self.base.parent / "pitchapi-upcoming-lineups.json"
        sheet = {"league": "epl", "time_utc": "2026-06-03T12:00:00Z", "fetched_at": "2026-06-02T10:00:00Z",
                 "home": {"team_id": "t_h", "confirmed": False, "subs": [{"id": "reserve"}]},
                 "away": {"team_id": "t_a"}}
        path.write_text(json.dumps({"fixtures": [sheet]}))
        self.run_map()
        self.assertEqual(self.review[key]["status"], "review")
        self.assertEqual(self.review[key]["candidates"], [])
        path.write_text(json.dumps({"fixtures": []}))
        del self.cross["epl"]["players"]["reserve"]
        self.run_map()
        self.assertEqual(self.review[key]["status"], "review")
        self.assertFalse(any(r["ids"].get("pitchapi") == "reserve" for r in self.people.values()))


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
        self.game["players"] = [{"team":"t_h", "id":"p_a", "name":"Alex Jones", "s":{"minutes_played":90}}]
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
        self.game["lineups"]["home"]["starters"][0].update(name="A. Jones", no=9)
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
        self.sheets["11"] = ["2026-06-03", copy.deepcopy(self.sheets["10"][1])]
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
        build=next(s for s in steps if "replay_football_players.sh" in s.get("run",""))
        self.assertIn("--pitchapi-root", (ROOT/"scripts/replay_football_players.sh").read_text())
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",build["if"])
        self.assertIn("test_football_pitchapi_map.py",str(flow["jobs"]["test"]))

    def test_dob_conflict_and_explicit_crosswalk_conflict_hold_links(self):
        self.people["P1"]["date_of_birth"] = "1991-01-01"
        self.game["lineups"]["home"]["starters"][0]["date_of_birth"] = "2001-01-01"
        self.cross["epl"]["conflicts"] = [{"pitch_id":"p_a","old_ids":{"91":1,"92":2}}]
        self.run_map()
        self.assertNotIn("pitchapi", self.people["P1"]["ids"])
        self.assertEqual(self.review["pitchapi-log-bridge/p_a"]["candidates"], ["91","92"])

    def test_ambiguous_imported_spelling_is_reviewed_and_an_unclassified_review_is_counted(self):
        self.review["existing"] = {"kind":"other"}
        self.clubs["C4"] = dict(self.clubs["C1"], id="C4", ids={"feed":40})
        path = self.gold/"src/data/club-badges.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"leagues":{"epl":{"teams":{"North":{"aliases":["North Town"]}}}}}))
        report = self.run_map()
        self.assertEqual(report["review_by_kind"]["other"], 1)
        held = [r for r in self.review.values() if r.get("kind") == "club-spelling" and r.get("text") == "North Town"]
        self.assertEqual(held[0]["candidates"], ["C1","C4"])
        self.assertFalse(any(s["text"] == "North Town" for r in self.clubs.values() for s in r["spellings"]))

    def test_existing_clashing_log_link_is_held_even_if_it_predates_this_writer(self):
        self.people["P1"]["ids"]["logs"] = "91"
        self.people["P1"]["links"] = {"logs":{"status":"confirmed","automatic":False,"rule":"admin"}}
        self.cross["ligue-1"] = {"players":{"p_b":{"id":"91","name":"Sam West"}}, "teams":{}, "conflicts":[]}
        self.run_map()
        self.assertEqual(self.people["P1"]["links"]["logs"]["status"], "review")
        self.assertEqual(self.review["pitchapi-old-log-collision/91"]["status"], "review")

    def test_an_established_link_from_a_rotated_upcoming_sheet_keeps_its_identity_and_dates(self):
        self.cross["epl"]["players"] = {}
        self.game["lineups"]["home"]["starters"] = []
        path = self.base.parent / "pitchapi-upcoming-lineups.json"
        self.sheets["11"] = ["2026-06-03", copy.deepcopy(self.sheets["10"][1])]
        entry = {"league":"epl","time_utc":"2026-06-03T12:00:00Z","fetched_at":"2026-06-02T10:00:00Z",
                 "home":{"team_id":"t_h","name":"North","confirmed":True,"starters":[{"id":"p_u","name":"Alex Jones"}]},
                 "away":{"team_id":"t_a","name":"South","confirmed":False}}
        path.write_text(json.dumps({"fixtures":[entry]}))
        self.run_map()
        before = copy.deepcopy(self.people["P1"])
        path.write_text(json.dumps({"fixtures":[]}))
        self.run_map()
        self.assertEqual(self.people["P1"], before)
        self.game["lineups"]["home"]["starters"] = [{"id":"p_new","name":"Alex Jones"}]
        self.run_map()
        self.assertNotIn("pitchapi", self.people["P1"]["ids"])
        self.assertEqual(self.review["pitchapi-player/p_u"]["status"], "review")
        self.assertEqual(self.review["pitchapi-player/p_new"]["status"], "review")
        self.run_map()
        self.assertNotIn("pitchapi", self.people["P1"]["ids"])

    def test_club_name_regressions_from_december(self):
        from football_identity_names import ClubNames
        pairs = [("Bayern Munich","Bayern München"),("1. FC Cologne","1. FC Köln"),
                 ("Espanyol Barcelona","Espanyol"),("Real Betis Seville","Real Betis"),
                 ("Stade Rennais FC","Rennes"),("Inter Milano","Inter"),
                 ("SSC Napoli","Napoli"),("LOSC Lille","Lille"),("AJ Auxerre","Auxerre"),
                 ("OGC Nice","Nice"),("Málaga CF","Malaga"),("Real Racing Club","Racing Santander"),
                 ("Deportivo de A Coruna","Deportivo A Coruna"),
                 ("Bayer 04 Leverkusen","Bayer Leverkusen"),("1. FC Union Berlin","Union Berlin"),
                 ("1. FSV Mainz 05","Mainz 05"),("FC Schalke 04","Schalke 04"),
                 ("SV Werder Bremen","Werder Bremen"),("RC Lens","Lens"),("Stade Brestois","Brest"),
                 ("Hull City","Hull"),("Coventry City","Coventry"),("Racing de Santander","Racing Santander")]
        clubs = {n:{"ids":{},"name":n} for _,n in pairs}
        scripts = self.gold/"scripts"
        scripts.mkdir()
        # Three representative literal rows from the golden tables augment the shared key.
        (scripts/"goalscorer-model.py").write_text("TEAM_ALIASES = {'stade brestois':'brest', 'racing de santander':'racing santander', 'stade rennais fc':'rennes'}")
        names = ClubNames(clubs, {}, self.gold)
        for alias, target in pairs:
            with self.subTest(alias=alias):
                self.assertEqual(names.find(None, alias), {target})

    def test_private_entry_point_dry_run_and_persisted_replay_agree(self):
        import football_player_map as writer
        archive = self.gold / "private"
        def put(path, data):
            path = archive/path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
        def snapshot():
            return {p.relative_to(archive):p.read_bytes() for p in archive.rglob("*") if p.is_file()}
        put("identity/clubs.json", self.clubs)
        put("identity/leagues.json", self.leagues)
        put("registry/players.json", {"101":{"name":"Álex Jones","team_id":10}})
        put("registry/state.json", {"squads":{"10":"2026-01-01T00:00:00Z"}})
        put("registry/squads/10.json", [{"id":101,"name":"Álex Jones"}])
        self.game["players"] = [{"team":"t_h", "id":"p_a", "name":"Alex Jones", "s":{"minutes_played":90}}]
        put("bets/settled-history.json", ["record"])
        self.write()
        before = snapshot()
        def build(dry):
            return writer.build(archive, "2026-06-02", dry, self.gold)
        totals = build(True)
        self.assertEqual(snapshot(), before)
        self.assertEqual(build(False), totals)
        self.assertEqual(totals["review_items"], sum(totals["review_by_kind"].values()))
        persisted = snapshot()
        self.assertEqual(persisted[Path("bets/settled-history.json")], before[Path("bets/settled-history.json")])
        result = json.loads(persisted[Path("identity/players.json")])
        self.assertEqual(result["IMP-000001"]["ids"]["logs"], "91")
        self.assertEqual(build(False)["new_players"], 0)
        self.assertEqual(snapshot(), persisted)

    def test_registry_league_lists_supply_club_scope_when_the_last_listing_was_a_cup(self):
        import football_player_map as writer
        archive = self.gold / "private"
        def put(path, value):
            dest = archive/path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(json.dumps(value))
        self.clubs["C1"]["current_league"] = "L3"
        self.leagues["L3"] = {"name":"FA Cup","country":"england","ids":{"feed":77}}
        self.leagues["L1"]["ids"] = {"feed":1}
        self.leagues["L2"]["ids"] = {"feed":2}
        put("identity/clubs.json", self.clubs)
        put("identity/leagues.json", self.leagues)
        put("registry/state.json", {"squads":{"10":"2026-01-01T12:00:00Z"}, "teams":{
            "1":{"clubs":[{"id":10,"name":"North"},{"id":20,"name":"South"}]},
            "2":{"clubs":[{"id":30,"name":"North"}]}, "77":{"clubs":[{"id":10,"name":"North"}]}}})
        put("registry/players.json", {"101":{"name":"Álex Jones","team_id":10}})
        put("registry/squads/10.json", [{"id":101,"name":"Álex Jones"}])
        self.game["players"] = [{"team":"t_h", "id":"p_a", "name":"Alex Jones", "s":{"minutes_played":90}}]
        self.write()
        writer.build(archive, "2026-06-02", pitchapi_root=self.gold)
        clubs = json.loads((archive/"identity/clubs.json").read_bytes())
        self.assertEqual(clubs["C1"]["ids"]["pitchapi"], "t_h")
        self.assertEqual(clubs["C1"]["current_league"], "L3")
        self.assertNotIn("pitchapi", clubs["C3"]["ids"])
        people = json.loads((archive/"identity/players.json").read_bytes())
        self.assertEqual(people["IMP-000001"]["ids"]["pitchapi"], "p_a")

    def test_disputed_log_does_not_become_usable_when_one_claim_disappears_on_later_refresh(self):
        self.cross["ligue-1"] = {"players":{"p_b":{"id":"91","name":"Sam West"}}, "teams":{}, "conflicts":[]}
        self.run_map()
        del self.cross["ligue-1"]
        self.run_map()
        for row in self.people.values():
            self.assertNotIn("logs", row["ids"])
        item = self.review["pitchapi-old-log-collision/91"]
        self.assertEqual((item["status"],item["claimants"]), ("review",["p_a","p_b"]))

    def test_undated_spellings_keep_their_dates_so_a_later_unchanged_run_rewrites_nothing(self):
        (self.base.parent/"fotmob-player-aliases.json").write_text(json.dumps({"fotmob_aliases":{"A. Jones":"Alex Jones"}}))
        (self.gold/"scripts").mkdir()
        (self.gold/"scripts/goalscorer-model.py").write_text("TEAM_ALIASES = {'south fc':'south'}")
        self.run_map()
        people, clubs = copy.deepcopy(self.people), copy.deepcopy(self.clubs)
        sources = {s["source"] for row in [*people.values(), *clubs.values()] for s in row["spellings"]}
        self.assertTrue({"logs", "player-names", "goalscorer", "pitchapi"} <= sources)
        self.run_map(as_of="2026-06-09")
        self.assertEqual(self.people, people)
        self.assertEqual(self.clubs, clubs)

    def test_a_manual_decision_settles_a_collision_once_the_crosswalk_no_longer_shows_it(self):
        from football_player_map import resolve
        self.people["P1"]["ids"]["logs"] = "91"
        self.people["P1"]["links"] = {"logs":{"status":"confirmed","automatic":False,"rule":"admin"}}
        self.people["P1"]["spellings"] = [{"text":"Alex Jones","source":"logs","status":"confirmed"}]
        self.cross["ligue-1"] = {"players":{"p_b":{"id":"91","name":"Sam West"}}, "teams":{}, "conflicts":[]}
        self.run_map()
        item = self.review["pitchapi-old-log-collision/91"]
        # While the export still shows two claimants, a manual close cannot silence the dispute.
        resolve(item, "2026-06-02", "manual")
        self.run_map()
        self.assertEqual(item["status"], "review")
        self.assertEqual(self.people["P1"]["links"]["logs"]["status"], "review")
        del self.cross["ligue-1"]
        self.run_map()
        self.assertEqual(item["status"], "review")
        resolve(item, "2026-06-02", "manual")
        self.run_map()
        self.assertEqual((item["status"], item["resolution"]), ("resolved", "manual"))
        self.assertEqual(self.people["P1"]["links"]["logs"], {"status":"confirmed","automatic":False,"rule":"admin"})
        self.assertEqual(self.people["P1"]["spellings"][0]["status"], "confirmed")
        self.assertNotIn("held_status", self.people["P1"]["spellings"][0])
        self.assertEqual(self.people["P1"]["ids"]["pitchapi"], "p_a")
