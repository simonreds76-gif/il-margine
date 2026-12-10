"""Exercise the gated Bet365 spelling import through the combined private writer."""
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import football_player_map as writer


class Bet365Names(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "archive"
        self.gold = self.root / "gold"
        self.scorers = self.archive / "prices/oddsdirect-bet365/state/scorers.json"
        self.put(self.archive / "identity/leagues.json", {
            "L1": {"name":"Premier League", "country":"england", "ids":{"feed":1}},
            "L2": {"name":"Premier League", "country":"elsewhere", "ids":{"feed":2}},
        })
        self.put(self.archive / "identity/clubs.json", {
            key: {"id":key, "ids":{"feed":feed}, "name":name, "current_league":league,
                  "national":False, "status":"confirmed", "spellings":[]}
            for key, feed, name, league in [("C1",10,"North","L1"),("C2",20,"South","L1"),
                                            ("C3",30,"North","L2")]
        })
        self.put(self.archive/"registry/state.json", {"squads":{"10":"2026-12-01T12:00:00Z",
                                                                "20":"2026-12-01T12:00:00Z"}})
        self.put(self.archive/"registry/players.json", {"101":{"name":"Álex Jones"}, "102":{"name":"Sam West"}})
        self.put(self.archive/"registry/squads/10.json", [{"id":101}])
        self.put(self.archive/"registry/squads/20.json", [{"id":102}])
        self.put(self.archive/"bets/settled-history.json", {"untouched":True})
        pitch = self.gold/"data/goalscorer/pitchapi"
        self.put(pitch/"crosswalk.json", {"epl":{"players":{}, "teams":{}, "conflicts":[]}})
        month = pitch/"epl/2026-12.json.gz"
        month.parent.mkdir()
        month.write_bytes(gzip.compress(b'{"matches":{}}'))
        self.fixture = {"fixture_id":"abc", "competition":"England Premier League",
                        "home":"North FC", "away":"South", "kickoff":"2026-12-12T16:00:00Z",
                        "captured_at":"2026-12-09T10:00:00Z", "players":[
                            {"name":"Alex Jones","team":"home","odds":81.12345,"extra":"private-marker"},
                            {"name":"Sam West","team":"","odds":81.12345}]}
        self.save([self.fixture])

    def put(self, path, data):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def save(self, fixtures):
        self.put(self.scorers, {"source":"oddsdirect_bet365","bookmaker":"Bet365","market":"anytime_goalscorer",
                                "fixtures":fixtures})

    def read(self, name):
        return json.loads((self.archive/"identity"/(name + ".json")).read_bytes())

    def snapshot(self):
        return {p.relative_to(self.root):p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def build(self, dry=False, day="2026-12-10"):
        return writer.build(self.archive, day, dry, self.gold, bet365=True)

    def aliases(self, kind="players"):
        return [(key, s) for key,r in self.read(kind).items() for s in r["spellings"] if s["source"] == "bet365"]

    def open_players(self):
        return [r for r in self.read("review").values() if r["kind"] == "bet365-player"
                and r["status"] != "resolved"]

    def test_real_entry_point_dry_run_dates_redaction_country_and_missing_side(self):
        before = self.snapshot()
        expected = self.build(dry=True)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.build(), expected)
        self.assertEqual(expected["review_items"], sum(expected["review_by_kind"].values()))
        self.assertEqual(expected["bet365_fixtures"], 1)
        self.assertEqual(expected["bet365_player_spellings"], 1)
        self.assertEqual(expected["review_by_kind"]["bet365-player"], 1)
        [(pid, s)] = self.aliases()
        self.assertEqual(pid, "IMP-000001")
        self.assertEqual([s[k] for k in ("text","club","status","first_seen","last_seen")],
                         ["Alex Jones","C1","probable","2026-12-09","2026-12-09"])
        self.assertTrue(s["automatic"])
        self.assertEqual({k for k,s in self.aliases("clubs")}, {"C1","C2"})
        self.assertEqual(self.open_players()[0]["text"], "Sam West")
        self.assertEqual(self.open_players()[0]["reason"], "missing-side")
        after = self.snapshot()
        for key, body in before.items():
            if "identity" not in key.parts:
                self.assertEqual(after[key], body)
        for key, body in after.items():
            if "identity" in key.parts:
                raw = gzip.decompress(body) if key.suffix == ".gz" else body
                for token in (b"private-marker", b"81.12345", b'"odds"'):
                    self.assertNotIn(token, raw)
        self.build(day="2026-12-11")
        self.assertEqual(after, self.snapshot())

    def test_rotating_snapshot_preserves_dates_replays_ambiguity_and_closes_a_corrected_name(self):
        self.build()
        self.fixture["captured_at"] = "2026-12-10T14:00:00Z"
        self.fixture["players"][1]["team"] = "away"
        self.save([self.fixture])
        self.build()
        names = {s["text"]:s for _,s in self.aliases()}
        self.assertEqual(names["Alex Jones"]["first_seen"], "2026-12-09")
        self.assertEqual(names["Alex Jones"]["last_seen"], "2026-12-10")
        self.assertEqual(names["Sam West"]["first_seen"], "2026-12-10")
        self.assertEqual(self.open_players(), [])
        self.save([])
        self.build(day="2026-12-11")
        self.assertEqual(names, {s["text"]:s for _,s in self.aliases()})
        self.put(self.archive/"registry/players.json", {"101":{"name":"Álex Jones"},"102":{"name":"Sam West"},
                                                       "103":{"name":"Alex Jones"}})
        self.put(self.archive/"registry/squads/10.json", [{"id":101},{"id":103}])
        self.build(day="2026-12-11")
        self.assertEqual([s["text"] for _,s in self.aliases()], ["Sam West"])
        [held] = self.open_players()
        self.assertEqual(held["candidates"], ["IMP-000001","IMP-000003"])
        self.assertEqual(held["kickoff"], self.fixture["kickoff"])

    def test_price_row_is_never_lineup_evidence_and_wrong_club_and_date_are_held(self):
        self.fixture["kickoff"] = "2026-11-30T16:00:00Z"
        self.fixture["captured_at"] = "2026-11-30T09:00:00Z"
        self.fixture["players"] = [{"name":"Alex Jones","team":"home"},{"name":"Sam West","team":"home"},
                                   {"name":"A. Jones","team":"home"}]
        self.save([self.fixture])
        self.build()
        self.assertEqual(self.aliases(), [])
        self.assertEqual(len(self.open_players()), 3)

    def test_duplicate_selections_opposing_claims_and_reordered_evidence(self):
        original = self.fixture["players"][0]
        self.fixture["players"] = [original, dict(original), dict(original, team="away")]
        self.save([self.fixture])
        self.build()
        self.assertEqual(self.aliases(), [])
        self.assertTrue(all(r["reason"] == "conflicting-sides" for r in self.open_players()))
        self.assertTrue(self.open_players())
        after = self.snapshot()
        self.fixture["players"].reverse()
        self.save([self.fixture])
        self.build()
        self.assertEqual(self.read("review"), json.loads(after[Path("archive/identity/review.json")]))

    def test_other_bookmaker_or_missing_input_cannot_overwrite_the_map(self):
        self.build()
        self.put(self.scorers, {"source":"other", "bookmaker":"other", "fixtures":[]})
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.build()
        self.assertEqual(self.snapshot(), before)
        self.scorers.unlink()
        before = self.snapshot()
        with self.assertRaises(FileNotFoundError):
            self.build()
        self.assertEqual(self.snapshot(), before)

    def test_workflow_gates_the_import_and_stages_only_identity_evidence(self):
        flow = yaml.safe_load((ROOT/".github/workflows/football-identity-map.yml").read_text())
        steps = flow["jobs"]["map"]["steps"]
        step = next(s for s in steps if "replay_football_players.sh" in s.get("run",""))
        replay = (ROOT/"scripts/replay_football_players.sh").read_text()
        self.assertIn("--bet365-scorers",replay)
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",step["if"])
        self.assertIn("/prices/oddsdirect-bet365/state/scorers.json",replay)
        self.assertIn("identity/bet365-scorer-evidence.json.gz",replay)
        self.assertNotIn("git add -- prices",replay)
        self.assertIn("test_football_bet365_names.py",str(flow["jobs"]["test"]))

    def test_hsv_typo_is_only_a_review_suggestion_for_the_club_on_the_fixture_date(self):
        clubs = self.read("clubs")
        clubs["C1"]["name"] = "Hamburger SV"
        self.put(self.archive/"identity/clubs.json", clubs)
        self.put(self.archive/"registry/players.json", {"101":{"name":"Fábio Vieira"},
                                                       "102":{"name":"Fabio Viera"}})
        self.fixture["home"] = "Hamburger SV"
        self.fixture["players"] = [{"name":"Fabio Viera","team":"home"}]
        self.save([self.fixture])
        self.build()
        [item] = self.open_players()
        self.assertEqual(item["reason"], "no-dated-match")
        self.assertEqual(item["candidates"], [])
        self.assertEqual(item["suggestions"][0], "IMP-000001")
        self.assertEqual(self.aliases(), [])

    def test_missing_fixture_teams_hold_names_without_interrupting_other_fixtures(self):
        incomplete = dict(self.fixture, fixture_id="missing", home="", away="")
        self.save([incomplete, self.fixture])
        report = self.build()
        self.assertEqual(report["bet365_fixtures"], 2)
        self.assertEqual(report["review_by_kind"]["bet365-club"], 2)
        self.assertEqual(report["bet365_player_spellings"], 1)
        self.assertEqual(len([r for r in self.open_players() if r["fixture"] == "missing"]), 2)

    def test_two_spellings_for_different_people_on_different_dates_at_same_club_are_held(self):
        import football_bet365_names as importer
        _, games = importer.observe(self.archive, "2026-12-10")
        later = dict(games["abc"], kickoff="2027-01-12T16:00:00Z")
        people = {key:{"name":"Alex Jones","ids":{"feed":feed},"status":"confirmed","spellings":[],
                       "clubs":[{"club":"C1","from":start,"to":end,"status":"confirmed"}]}
                  for key, feed, start, end in [("P1",1,"2026-12-01","2026-12-31"),("P2",2,"2027-01-01",None)]}
        review = {}
        importer.add_spellings(self.gold, dict(games,later=later), people, self.read("clubs"), self.read("leagues"),
                               {}, review, "2027-01-12")
        self.assertFalse(any(row["spellings"] for row in people.values()))
        held = [r for r in review.values() if r["kind"] == "bet365-player" and r["text"] == "Alex Jones"]
        self.assertEqual(len(held), 1)
        self.assertEqual((held[0]["candidates"], held[0]["fixtures"]), (["P1","P2"], ["abc","later"]))

    def test_a_recurring_unmatched_name_is_one_review_item_across_fixtures(self):
        week2 = dict(self.fixture, fixture_id="def", kickoff="2026-12-19T16:00:00Z",
                     captured_at="2026-12-10T09:00:00Z")
        for game in (self.fixture, week2):
            game["players"] = [{"name":"A. Jones","team":"home"}, {"name":"Sam West","team":"away"}]
        self.save([self.fixture, week2])
        self.build()
        [item] = self.open_players()
        self.assertEqual((item["text"], item["reason"], item["fixtures"]), ("A. Jones", "no-dated-match", ["abc","def"]))
        self.assertEqual((item["fixture"], item["kickoff"]), ("def", "2026-12-19T16:00:00Z"))
        self.save([week2])
        before = self.snapshot()
        self.build(day="2026-12-11")
        self.assertEqual(self.snapshot(), before)

    def test_an_unknown_club_spelling_holds_one_club_item_and_one_item_per_name(self):
        week2 = dict(self.fixture, fixture_id="def", kickoff="2026-12-19T16:00:00Z")
        for game in (self.fixture, week2):
            game["home"] = "Nowhere Town"
            game["players"] = [{"name":"Alex Jones","team":"home"}]
        self.save([self.fixture, week2])
        self.build()
        review = self.read("review").values()
        clubs = [r for r in review if r["kind"] == "bet365-club" and r["status"] != "resolved"]
        self.assertEqual([(r["text"], r["fixtures"]) for r in clubs], [("Nowhere Town", ["abc","def"])])
        [item] = self.open_players()
        self.assertEqual((item["reason"], item["fixtures"]), ("unresolved-club", ["abc","def"]))

    def test_a_malformed_fixture_or_name_is_held_without_stopping_the_rest(self):
        bad = [dict(self.fixture, fixture_id="t", captured_at="2026-12-09 10:00"),
               dict(self.fixture, fixture_id="c", competition="Bad/League"),
               {"competition":"England Premier League", "players":[]},
               dict(self.fixture, fixture_id="n", players=[{"name":"A/B","team":"home","odds":81.12345},
                                                            {"name":"Sam West","team":"away"}])]
        self.save(bad + [self.fixture])
        report = self.build()
        self.assertEqual(report["bet365_fixtures"], 2)
        self.assertIn("Alex Jones", [s["text"] for _, s in self.aliases()])
        held = sorted((r["fixture"], r["reason"]) for r in self.read("review").values()
                      if r["kind"] == "bet365-fixture" and r["status"] == "review")
        self.assertEqual(held, [("c","bad-fixture"), ("n","bad-name"), ("t","bad-time"), ("unknown","missing-reference")])
        raw = (self.archive/"identity/review.json").read_bytes()
        for token in (b"A/B", b"Bad/League", b"81.12345", b'"odds"'):
            self.assertNotIn(token, raw)
        self.save([self.fixture])
        self.build()
        self.assertTrue(all(r["status"] == "resolved" for r in self.read("review").values()
                            if r["kind"] == "bet365-fixture"))

    def test_a_malformed_later_copy_keeps_the_saved_evidence_for_that_fixture(self):
        self.build()
        aliases = self.aliases()
        self.save([dict(self.fixture, captured_at="2026-12-10T10:00:00Z", kickoff="soon")])
        self.build()
        self.assertEqual(self.aliases(), aliases)
        [item] = [r for r in self.read("review").values() if r["kind"] == "bet365-fixture"]
        self.assertEqual((item["fixture"], item["reason"], item["status"]), ("abc", "bad-time", "review"))
