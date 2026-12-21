from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from football_portrait_decisions import apply_fixture_spellings, load
from football_pitchapi_map import Links


def player(name, club):
    return {"name": name, "status": "confirmed",
            "clubs": [{"club": club, "from": "2026-12-01", "status": "confirmed"}], "spellings": []}


class VerifiedFixtureSpellingTests(unittest.TestCase):
    def setUp(self):
        self.home, self.away = "IMC-00001", "IMC-00002"
        self.pid = "IMP-000003"
        self.people = {self.pid: player("Roberto Fernández", self.home),
                       "IMP-000004": player("Marcos Fernández", self.home)}
        self.clubs = {self.home: {"name": "Espanyol", "status": "confirmed", "spellings": []},
                      self.away: {"name": "Celta", "status": "confirmed", "spellings": []}}
        self.row = dict(scope="fixture-spelling", source="statshub", club_id=self.home, player_id=self.pid,
                        spelling="R. Fernández", date="2026-12-14",
                        evidence=dict(fixture="123", kickoff="2026-12-14T20:00:00Z",
                                      opponent=self.away, side="home", reference="saved-board"))

    def test_ledger_promotion_is_club_scoped_and_idempotent(self):
        import json
        with TemporaryDirectory() as scratch:
            path = Path(scratch)/"decisions.jsonl"
            path.write_text(json.dumps(self.row), encoding="utf-8")
            _, _, decisions = load(path, self.clubs)
        self.people[self.pid]["spellings"].append({
            "text": "R. Fernández", "source": "statshub", "status": "probable", "automatic": True})
        for _ in range(2):
            apply_fixture_spellings(decisions, self.people, self.clubs, "2026-12-15")
        spelling, = self.people[self.pid]["spellings"]
        self.assertEqual((spelling["text"], spelling["club"], spelling["status"]),
                         ("R. Fernández", self.home, "confirmed"))
        self.assertNotIn("ids", self.people[self.pid])

    def test_rejects_different_confirmed_owner_at_the_same_club(self):
        self.people["IMP-000004"]["spellings"] = [
            {"text": "R. Fernandez", "source": "statshub", "club": self.home, "status": "confirmed"}]
        with self.assertRaisesRegex(ValueError, "conflicts"):
            apply_fixture_spellings([self.row], self.people, self.clubs, "2026-12-15")

    def test_verified_spelling_beats_its_log_copy_only_at_the_approved_club(self):
        from copy import deepcopy
        from football_public_export import exported

        person = self.people[self.pid]
        person.update(id=self.pid, links={"pitchapi": {"status": "probable"}, "logs": {"status": "probable"}})
        log = dict(source="logs", managed_by="pitchapi", automatic=True, rule="id-bridge",
                   text="R. Fernández", status="probable")
        person["spellings"] = [log, dict(log, source="pitchapi", rule="same-match-lineup")]
        decision = dict(self.row, source="pitchapi")
        apply_fixture_spellings([decision], self.people, self.clubs, "2026-12-15")

        def project():
            return exported({"clubs": self.clubs}, "players", self.pid, person)["spellings"]

        prior = deepcopy(person)
        proof, = project()
        self.assertEqual((proof["text"], proof["club"], proof["status"]),
                         (log["text"], self.home, "confirmed"))
        self.assertEqual(person, prior)
        person["clubs"].append({"club": self.away, "status": "confirmed", "from": "2026-12-16"})
        self.assertEqual({(s["club"], s["status"]) for s in project()},
                         {(self.home, "confirmed"), (self.away, "probable")})

    def test_no_suppression_of_holds_or_unrelated_evidence(self):
        from football_public_export import exported

        person = self.people[self.pid]
        person["id"] = self.pid
        apply_fixture_spellings([dict(self.row, source="pitchapi")], self.people, self.clubs, "2026-12-15")
        log = dict(source="logs", managed_by="pitchapi", automatic=True, rule="id-bridge",
                   text="R. Fernández", status="probable")
        for change in (dict(status="review"), dict(text="R Fernandez"), dict(automatic=False),
                       dict(managed_by="other"), dict(source="statshub"), dict(club=self.away)):
            with self.subTest(change=change):
                person["spellings"][1:] = [dict(log, **change)]
                rows = exported({"clubs": self.clubs}, "players", self.pid, person)["spellings"]
                self.assertEqual(len(rows), 2)
        person["spellings"][1:] = [log]
        independent = dict(log, source="bet365", club=self.home, rule="name-club-date")
        person["spellings"].append(independent)
        rows = exported({"clubs": self.clubs}, "players", self.pid, person)["spellings"]
        self.assertEqual(len(rows), 3, "Independent evidence must leave the original export intact")
        person["spellings"].pop()
        for source in ("logs", "pitchapi"):
            person["links"] = {source: {"status": "review"}}
            rows = exported({"clubs": self.clubs}, "players", self.pid, person)["spellings"]
            self.assertEqual(len(rows), 2)
            self.assertIn("review", {s["status"] for s in rows})

    def test_club_spelling_confirms_only_the_verified_club(self):
        club = {k: v for k, v in self.row.items() if k != "player_id"}
        club.update(source="fixture-club-name", spelling="RC Espanyol")
        apply_fixture_spellings([club], self.people, self.clubs, "2026-12-15")
        self.assertEqual(self.clubs[self.home]["spellings"][0]["status"], "confirmed")
        self.assertFalse(self.clubs[self.away]["spellings"])

    def test_bad_dated_player_association_is_rejected(self):
        self.people[self.pid]["clubs"][0]["from"] = "2026-12-15"
        with self.assertRaisesRegex(ValueError, "dated club"):
            apply_fixture_spellings([self.row], self.people, self.clubs, "2026-12-15")

    def test_missing_hyphen_only_promotes_the_reviewed_club_spelling(self):
        target = self.people[self.pid]
        target["name"] = "Morgan Gibbs-White"
        row = dict(self.row, source="pitchapi", spelling="morgan gibbs white")
        apply_fixture_spellings([row], self.people, self.clubs, "2026-12-15")
        alias, = target["spellings"]
        self.assertEqual((alias["text"], alias["club"], alias["status"]),
                         ("morgan gibbs white", self.home, "confirmed"))
        self.assertEqual(target["name"], "Morgan Gibbs-White")


class StarterEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.day = "2026-11-23"
        self.kickoff = self.day + "T19:45:00Z"
        self.pid, self.club, self.opp = "IMP-000001", "IMC-00001", "IMC-00002"
        def linked(key):
            return dict(status="confirmed", ids=dict(pitchapi=key),
                        links=dict(pitchapi=dict(status="confirmed")))
        self.clubs = {self.club: linked("t_a"), self.opp: linked("t_b")}
        self.people = {self.pid: dict(linked("p_a"), name="Gustavo Varela")}
        self.people[self.pid]["ids"]["feed"] = 42
        self.proof = dict(scope="fixture-starter", date=self.day, club_id=self.club,
                          player_id=self.pid, source="pitchapi", source_id="p_a",
                          evidence=dict(fixture="m_a", side="home", opponent=self.opp,
                                        kickoff=self.kickoff, shirt="9", reference="saved sheet"))
        self.player = dict(id="p_a", name="Gustavo Varela", no="9")
        self.home = dict(confirmed=True, starters=[self.player])
        self.away = dict(confirmed=True, starters=[dict(id="p_b", name="Other")])
        self.match = dict(id="m_a", status="finished", date=self.day, time_utc=self.kickoff,
                          home=dict(id="t_a"), away=dict(id="t_b"),
                          lineups=dict(home=self.home, away=self.away))

    def observed(self, day="2026-12-20", copies=1):
        from football_portrait_decisions import reviewed_starters
        return reviewed_starters([self.proof], self.people, self.clubs, [self.match]*copies, day)

    def test_reviewed_starter_opens_spell_on_actual_day_only(self):
        from football_player_map import fold_spells
        import json
        with TemporaryDirectory() as scratch:
            path = Path(scratch)/"decisions.jsonl"
            path.write_text(json.dumps(self.proof), encoding="utf-8")
            self.assertEqual(load(path, self.clubs)[2], [self.proof])
        events = self.observed()
        self.assertEqual(events, {(self.day, 42, self.club, "line-up")})
        self.assertFalse(self.observed("2026-11-22"))
        rows = [(d, club, how) for d, _, club, how in events]
        spells, _, _ = fold_spells(self.pid, rows + [("2026-11-29", self.club, "line-up")], {})
        self.assertEqual((spells[0]["from"], spells[0]["status"]), (self.day, "confirmed"))
        review = {}
        fold_spells(self.pid, rows + [("2026-11-25", self.opp, "line-up")], review)
        self.assertTrue(review)

    def test_reject_unverified_or_contradictory_starters(self):
        self.assertFalse(self.observed(copies=0))
        self.assertFalse(self.observed(copies=2))
        for obj, field, value in [
            (self.home, "confirmed", False), (self.away, "confirmed", False),
            (self.home, "starters", []), (self.away, "starters", [self.player]),
            (self.player, "no", "8"), (self.player, "name", "Someone Else"),
            (self.match, "status", "scheduled"), (self.match, "id", "other"),
            (self.match, "time_utc", self.day + "T20:00:00Z"), (self.match["away"], "id", "t_c"),
            (self.people[self.pid]["links"]["pitchapi"], "status", "probable"),
            (self.clubs[self.club]["links"]["pitchapi"], "status", "review"),
            (self.proof, "source_id", "p_b")]:
            with self.subTest(field=field, value=value):
                original = obj[field]
                obj[field] = value
                self.assertFalse(self.observed())
                obj[field] = original

    def test_sheet_date_and_starter_must_match_the_decision(self):
        self.match["date"] = "2026-11-24"
        self.assertFalse(self.observed())
        self.match["date"] = self.day
        self.away["subs"] = [self.player]
        self.assertFalse(self.observed())
        self.away["subs"] = []
        self.home["starters"].append(dict(self.player, id="p_other"))
        self.assertFalse(self.observed())


class EncodedSpellingTests(unittest.TestCase):
    pid = "IMP-000003"

    def test_ingest_decodes_encoded_spelling_and_keeps_old_dates(self):
        r = {"id": self.pid, "ids": {}, "spellings": [
             {"text": "Luke O&#039;Nien", "first_seen": "2026-12-10", "last_seen": "2026-12-10",
              "source": "logs", "managed_by": "pitchapi", "automatic": True, "status": "confirmed"}]}
        links = Links({self.pid: r})
        links.spelling(self.pid, "logs", "Luke O&#039;Nien", "2026-12-15", "confirmed", "id-bridge", undated=True)
        links.finish()
        spelling, = r["spellings"]
        self.assertEqual(spelling["text"], "Luke O'Nien")
        self.assertEqual(spelling["first_seen"], "2026-12-10")
        self.assertEqual(spelling["last_seen"], "2026-12-10")
