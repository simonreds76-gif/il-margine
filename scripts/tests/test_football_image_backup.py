import base64
import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_image_backup as backup

BASE = "https://images.example/img/"

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 400


def body(doc):
    raw = json.dumps(doc).encode()
    return {"encoding": "gzip+base64", "sha256": hashlib.sha256(raw).hexdigest(),
            "body": base64.b64encode(gzip.compress(raw)).decode()}


def archive(root):
    base = root / "match-evidence-v1"
    lineups = {"event_id": 9, "lineup_status": "confirmed", "lineups": {
        "home": {"team_id": 10, "players": [{"id": 101, "name": "Home One"}, {"id": 102, "name": "Home Two"}]},
        "away": {"team_id": 20, "players": [{"id": 201, "name": "Away One"}]}}}
    stats = {"event_id": 9, "player_stats": [{"event_id": 9, "team_id": 20, "player_id": 202, "player_name": "Away Sub"},
                                              {"event_id": 9, "team_id": 10, "player_id": 101}]}
    for doc in (lineups, stats, {"event_id": 9, "incidents": [{"type": "goal"}]}):
        b = body(doc)
        path = base / "bodies" / b["sha256"][:2] / (b["sha256"] + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(b))
    pointer = base / "fixtures" / "9" / "current.json"
    pointer.parent.mkdir(parents=True)
    pointer.write_text(json.dumps({"fixture": {"id": 9, "league_id": 1, "home_team_id": 10, "away_team_id": 20}}))
    return root


class Ids(unittest.TestCase):
    def test_matches_supply_only_clubs_and_leagues(self):
        with tempfile.TemporaryDirectory() as folder:
            found = backup.ids_from_archive(archive(Path(folder)))
        self.assertEqual(found["league"], {1: ""})
        self.assertEqual(sorted(found["team"]), [10, 20])
        self.assertEqual(found["player"], {})

    def test_a_body_that_fails_its_checksum_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            root = archive(Path(folder))
            bad = next(p for p in (root/"match-evidence-v1/bodies").glob("*/*.json") if "lineups" in backup.decoded(p))
            doc=body({"lineups":{"home":{"team_id":30,"players":[]}}})
            doc["sha256"]="0"*64
            bad.write_text(json.dumps(doc))
            self.assertNotIn(30,backup.ids_from_archive(root)["team"])

    def test_blocked_records_do_not_trigger_new_backup_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            root=archive(Path(folder))
            (root/"identity").mkdir()
            (root/"identity/clubs.json").write_text(json.dumps({"IMC-00001":{"ids":{"feed":10},"image":{"blocked":True}}}))
            self.assertNotIn(10,backup.ids_from_archive(root)["team"])



