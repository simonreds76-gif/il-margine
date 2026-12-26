import contextlib
import copy
import gzip
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import football_player_map as players
import football_identity_evidence as evidence
from hosted_match_store import save_observation


class RosterCollision(unittest.TestCase):
    def test_second_roster_requires_equal_national_name_and_same_player_and_birth_date(self):
        self.profiles[900]["national_team"] = "N2"
        entries = [(7, self.entry), (8, dict(self.entry, team_id=8, id=55))]
        def replay(rows, other="Same"):
            return players.repair_roster_collisions(self.players, self.profiles, rows,
                {7: "N", 8: "N2"}, {"N": "Same", "N2": other})
        self.assertEqual(replay(entries[:1]), 0)
        self.assertEqual(replay(entries, "Other"), 0)
        self.assertEqual(replay([entries[0], (8, dict(entries[1][1], date_of_birth="1991-02-03"))]), 0)
        self.assertEqual(replay(entries), 1)
        self.assertEqual(self.players["one"]["name"], "Club Forward")
        self.assertEqual(replay(entries), 0)

    def test_purge_only_false_roster_tag_for_established_club_player(self):
        club = self.players["one"]
        club.update(name="Other Player", date_of_birth="1995-05-06", position="M", clubs=[{"club":"C"}])
        self.profiles[42] = dict(name=club["name"], date_of_birth=club["date_of_birth"], national_team="N")
        self.apply()
        self.assertEqual(club["national_team"], "N")
        del self.profiles[42]["national_team"]
        expected = dict(club, national_team=None)
        self.apply()
        self.assertEqual(club, expected)

    def setUp(self):
        self.entry = dict(id=42, player_id=900, team_id=7, name="National Keeper", date_of_birth="1999-01-02")
        proof = dict(status="confirmed", automatic=True, rule="fixture-name-shirt", fixture="100",
                     native_name="Club Forward", source_name="Club Forward", native_position="F",
                     native_shirt=11, source_shirt=11)
        self.players = {
            "one": dict(ids={"feed": 42}, name="National Keeper", national_team="N", status="confirmed",
                        date_of_birth="1999-01-02", clubs=[], position=None, links={"pitchapi": proof}),
            "two": dict(ids={"feed": 900}, name="National Keeper", status="confirmed",
                        date_of_birth="1999-01-02", national_team="N", position="G")}
        self.profiles = {900: dict(name="National Keeper", national_team="N", date_of_birth="1999-01-02")}

    def apply(self):
        return players.repair_roster_collisions(self.players, self.profiles, [(7, self.entry)], {7: "N"})

    def test_two_people_remain_distinct_and_rerun_is_inert(self):
        keeper = copy.deepcopy(self.players["two"])
        self.assertEqual(self.apply(), 1)
        p = self.players["one"]
        self.assertEqual((p["name"], p["position"]), ("Club Forward", "F"))
        self.assertIsNone(p["national_team"])
        self.assertIsNone(p["date_of_birth"])
        self.assertEqual(self.players["two"], keeper)
        self.assertEqual(self.apply(), 0)

    def test_no_repair_without_two_consistent_sources_or_while_master_is_stale(self):
        original = copy.deepcopy(self.players)
        for changes in [dict(native_shirt=10), dict(source_name="Someone Else"),
                        dict(automatic=False), dict(status="probable")]:
            self.players = copy.deepcopy(original)
            self.players["one"]["links"]["pitchapi"].update(changes)
            self.assertEqual(self.apply(), 0)
        self.players = copy.deepcopy(original)
        self.profiles[42] = dict(name="National Keeper", national_team="N")
        self.assertEqual(self.apply(), 0)
        self.profiles.pop(42)
        self.entry["date_of_birth"] = "2000-01-01"
        self.assertEqual(self.apply(), 0)


class Archive:
    """Write the same packed bodies, fixture pointers and revisions as the private backup."""
    def __init__(self, root):
        self.root = root

    def put(self, key, value, replace=True):
        path = self.root / key
        if "/bodies/" in key:
            path = path.parent / path.name[:2] / path.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")


