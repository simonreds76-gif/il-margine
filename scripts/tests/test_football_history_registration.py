"""Offline, synthetic history batch. No private records or credentials needed."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_history_registration as history
import football_player_map as writer


class HistoryWriter(unittest.TestCase):
    def put(self, path, data):
        dst = self.root / path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(data), encoding="utf8")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.batch = self.root / "sample.gz"
        self.path = self.root / "identity/players.json"
        self.old = dict(id="IMP-000009", ids={"feed": 81}, name="Existing Player",
                        image={"saved": True, "version": "a", "blocked": True},
                        spellings=[], status="confirmed", clubs=[])
        self.put("identity/players.json", {self.old["id"]: self.old})
        self.put("identity/clubs.json", {})
        self.put("identity/review.json", {})
        self.put("registry/players.json", {})
        self.put("registry/state.json", {"squads": {}})
        (self.root / "identity/decisions.jsonl").write_bytes(b"")
        (self.root / "identity/verified-lineups.json.gz").write_bytes(gzip.compress(b"{}"))
        self.proposals = {"31": dict(name="René Test", starts=2, team="3", fixture="F",
                                     overlaps=[dict(id="p_test", name="Rene Test", match="m")]),
                          "20": dict(name="Second Player", starts=1, team="7", fixture="G", overlaps=[])}
        self.pin()
        size = patch.object(history, "BATCH_SIZE", 2)
        size.start()
        self.addCleanup(size.stop)

    def pin(self):
        data = dict(proposals_by_native=self.proposals, proposed=2, held_by_native={"51": {}},
                    held=1, retrospective_only=True, starter_slots=3)
        raw = gzip.compress(json.dumps(data).encode())
        self.batch.write_bytes(raw)
        pin = patch.object(history, "BATCH_SHA256", hashlib.sha256(raw).hexdigest())
        pin.start()
        self.addCleanup(pin.stop)

    def replay(self, apply=None):
        return history.register(self.root, self.batch, "2026-12-20", apply)

    def test_preview_then_apply_once_and_normal_replay_preserves_ids(self):
        old = self.path.read_bytes()
        check = self.replay()
        self.assertEqual(check["new"], 2)
        self.assertEqual(self.path.read_bytes(), old)
        self.replay(check["plan"])
        after = self.path.read_bytes()
        data = json.loads(after)
        self.assertEqual(data["IMP-000009"], self.old)
        self.assertEqual(data["IMP-000010"]["ids"], {"feed": 20})
        player = data["IMP-000011"]
        self.assertEqual(player["ids"], {"feed": 31})
        self.assertEqual(player["clubs"], [])
        self.assertEqual(player["status"], "confirmed")
        self.assertFalse(player["image"]["saved"])
        self.assertEqual(len(data), 3)
        self.assertEqual(self.replay()["existing"], 2)
        self.replay(self.replay()["plan"])
        self.assertEqual(self.path.read_bytes(), after)
        writer.build(self.root, as_of="2026-12-21")
        self.assertEqual(json.loads(self.path.read_bytes())["IMP-000011"], player)

    def test_new_claims_abort_the_entire_batch(self):
        for changes in (dict(name="Rene Test"), dict(ids={"feed":31}),
                        dict(ids={"feed":81, "pitchapi":"p_test"}),
                        dict(spellings=[dict(text="Rene Test", status="confirmed")])):
            with self.subTest(changes=changes):
                self.put("identity/players.json", {self.old["id"]: dict(self.old, **changes)})
                original = self.path.read_bytes()
                with self.assertRaises(ValueError):
                    self.replay()
                self.assertEqual(original, self.path.read_bytes())

    def test_no_overwrite_on_advance_between_preview_and_write(self):
        preview = self.replay()
        self.put("identity/players.json", {self.old["id"]: dict(self.old, updated="2026-12-21")})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.replay(preview["plan"])
        self.assertEqual(self.path.read_bytes(), original)

    def test_registry_and_manual_holds_win(self):
        self.put("registry/players.json", {"31": {"name": "Someone Else"}})
        with self.assertRaises(ValueError):
            self.replay()
        self.put("registry/players.json", {})
        self.put("identity/decisions.jsonl", dict(scope="atlas-portrait", action="hold", name="Rene Test"))
        with self.assertRaises(ValueError):
            self.replay()

    def test_modified_batch_and_held_ids_refused(self):
        self.batch.write_bytes(self.batch.read_bytes() + b"changed")
        with self.assertRaises(ValueError):
            self.replay()
        self.proposals["51"] = self.proposals.pop("20")
        self.pin()
        with self.assertRaises(ValueError):
            self.replay()

    def test_disputed_spelling_and_conflicting_secondary_id_are_held(self):
        self.put("identity/review.json", {"flag": dict(kind="spot-check", link=dict(
            entity="player", spelling="Rene Test", source="pitchapi"))})
        with self.assertRaises(ValueError):
            self.replay()
        self.put("identity/review.json", {})
        self.put("identity/players.json", {self.old["id"]: dict(self.old,
            name="Rene Test", ids={"feed": 31, "pitchapi": "p_other"})})
        with self.assertRaises(ValueError):
            self.replay()

    def test_reuse_matching_existing_record_and_preserve_serialized_old_data(self):
        previous = dict(self.old, name="Rene Test", ids={"feed": 31})
        self.put("identity/players.json", {self.old["id"]: previous})
        report = self.replay()
        self.assertEqual((report["existing"], report["new"]), (1, 1))
        self.replay(report["plan"])
        self.assertEqual(json.loads(self.path.read_bytes())[self.old["id"]], previous)

    def test_do_not_reuse_merged_ids_or_duplicate_names(self):
        self.put("identity/players.json", {self.old["id"]: dict(self.old, ids={"feed":31}, merged_into="IMP-000008")})
        with self.assertRaises(ValueError):
            self.replay()
        self.put("identity/players.json", {self.old["id"]: self.old})
        self.proposals["20"]["name"] = "Rene Test"
        self.pin()
        with self.assertRaises(ValueError):
            self.replay()