class Save(unittest.TestCase):
    def get(self, missing=()):
        calls = []

        def fetch(url):
            calls.append(url)
            kind, ident = url.split("/img/")[1].split("/")[:2]
            if int(ident) in missing:
                return 200, {"X-Image-Missing": "1", "Content-Type": "image/png"}, b"\x89PNG"
            return 200, {"Content-Type": "image/webp"}, PNG
        return fetch, calls

    def test_new_images_are_saved_once_with_an_index_and_missing_ones_are_not(self):
        ids = {"team": {10: "", 20: ""}, "league": {1: ""}, "player": {101: "Home One", 202: "Away Sub"}}
        fetch, calls = self.get(missing={202})
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            report = backup.save_images(ids, fetch, out, now="2026-12-06T22:00:00Z", pause=0, base=BASE)
            self.assertEqual(report, dict(requested=5, saved=4, missing=1, kept=0, failed=0, stopped=None))
            self.assertTrue((out / "images" / "player" / "101.webp").read_bytes() == PNG)
            self.assertFalse(list((out / "images" / "player").glob("202.*")))
            index = json.loads((out / "images" / "index.json").read_text())
            self.assertEqual(index["player"]["101"]["name"], "Home One")
            self.assertEqual(index["player"]["101"]["sha256"], hashlib.sha256(PNG).hexdigest())
            self.assertEqual(index["player"]["202"]["missing_checked"], "2026-12-06T22:00:00Z")
            self.assertTrue(any("sor=true" in url for url in calls if "/player/" in url))
            calls.clear()
            again = backup.save_images(ids, fetch, out, now="2026-12-07T22:00:00Z", pause=0, base=BASE)
            self.assertEqual((again["kept"], calls), (5, []))
            week = backup.save_images(ids, fetch, out, now="2026-12-14T22:00:00Z", pause=0, base=BASE)
            self.assertEqual((week["kept"], calls), (4, [BASE + "player/202/?sor=true"]))

    def test_a_run_stops_at_its_request_limit(self):
        ids = {"team": {i: "" for i in range(1, 9)}, "league": {}, "player": {}}
        fetch, calls = self.get()
        with tempfile.TemporaryDirectory() as folder:
            report = backup.save_images(ids, fetch, Path(folder), now="2026-12-06T22:00:00Z", pause=0, max_requests=3, base=BASE)
        self.assertEqual((report["requested"], report["stopped"]), (3, "request limit"))

    def test_a_refused_or_non_image_answer_is_counted_not_saved(self):
        ids = {"team": {10: ""}, "league": {}, "player": {}}
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            report = backup.save_images(ids, lambda url: (503, {}, b""), out, now="2026-12-06T22:00:00Z", pause=0, base=BASE)
            self.assertEqual(report["failed"], 1)
            report = backup.save_images(ids, lambda url: (200, {"Content-Type": "text/html"}, b"<html>"), out,
                                        now="2026-12-06T22:00:00Z", pause=0, base=BASE)
            self.assertEqual(report["failed"], 1)
            self.assertFalse(list((out / "images").glob("team/*")))


class Registry(unittest.TestCase):
    def test_every_player_and_club_in_the_master_list_is_included_not_only_those_who_played(self):
        with tempfile.TemporaryDirectory() as folder:
            root = archive(Path(folder))
            reg = root / "registry"
            reg.mkdir()
            (reg / "players.json").write_text(json.dumps({
                "777": {"name": "Long Injured", "team_id": 30}, "778": {"name": "Serie B Man", "team_id": 40},
                "779": {"name": "Only National", "national_team_id": 900}, "101": {"name": "Home One"}}))
            (reg / "teams.json").write_text(json.dumps({"30": {"name": "Top Club", "league_id": 3},
                                                        "40": {"name": "Other Club", "league_id": 2}}))
            (reg / "state.json").write_text(json.dumps({"leagues": [{"id": 2, "name": "Serie B", "country": "italy"},
                                                                    {"id": 3, "name": "Serie A", "country": "italy"}]}))
            state=json.loads((reg/"state.json").read_bytes())
            state.update(teams={"3":{"clubs":[{"id":30}]}},worldcup={"ids":[901]})
            (reg/"state.json").write_text(json.dumps(state))
            for folder,team,players in (("squads",30,[(777,"Long Injured")]),("worldcup",901,[(780,"Final squad")]),("worldcup",900,[(779,"Old selection")])):
                (reg/folder).mkdir(exist_ok=True)
                (reg/folder/f"{team}.json").write_text(json.dumps([{"id":i,"name":n} for i,n in players]))
            (reg/"worldcup/901.json").write_text(json.dumps([
                dict(id=778, player_id=780, team_id=901, status="official", name="Final squad"),
                dict(id=999, player_id=None, team_id=901, status="official"),
                dict(id=780, player_id=778, team_id=901, status="preliminary"),
                dict(id=777, player_id=779, team_id=900, status="official")]))
            found = backup.ids_from_archive(root)
        # Photos for the top five leagues and World Cup squads; every league's badges and logos.
        self.assertEqual(found["player"][777], "Long Injured")
        self.assertEqual(found["player"], {777:"Long Injured",780:"Final squad"})
        self.assertNotIn(778, found["player"])
        self.assertIn(30, found["team"])
        self.assertIn(40, found["team"])
        self.assertIn(2, found["league"])


if __name__ == "__main__":
    unittest.main()