class ReviewedWorldCup(unittest.TestCase):
    def setUp(self):
        import football_squad_registry
        self.registry = football_squad_registry
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.put = Archive(self.root).put
        self.state = {"squads": {"41": "2026-12-01T10:00:00Z"}, "teams": {},
                      "worldcup": {"season_id": 188, "ids": [7]}}
        self.put("registry/state.json", self.state)
        self.put("registry/squads/41.json", [dict(id=11, name="Club Player", date_of_birth="1998-03-01")])
        self.entry = dict(team_id=7, id=98, player_id=12, status="official", jersey_number=4,
                          name="Wrong Person", club="City", date_of_birth="1998-03-02")
        self.put("registry/worldcup/7.json", [self.entry])
        self.club, self.nation = "IMC-00001", "IMC-00002"
        self.clubs = {key: dict(id=key, national=key != self.club, status="confirmed", name=name, ids={"feed": n})
                      for n, key, name in [(41, self.club, "City"), (7, self.nation, "Country"),
                                           (8, "IMC-00003", "Country")]}
        self.put("identity/clubs.json", self.clubs)
        self.put("identity/leagues.json", {})
        self.target, self.stale = "IMP-000001", "IMP-000002"
        self.people = {
            self.target: dict(id=self.target, ids={"feed": 11}, status="confirmed", name="Club Player",
                              date_of_birth="1998-03-01", clubs=[], national_team=None),
            self.stale: dict(id=self.stale, ids={"feed": 12}, status="confirmed", name="Wrong Person",
                             date_of_birth="1998-03-02", clubs=[], national_team=self.nation)}
        self.rule = dict(scope="worldcup-registration", season_id=188, player_id=self.target,
                         team=self.nation, previous_player=self.stale, previous_team=self.nation,
                         name="Club Player", date_of_birth="1998-03-01",
                         evidence=dict(self.entry, reference="Federation squad number and club record"))
        self.save()

    def save(self):
        self.put("identity/players.json", self.people)
        self.put("identity/decisions.jsonl", self.rule)

    def replay(self):
        self.registry.build_master(self.root / "registry", self.state)
        players.build(self.root, as_of="2026-12-22")
        return json.loads((self.root / "identity/players.json").read_bytes())

    def collision(self):
        self.entry.update(position="DF")
        other = dict(self.entry, id=99, jersey_number=26, position="GK", club="Town", date_of_birth="1999-01-01")
        self.people[self.stale]["date_of_birth"] = other["date_of_birth"]
        self.rule["evidence"].update(position="DF", other_slot=other)
        self.save()
        return other

    def test_one_id_on_two_slots_is_held_in_either_order_without_a_decision(self):
        other = self.collision()
        (self.root / "identity/decisions.jsonl").unlink()
        for rows in ([self.entry, other], [other, self.entry]):
            self.put("registry/worldcup/7.json", rows)
            self.assertEqual(self.registry.national_players(self.root / "registry", self.state), {})
            self.assertIsNone(self.replay()[self.stale]["national_team"])
            item, = json.loads((self.root / "identity/review.json").read_bytes()).values()
            self.assertEqual(item["kind"], "worldcup-slot-conflict")
            self.assertEqual([s["jersey_number"] for s in item["slots"]], [4, 26])

    def test_reviewed_slot_maps_to_existing_player_only_and_keeper_stays_in_review(self):
        other = self.collision()
        for rows in ([self.entry, other], [other, self.entry]):
            self.put("registry/worldcup/7.json", rows)
            selected = self.registry.national_players(self.root / "registry", self.state)
            self.assertEqual(list(selected), [11])
            self.assertEqual(selected[11]["jersey_number"], 4)
            after = self.replay()
            self.assertEqual(after[self.target]["national_team"], self.nation)
            self.assertIsNone(after[self.stale]["national_team"])
            item, = json.loads((self.root / "identity/review.json").read_bytes()).values()
            self.assertEqual([s["jersey_number"] for s in item["slots"]], [26])
            self.assertEqual(item["status"], "review")
        self.put("registry/worldcup/7.json", [dict(self.entry, player_id=11), dict(other, player_id=15)])
        self.replay()
        item, = json.loads((self.root / "identity/review.json").read_bytes()).values()
        self.assertEqual(item["status"], "resolved")

    def test_no_transfer_on_drift_in_either_slot_or_an_extra_claim(self):
        other = self.collision()
        for rows in ([dict(self.entry, position="GK"), other], [self.entry, dict(other, club="City")],
                     [self.entry, other, dict(other, id=100, jersey_number=9)],
                     [self.entry, dict(other, jersey_number=4)]):
            self.put("registry/worldcup/7.json", rows)
            self.assertEqual(self.registry.national_players(self.root / "registry", self.state), {})

    def test_identical_capture_or_preliminary_entry_does_not_block_a_single_claim(self):
        (self.root / "identity/decisions.jsonl").unlink()
        self.put("registry/worldcup/7.json", [self.entry, self.entry, dict(self.entry, status="preliminary", id=99)])
        self.assertEqual(self.registry.national_players(self.root / "registry", self.state), {12: self.entry})

    def test_scoped_replacement_and_image_eligibility_leave_raw_roster_and_club_dob_intact(self):
        roster = self.root / "registry/worldcup/7.json"
        raw = roster.read_bytes()
        selected = self.registry.national_players(self.root / "registry", self.state)
        self.assertEqual(list(selected), [11])
        self.assertEqual(selected[11]["name"], "Club Player")
        after = self.replay()
        self.assertEqual(after[self.target]["national_team"], self.nation)
        self.assertEqual(after[self.target]["date_of_birth"], "1998-03-01")
        self.assertIsNone(after[self.stale]["national_team"])
        self.assertEqual(after[self.stale]["ids"], {"feed": 12})
        self.assertEqual(after, self.replay())
        self.assertEqual(raw, roster.read_bytes())

    def test_old_duplicate_team_clears_only_the_reviewed_orphan(self):
        self.entry.update(player_id=11, name="Club Player", date_of_birth="1998-03-01")
        self.put("registry/worldcup/7.json", [self.entry])
        self.put("registry/worldcup/8.json", [dict(self.entry, id=99, team_id=8)])
        self.people[self.stale].update(ids={"feed": 99}, national_team="IMC-00003",
                                      name="Club Player", date_of_birth="1998-03-01")
        self.rule.update(previous_team="IMC-00003", evidence=dict(self.entry, reference="Both saved squads"))
        self.save()
        after = self.replay()
        self.assertIsNone(after[self.stale]["national_team"])
        self.assertEqual(after[self.target]["national_team"], self.nation)
        self.assertEqual(len(after), 2)
        self.assertEqual(after, self.replay())
        self.put("registry/worldcup/8.json", [dict(self.entry, id=99, team_id=8, player_id=55)])
        self.save()
        self.assertEqual(self.replay()[self.stale]["national_team"], "IMC-00003")

    def test_changed_evidence_does_not_redirect_or_clear_a_different_person(self):
        for changes in (dict(name="Changed"), dict(jersey_number=8), dict(date_of_birth="2000-01-02"),
                        dict(club="Other"), dict(id=99), dict(player_id=77), dict(player_id=None)):
            with self.subTest(changes=changes):
                self.put("registry/worldcup/7.json", [dict(self.entry, **changes)])
                self.save()
                after = self.replay()
                self.assertIsNone(after[self.target]["national_team"])
                self.assertEqual(after[self.stale]["national_team"], self.nation)

    def test_no_override_if_target_already_claimed_or_merged(self):
        self.put("registry/worldcup/7.json", [self.entry, dict(self.entry, id=101, player_id=11)])
        self.assertEqual(set(self.registry.national_players(self.root / "registry", self.state)), {11, 12})
        self.put("registry/worldcup/7.json", [self.entry])
        self.people[self.target]["merged_into"] = self.stale
        self.save()
        self.assertEqual(set(self.registry.national_players(self.root / "registry", self.state)), {12})

    def test_conflicting_roster_and_unrelated_older_team_are_preserved(self):
        self.put("registry/worldcup/7.json", [dict(self.entry, player_id=77), self.entry])
        selected = self.registry.national_players(self.root / "registry", self.state)
        self.assertNotIn(11, selected)
        self.put("registry/worldcup/7.json", [self.entry])
        self.people[self.stale]["national_team"] = "IMC-00003"
        self.save()
        self.assertEqual(self.replay()[self.stale]["national_team"], "IMC-00003")

    def test_corrected_source_or_another_season_is_not_overridden(self):
        self.put("registry/worldcup/7.json", [dict(self.entry, player_id=11, name="Club Player")])
        self.assertEqual(set(self.registry.national_players(self.root / "registry", self.state)), {11})
        self.state["worldcup"]["season_id"] += 1
        self.put("registry/worldcup/7.json", [self.entry])
        self.assertEqual(set(self.registry.national_players(self.root / "registry", self.state)), {12})


class PlayerMap(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Archive(self.root)
        self.put = self.store.put
        self.put("identity/clubs.json", {
            key: {"id": key, "ids": {"feed": n}, "national": n == 50}
            for n, key in [(10, "IMC-00001"), (20, "IMC-00002"), (50, "IMC-00003")]
        })
        self.put("identity/leagues.json", {"IML-0001": {"id": "IML-0001"}})
        self.registry = {"101": {"name": "Alex Silva", "date_of_birth": "2000-05-01", "team_id": 10,
                                 "position": "FW", "national_team_id": 50},
                         "102": {"name": "Alex Silva", "date_of_birth": "2002-08-14", "team_id": 10}}
        self.put("registry/players.json", self.registry)
        self.dates = {}
        self.squad(10, "2026-01-01", 101, 102)
        self.put("bets/settled-history.json", ["original result"])

    def squad(self, club, day, *ids):
        self.dates[str(club)] = day + "T08:30:00Z"
        self.put("registry/state.json", {"squads": self.dates})
        self.put(f"registry/squads/{club}.json", [{"id": i, "name": "Alex Silva"} for i in ids])

    def lineup(self, event, day, away_ids, *, status="confirmed", team=20, bench=()):
        kickoff = day + "T18:00:00Z"
        state = {"fixture": {"id": event, "event_date": kickoff, "home_team_id": 10, "away_team_id": team},
                 "resources": {}, "lineup_stages": {}}
        def side(t, ids, subs=()):
            people = lambda seq: [{"id": i, "name": "Archive player", "position": "M"} for i in seq]
            return {"team_id": t, "players": people(ids), "substitutes": people(subs)}
        body = {"event_id": event, "lineup_status": status,
                "lineups": {"home": side(10, [102]), "away": side(team, away_ids, bench)}}
        save_observation(self.store, state, "lineups", body, kickoff, "match", status)

    def read(self, name):
        return json.loads((self.root / "identity" / (name + ".json")).read_bytes())

    def build(self, day="2026-06-01", dry=False):
        return players.build(self.root, as_of=day, dry_run=dry)

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def decisions(self, *edits):
        path = self.root / "identity/decisions.jsonl"
        row = dict(scope="atlas-portrait", key="atlas-portrait/2026-27/club/alex",
                   club_id="IMC-00001", name="Alex Silva", date="2026-01-01",
                   action="link", player_id="IMP-000002", status="probable")
        path.write_text("".join(json.dumps(dict(row, **op)) + "\n" for op in edits))
        return path

    def source_decision(self):
        return dict(scope="player-source-link", source="statshub", source_id="123",
                    player_id="IMP-000001", club_id="IMC-00001", date="2026-02-01",
                    spellings=["A Silva", "Silva, Alex"], review_keys=["prop-player/" + "a" * 64],
                    evidence={"basis": "Administrator checked both club records"})

    def append_source_decisions(self, *rows):
        with (self.root / "identity/decisions.jsonl").open("a", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row) + "\n")

    def test_approved_source_links_apply_last_and_resolve_only_the_chosen_reviews(self):
        self.build()
        self.decisions({})
        stats = self.source_decision()
        pitch = dict(stats, source="pitchapi", source_id="p_Ab1", spellings=["Alex"],
                     review_keys=["pitchapi-player/p_Ab1"])
        self.append_source_decisions(stats, pitch)
        review_key = stats["review_keys"][0]
        unrelated = "prop-player/" + "b" * 64
        self.put("identity/review.json", {
            review_key: {"kind": "statshub-player", "status": "review",
                         "club": "IMC-00001", "text": "Silva, Alex", "source_ids": ["123"]},
            unrelated: {"kind": "statshub-player", "status": "review",
                        "club": "IMC-00001", "text": "Silva, Alex", "source_ids": ["999"]},
            "pitchapi-player/p_Ab1": {"kind": "pitchapi-player", "status": "review"},
        })
        people = self.read("players")
        other = people["IMP-000002"]
        other["ids"]["statshub"] = "123"
        other["links"] = {"statshub": {"status": "probable", "automatic": True}}
        other["spellings"] = [{"text": "Silva, Alex", "source": "statshub", "club": "IMC-00001",
                               "status": "probable", "automatic": True, "rule": "dated-registry"}]
        self.put("identity/players.json", people)
        before = self.snapshot()
        self.build(dry=True)
        self.assertEqual(self.snapshot(), before)
        self.build()
        people = self.read("players")
        linked = people["IMP-000001"]
        self.assertEqual(linked["ids"]["statshub"], "123")
        self.assertEqual(linked["ids"]["pitchapi"], "p_Ab1")
        self.assertEqual(linked["links"]["statshub"]["status"], "confirmed")
        self.assertFalse(linked["links"]["statshub"]["automatic"])
        self.assertEqual({s["text"] for s in linked["spellings"]}, {"A Silva", "Silva, Alex", "Alex"})
        self.assertNotIn("statshub", people["IMP-000002"]["ids"])
        self.assertEqual(people["IMP-000002"]["spellings"], [])
        self.assertEqual(self.read("review")[review_key]["resolution"], "manual")
        self.assertEqual(self.read("review")[pitch["review_keys"][0]]["status"], "resolved")
        self.assertEqual(self.read("review")[unrelated]["status"], "review")
        self.assertEqual(len(self.read("portrait-decisions")), 1)
        after = self.snapshot()
        self.build()
        self.assertEqual(self.snapshot(), after)
        self.append_source_decisions(dict(stats, player_id="IMP-000002"))
        self.build()
        self.assertEqual(self.read("players")["IMP-000002"]["ids"]["statshub"], "123")
        self.assertNotIn("statshub", self.read("players")["IMP-000001"]["ids"])
        self.assertEqual(self.read("review")[review_key]["resolved_player"], "IMP-000002")

    def test_approved_source_link_cannot_steal_an_independent_manual_assignment(self):
        self.build()
        rows = self.read("players")
        rows["IMP-000002"]["ids"]["statshub"] = "123"
        rows["IMP-000002"]["links"] = {"statshub": {"status": "confirmed", "rule": "manual"}}
        self.put("identity/players.json", rows)
        self.append_source_decisions(self.source_decision())
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "independent manual"):
            self.build()
        self.assertEqual(self.snapshot(), before)


    def test_last_portrait_decision_wins_without_rewriting_history(self):
        self.build()
        old = self.read("players")
        self.decisions(dict(player_id="IMP-000001", status="confirmed"), {})
        before = self.snapshot()
        self.assertEqual(self.build(dry=True)["portrait_decisions"]["probable"], 1)
        self.assertEqual(self.snapshot(), before)
        self.build()
        decisions = self.read("portrait-decisions")
        self.assertEqual(list(decisions.values()), [{"id": "IMP-000002", "status": "probable"}])
        self.assertEqual(self.read("players"), old)
        state = self.snapshot()
        self.build()
        self.assertEqual(self.snapshot(), state)
        self.decisions({}, dict(action="hold", player_id=None, status="review"))
        self.build()
        self.assertEqual(list(self.read("portrait-decisions").values()), [{"status": "review"}])

    def test_missing_id_requires_real_registration_and_unique_evidence(self):
        missing = dict(action="missing-map-id", player_id=None, status="unmapped")
        self.decisions(missing)
        self.build()
        self.assertEqual(self.read("portrait-decisions")["atlas-portrait/2026-27/club/alex"],
                         {"status": "review"})
        self.decisions(dict(missing, evidence={"native": {"id": 102}}))
        self.build()
        self.assertEqual(list(self.read("portrait-decisions").values()),
                         [{"id": "IMP-000002", "status": "confirmed"}])
        self.decisions(dict(missing, name="Unknown", evidence={"native": {"id": 999}}))
        self.build()
        self.assertEqual(len(self.read("players")), 2)
        self.assertEqual(list(self.read("portrait-decisions").values()), [{"status":"unmapped"}])

    def test_bad_decision_cannot_publish_an_automatic_replacement(self):
        for edit in [dict(player_id="IMP-999999"), dict(key="../../unsafe"), dict(action="guess")]:
            self.decisions(edit)
            before = self.snapshot()
            with self.assertRaises(ValueError):
                self.build()
            self.assertEqual(before, self.snapshot())

    def test_scheduled_run_reads_log_and_stages_result(self):
        script = (ROOT/"scripts/replay_football_players.sh").read_text()
        self.assertIn("/identity/decisions.jsonl", script)
        self.assertIn("git add -- identity/portrait-decisions.json", script)
        workflow = (ROOT/".github/workflows/football-identity-map.yml").read_text()
        self.assertIn("/identity/portrait-decisions.json", workflow)

    def test_admin_birth_date_survives_registry_replay_and_merge(self):
        self.decisions(dict(birth_date="2002-08-15", status="confirmed"))
        self.build()
        self.assertEqual(self.read("players")["IMP-000002"]["date_of_birth"], "2002-08-15")
        snap = self.snapshot()
        self.build()
        self.assertEqual(snap, self.snapshot())
        people = self.read("players")
        people["IMP-000002"]["merged_into"] = "IMP-000001"
        self.put("identity/players.json", people)
        self.decisions(dict(status="confirmed"))
        self.build()
        self.assertEqual(list(self.read("portrait-decisions").values())[0]["id"], "IMP-000001")

    def test_registered_later_matches_only_a_unique_dated_club(self):
        self.decisions(dict(action="missing-map-id", player_id=None, status="unmapped",
                            name="Future Name"))
        self.registry["102"]["name"] = "Future Name"
        self.put("registry/players.json", self.registry)
        self.build()
        self.assertEqual(list(self.read("portrait-decisions").values()),
                         [{"id": "IMP-000002", "status":"probable"}])

    def test_public_portrait_pack_keeps_admin_scope_and_takedowns(self):
        from football_public_export import export_map
        self.decisions(dict(status="confirmed", birth_date="2002-08-15"),
                       dict(key="atlas-portrait/2026-27/club/alex-2", status="probable"))
        self.build()
        state = json.loads((self.root/"registry/state.json").read_bytes())
        self.put("registry/state.json", dict(state, teams={}))
        people = self.read("players")
        people["IMP-000002"]["image"]["blocked"] = True
        self.put("identity/players.json", people)
        target = self.root/"map.gz"
        export_map(self.root, target)
        raw = gzip.decompress(target.read_bytes())
        doc = json.loads(raw)
        self.assertEqual(doc["atlas_portraits"], {"atlas-portrait/2026-27/club/alex": "IMP-000002",
                                                "atlas-portrait/2026-27/club/alex-2": None})
        self.assertTrue(doc["players"]["IMP-000002"]["image"]["blocked"])
        self.assertNotIn(b"2002-08-15", raw)

    def test_only_verified_native_sheet_can_supply_a_missing_registration(self):
        self.decisions(dict(action="missing-map-id", status="unmapped", player_id=None,
                            name="Youth Player", evidence={"native": {
                                "fixture":"15","id":909,"name":"Youth Player","date":"2026-01-05",
                                "opp":"IMC-00002","shirt":23}}))
        fixture = dict(id="15", kickoff="2026-01-05T14:00:00Z", home="IMC-00001", away="IMC-00002",
                       sheet={"IMC-00001":[[909,"Youth Player"]],"IMC-00002":[[102,"Alex Silva"]]},
                       kit={"IMC-00001":[["Youth Player","G",23]]})
        path = self.root / "identity/prop-name-evidence.json.gz"
        for patch in [{"error":"held-sheet"}, {"home":"IMC-00003"}, {"kickoff":"2026-01-06T14:00:00Z"},
                      {"kit":{}}, {"sheet":{"IMC-00001":[[908,"Youth Player"]]}} , {}]:
            path.write_bytes(gzip.compress(json.dumps(dict(version=1, names=[], fixtures=[dict(fixture,**patch)])).encode()))
            self.build()
            self.assertEqual(len(self.read("players")), 2 if patch else 3)
        self.assertEqual(self.read("players")["IMP-000003"]["ids"], {"feed":909})
        self.assertEqual(list(self.read("portrait-decisions").values()), [{"id":"IMP-000003","status":"confirmed"}])

    def test_native_ids_metadata_archive_only_bench_and_historical_spells(self):
        self.lineup(1, "2026-02-10", [101], bench=[900])
        self.lineup(2, "2026-02-11", [800], status="predicted")
        before = self.snapshot()
        result = self.build()
        self.assertEqual(result["new_players"], 3)
        people = self.read("players")
        self.assertEqual(list(people), ["IMP-000001", "IMP-000002", "IMP-000003"])
        first, second, bench = people.values()
        self.assertEqual([p["ids"]["feed"] for p in people.values()], [101, 102, 900])
        self.assertNotEqual(first["date_of_birth"], second["date_of_birth"])
        self.assertEqual((first["name"], first["position"], first["status"]), ("Alex Silva", "FW", "confirmed"))
        self.assertEqual(first["national_team"], "IMC-00003")
        self.assertEqual([(s["club"], s["from"], s["to"], s["how"]) for s in first["clubs"]],
                         [("IMC-00001", "2026-01-01", "2026-02-09", "squad list"),
                          ("IMC-00002", "2026-02-10", None, "line-up")])
        self.assertEqual(bench["clubs"][0]["club"], "IMC-00002")
        self.assertEqual({k: self.snapshot()[k] for k in before}, before)
        after = self.snapshot()
        self.assertEqual(self.build(day="2026-06-02")["new_players"], 0)
        self.assertEqual(self.snapshot(), after)

    def test_another_side_with_a_finalists_name_adds_no_call_ups(self):
        """24 Dec 2026: the feed's World Cup club list also held Algeria's women under the plain name Algeria."""
        clubs = self.read("clubs")
        clubs["IMC-00004"] = {"id": "IMC-00004", "ids": {"feed": 60}, "national": True}
        self.put("identity/clubs.json", clubs)
        self.registry["103"] = {"name": "Amina", "team_id": 60}
        self.put("registry/players.json", self.registry)
        self.squad(60, "2026-05-01", 103)
        self.build()                                            # as saved before the finalists were known
        self.assertEqual(self.read("players")["IMP-000003"]["national_team"], "IMC-00004")
        self.put("registry/state.json", {"squads": self.dates, "worldcup": {"ids": [50]}})
        self.build(day="2026-06-02")
        people = self.read("players")
        self.assertIsNone(people["IMP-000003"]["national_team"])
        self.assertEqual(people["IMP-000003"]["ids"], {"feed": 103})
        self.assertEqual(people["IMP-000001"]["national_team"], "IMC-00003")

    def test_daily_registry_refresh_keeps_ids_and_old_spells_when_sources_disappear(self):
        self.build()
        self.put("registry/players.json", {"45": {"name": "New"}, "101": {"name": "Updated"}})
        self.squad(10, "2026-02-05", 45)
        self.squad(20, "2026-02-15", 101)
        self.build(day="2026-06-02")
        people = self.read("players")
        self.assertEqual(people["IMP-000003"]["ids"]["feed"], 45)
        self.assertEqual(people["IMP-000002"]["ids"]["feed"], 102)
        first = people["IMP-000001"]
        self.assertEqual(first["name"], "Updated")
        self.assertEqual(first["created"], "2026-06-01")
        self.assertEqual(first["updated"], "2026-06-02")
        self.assertEqual([s["club"] for s in first["clubs"]], ["IMC-00001", "IMC-00002"])

    def test_a_confirmed_lineup_beats_a_lagging_squad_and_14_day_boundary_goes_to_review(self):
        self.lineup(1, "2026-02-10", [101])
        self.squad(10, "2026-02-24", 101)
        self.put("identity/review.json", {"external": {"kind": "other"}})
        self.build()
        current = self.read("players")["IMP-000001"]["clubs"]
        self.assertEqual(current[-1]["club"], "IMC-00002")
        self.assertEqual(current[-1]["status"], "review")
        review = self.read("review")
        self.assertEqual(review["external"], {"kind": "other"})
        held = [r for r in review.values() if r.get("kind") == "club-conflict"]
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["player"], "IMP-000001")
        self.assertEqual(set(held[0]["clubs"]), {"IMC-00001", "IMC-00002"})
        self.build()
        self.assertEqual(review, self.read("review"))

    def test_same_day_equal_sources_are_held_and_national_duty_is_separate(self):
        self.squad(20, "2026-01-01", 101)
        self.lineup(1, "2026-02-01", [101], team=50)
        self.build()
        first = self.read("players")["IMP-000001"]
        self.assertEqual(first["clubs"], [])
        self.assertEqual(first["national_team"], "IMC-00003")
        self.assertTrue(any(r.get("player") == first["id"] for r in self.read("review").values()))

    def test_incomplete_native_ids_and_unknown_clubs_are_held_without_guessing(self):
        self.lineup(1, "2026-02-10", [None, 901], team=88)
        self.build()
        people = self.read("players")
        self.assertEqual(len(people), 3)
        self.assertEqual(people["IMP-000003"]["clubs"], [])
        self.assertEqual({r["kind"] for r in self.read("review").values()}, {"unknown-club", "missing-player-id"})

    def test_bad_sheet_is_quarantined_as_a_unit_with_safe_diagnostics_and_retried(self):
        self.lineup(346729, "2026-02-10", [801], bench=[802])
        self.lineup(346730, "2026-02-11", [805])
        current = self.root / "match-evidence-v1/fixtures/346729/current.json"
        pointer = json.loads(current.read_bytes())
        pointer["fixture"]["away_team_id"] = "sensitive-marker"
        current.write_text(json.dumps(pointer))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            report = self.build()
        self.assertEqual(report["confirmed_lineups"], 1)
        self.assertEqual(report["held_fixtures"], 1)
        self.assertEqual({r["ids"]["feed"] for r in self.read("players").values()}, {101, 102, 805})
        self.assertEqual(self.read("players")["IMP-000002"]["clubs"][0]["last_seen"], "2026-02-11")
        item = self.read("review")["bad-sheet/346729"]
        self.assertEqual(item["fixture"], 346729)
        self.assertIn(item["reference"], log.getvalue())
        self.assertIn("team mismatch", log.getvalue())
        self.assertNotIn("346729", log.getvalue())
        self.assertNotIn("sensitive-marker", log.getvalue())
        pointer["fixture"]["away_team_id"] = 20
        current.write_text(json.dumps(pointer))
        self.assertEqual(self.build()["review_items"], 0)
        self.assertEqual(self.read("review")["bad-sheet/346729"]["status"], "resolved")
        self.assertIn(801, {r["ids"]["feed"] for r in self.read("players").values()})

    def test_future_and_corrupt_sheet_keep_prior_verified_evidence(self):
        self.lineup(27, "2026-12-01", [900])
        self.assertEqual(self.build()["players"], 2)
        self.build(day="2027-01-01")
        before = self.read("players")
        path = next((self.root / "match-evidence-v1/bodies").glob("*/*.json"))
        obj = json.loads(path.read_bytes())
        obj["sha256"] = "0" * 64
        path.write_text(json.dumps(obj))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            report = self.build(day="2027-01-02")
        self.assertEqual(report["held_fixtures"], 1)
        self.assertEqual(report["confirmed_lineups"], 0)
        self.assertEqual(self.read("players"), before)
        self.assertIn("checksum mismatch", log.getvalue())
        self.assertEqual(report["review_items"], 1)

    def test_quarantine_never_logs_untrusted_private_review_text(self):
        self.lineup(91201, "2026-03-03", [901])
        self.put("match-evidence-v1/fixtures/91201/current.json", {})
        self.put("identity/review.json", {"bad-sheet/91201": {"kind": "bad-sheet", "fixture": 91201,
                                                            "reference": "private-marker"}})
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.build()["held_fixtures"], 1)
        self.assertNotIn("private-marker", log.getvalue())
        self.assertNotIn("91201", log.getvalue())
        self.assertRegex(self.read("review")["bad-sheet/91201"]["reference"], r"^FS-[a-f0-9]{16}$")

    def test_a_shared_registry_failure_is_still_fatal_and_publishes_nothing(self):
        self.build()
        self.put("registry/state.json", {})
        before = self.snapshot()
        with self.assertRaises(KeyError):
            self.build()
        self.assertEqual(self.snapshot(), before)

    def test_review_resolution_is_durable_idempotent_and_excludes_only_resolved_items(self):
        self.lineup(3, "2026-02-10", [None, 806], team=88)
        self.build()
        review = self.read("review")
        review["legacy"] = {"kind": "external"}
        self.put("identity/review.json", review)
        original = self.snapshot()
        key = "unknown-club/88"
        with patch.object(sys, "argv", ["map", "--archive", str(self.root), "--resolve-review", key]), contextlib.redirect_stdout(io.StringIO()):
            players.main()
            first = self.read("review")[key]
            players.main()
        self.assertEqual(first, self.read("review")[key])
        self.assertEqual(first["status"], "resolved")
        self.assertIn("resolved_at", first)
        self.assertEqual({p for p, b in self.snapshot().items() if original.get(p) != b}, {Path("identity/review.json")})
        self.assertEqual(self.build()["review_items"], 2)
        self.assertEqual(self.read("review")[key], first)

    def test_monthly_journal_migrates_old_files_and_bounds_each_group_to_observed_endpoints(self):
        folder = self.root / "identity/club-observations"
        folder.mkdir(parents=True)
        old = [["2026-01-" + f"{n:02d}", 101, "IMC-00001", "squad list"] for n in range(1, 31)]
        old += [["2026-01-15", 101, "IMC-00002", "squad list"]]
        jan = folder / "2026-01.json.gz"
        jan.write_bytes(gzip.compress(json.dumps(old).encode()))
        feb = {("2026-02-01", 101, "IMC-00001", "squad list"),
               ("2026-02-04", 101, "IMC-00001", "line-up")}
        sightings, updates = players.read_evidence(folder, feb)
        self.assertIn(jan, updates)
        self.assertEqual(sorted(sightings[101]), [
            ("2026-01-01", "IMC-00001", "squad list"), ("2026-01-15", "IMC-00002", "squad list"),
            ("2026-01-30", "IMC-00001", "squad list"), ("2026-02-01", "IMC-00001", "squad list"),
            ("2026-02-04", "IMC-00001", "line-up")])
        for path, data in updates.items():
            path.write_bytes(data)
        repeat, updates = players.read_evidence(folder, feb | {("2026-01-09", 101, "IMC-00001", "squad list")})
        self.assertEqual(sorted(sightings[101]), sorted(repeat[101]))
        self.assertEqual(updates, {})

    def test_malformed_pointer_preserves_cached_sheet_and_unverifiable_migration_publishes_nothing(self):
        self.lineup(5, "2026-03-03", [901])
        self.build()
        previous = self.read("players")
        self.put("match-evidence-v1/fixtures/5/current.json", {})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.build()["held_fixtures"], 1)
        self.assertEqual(previous, self.read("players"))
        (self.root / "identity/verified-lineups.json.gz").unlink()
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()) as log, self.assertRaises(ValueError):
            self.build()
        self.assertIn("malformed", log.getvalue())
        self.assertEqual(before, self.snapshot())

    def test_corrected_private_identifiers_close_only_their_open_review_items(self):
        self.lineup(11, "2026-02-10", [None, 901], team=88)
        self.assertEqual(self.build()["review_items"], 2)
        self.lineup(11, "2026-02-10", [902, 901], team=88)
        self.assertEqual(self.build()["review_items"], 1)
        clubs = self.read("clubs")
        clubs["IMC-00004"] = {"id": "IMC-00004", "ids": {"feed": 88}, "national": False}
        self.put("identity/clubs.json", clubs)
        self.assertEqual(self.build()["review_items"], 0)
        self.assertEqual({r["status"] for r in self.read("review").values()}, {"resolved"})

    def test_compaction_cannot_silently_confirm_a_midmonth_club_conflict(self):
        self.squad(10, "2026-01-01", 101)
        self.build()
        self.squad(10, "2026-01-15", 101)
        self.build()
        self.squad(10, "2026-01-31", 101)
        self.lineup(12, "2026-01-16", [101])
        self.build()
        self.assertTrue(any(r["kind"] == "club-conflict" for r in self.read("review").values()))
        self.assertTrue(all(spell["status"] == "review" for spell in self.read("players")["IMP-000001"]["clubs"]))

    def test_daily_refresh_skips_closed_months_and_backfill_rebuilds_the_same_history_as_a_cold_replay(self):
        self.squad(10, "2026-01-29", 101)
        self.build(day="2026-01-31")
        self.squad(20, "2026-02-05", 101)
        self.build(day="2026-02-06")
        self.squad(20, "2026-02-08", 101)
        with patch.object(evidence, "load_month", wraps=evidence.load_month) as reads:
            self.build(day="2026-02-09")
            self.assertNotIn("2026-01", [args.args[1] for args in reads.call_args_list])
        spells = self.read("players")["IMP-000001"]["clubs"]
        self.assertEqual(spells[0]["to"], "2026-02-04")
        self.assertEqual([row["status"] for row in spells], ["review", "review"])
        self.lineup(17, "2026-01-31", [101])
        with patch.object(evidence, "load_month", wraps=evidence.load_month) as reads:
            self.build(day="2026-02-09")
            self.assertIn("2026-01", [args.args[1] for args in reads.call_args_list])
        expected = self.snapshot()
        (self.root / "identity/club-replay.json.gz").unlink()
        self.build(day="2026-02-09")
        self.assertEqual(self.snapshot(), expected)

    def test_corrected_confirmed_sheet_keeps_the_native_id_and_closes_superseded_evidence_for_review(self):
        self.lineup(1, "2026-02-10", [700])
        self.build()
        self.lineup(1, "2026-02-10", [701])
        self.build(day="2026-06-02")
        original = self.read("players")["IMP-000003"]
        self.assertEqual(original["ids"]["feed"], 700)
        self.assertEqual([(s["to"], s["status"]) for s in original["clubs"]], [("2026-02-10", "review")])
        self.assertTrue(any(r.get("kind") == "superseded-spell" for r in self.read("review").values()))
        before = self.snapshot()
        self.build(day="2026-06-03")
        self.assertEqual(self.snapshot(), before)

    def test_separate_lineups_fifteen_days_apart_allow_a_transfer_without_a_conflict(self):
        self.lineup(1, "2026-01-16", [101])
        self.build()
        self.assertEqual(self.read("review"), {})
        spells = self.read("players")["IMP-000001"]["clubs"]
        self.assertEqual(spells[0]["to"], "2026-01-15")
        self.assertTrue(all(s["status"] == "confirmed" for s in spells))

    def test_current_registry_national_team_wins_over_historical_international_lineup(self):
        clubs = self.read("clubs")
        clubs["IMC-00004"] = {"id": "IMC-00004", "ids": {"feed": 51}, "national": True}
        self.put("identity/clubs.json", clubs)
        self.lineup(7, "2026-02-10", [101], team=51)
        self.build()
        self.assertEqual(self.read("players")["IMP-000001"]["national_team"], "IMC-00003")

    def test_dry_run_reports_only_totals_without_writes(self):
        before = self.snapshot()
        stream = io.StringIO()
        with patch.object(sys, "argv", ["map", "--archive", str(self.root), "--dry-run"]), contextlib.redirect_stdout(stream):
            players.main()
        self.assertTrue(all(type(value) is int for value in json.loads(stream.getvalue()).values()))
        self.assertEqual(self.snapshot(), before)


class Workflow(unittest.TestCase):
    def test_private_player_writes_have_their_own_opt_in_and_ci_runs_the_new_tests(self):
        flow = yaml.safe_load((ROOT / ".github/workflows/football-identity-map.yml").read_text())
        jobs = flow["jobs"]
        self.assertIn("test_football_player_map.py", str(jobs["test"]["steps"]))
        steps = jobs["map"]["steps"]
        player_steps = [s for s in steps if "replay_football_players.sh" in s.get("run", "")]
        replay = (ROOT/"scripts/replay_football_players.sh").read_text()
        self.assertIn("football_player_map.py", replay)
        self.assertIn("git add -- identity/players.json", replay)
        self.assertTrue(player_steps)
        for step in player_steps:
            self.assertIn("vars.FOOTBALL_IDENTITY_PLAYERS_ENABLED == 'true'", step["if"])
        all_runs = [s.get("run", "") for s in steps]
        self.assertLess(next(i for i, r in enumerate(all_runs) if "replay_football_players.sh" in r),
                        next(i for i, r in enumerate(all_runs) if "football_evidence_handoff.py publish" in r))
