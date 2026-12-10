import gzip
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


def git(path, *args):
    return subprocess.check_output(["git", "-C", path, *args])


class Handoff(unittest.TestCase):
    def setUp(self):
        self.handoff = importlib.import_module("football_evidence_handoff")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.remote = self.root / "private.git"
        git(self.root, "init", "--bare", "-b", "main", self.remote)
        self.archive = self.root / "archive"
        git(self.root, "clone", self.remote, self.archive)
        self.folder = self.root / "finished"
        self.folder.mkdir()
        self.fixture = {"id":"1","kickoff":"2026-12-01T12:00:00+00:00","home":"IMC-00001","away":"IMC-00002",
                        "sheet":{"IMC-00001":[[12,"A Player"]],"IMC-00002":[]},
                        "kit":{"IMC-00001":[["A Player","F",11]],"IMC-00002":[]}}
        self.data = {"version":1,"names":[],"fixtures":[],"paddy_boards":[],"pitchapi_fixtures":[self.fixture]}
        self.save()

    def save(self, day=10):
        self.payload = gzip.compress(json.dumps(self.data).encode(), mtime=0)
        self.digest = hashlib.sha256(self.payload).hexdigest()
        (self.folder / "prop-name-evidence.json.gz").write_bytes(self.payload)
        (self.folder / "report.json").write_text(json.dumps({
            "evidence_sha256":self.digest, "integrity":"ok","source_main_commit":"a"*40,
            "as_of":f"2026-12-{day}T12:00:00+00:00"}))

    def stage(self):
        return self.handoff.stage(self.folder, self.root, str(self.remote))

    def test_changed_only_private_inbox_round_trip_preserves_unrelated_files(self):
        (self.folder / "joined_offers.csv.gz").write_bytes(b"private prices")
        self.assertFalse(self.handoff.receive(self.archive))
        self.assertTrue(self.stage())
        names = git(self.remote, "ls-tree", "-r", "--name-only", self.handoff.INBOX).decode().splitlines()
        self.assertEqual(set(names), {"prop-name-evidence.json.gz","receipt.json"})
        tip = git(self.remote, "rev-parse", self.handoff.INBOX)
        self.assertFalse(self.stage())
        self.assertEqual(git(self.remote,"rev-parse",self.handoff.INBOX),tip)
        (self.archive/"identity").mkdir(exist_ok=True)
        (self.archive/"identity/manual.json").write_text("retain")
        self.assertTrue(self.handoff.receive(self.archive))
        self.assertEqual((self.archive/"identity/prop-name-evidence.json.gz").read_bytes(),self.payload)
        self.assertEqual(json.loads((self.archive/"identity/pc-evidence-receipt.json").read_bytes())["sha256"],self.digest)
        self.assertFalse(self.handoff.receive(self.archive))
        self.assertEqual((self.archive/"identity/manual.json").read_text(),"retain")
        self.assertFalse(git(self.remote,"ls-remote",self.remote,"refs/heads/main"))

    def test_invalid_checksum_or_price_data_never_enters_private_inbox(self):
        (self.folder/"prop-name-evidence.json.gz").write_bytes(b"broken")
        with self.assertRaises(ValueError): self.stage()
        for key, value in (("odds",[2.8]), ("kit",{"IMC-00001":[["A",{"price":2.8},3]]})):
            with self.subTest(key=key):
                original=dict(self.fixture)
                self.fixture[key]=value
                self.save()
                with self.assertRaises(ValueError): self.stage()
                self.fixture.clear()
                self.fixture.update(original)
        self.data["names"]=[{"source":"paddy-power","event":"e1","name":"A","priced_markets":[{"price":2}]}]
        self.save()
        with self.assertRaises(ValueError): self.stage()
        self.assertFalse(git(self.remote,"branch","--list").strip())

    def test_remote_checksum_is_checked_before_replacing_local_projection(self):
        self.stage()
        git(self.archive,"fetch","origin",self.handoff.INBOX)
        git(self.archive,"checkout","--detach","FETCH_HEAD")
        (self.archive/"prop-name-evidence.json.gz").write_bytes(b"corrupt")
        git(self.archive,"add","prop-name-evidence.json.gz")
        git(self.archive,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","Damaged transfer")
        git(self.archive,"push","origin","HEAD:refs/heads/"+self.handoff.INBOX)
        with self.assertRaises(ValueError): self.handoff.receive(self.archive)
        self.assertFalse((self.archive/"identity/pc-evidence-receipt.json").exists())

    def test_older_finished_build_does_not_replace_a_newer_projection(self):
        self.stage()
        self.fixture["id"]="2"
        self.save(day=11)
        self.assertTrue(self.stage())
        newest=self.payload
        self.fixture["id"]="1"
        self.save(day=10)
        self.assertFalse(self.stage())
        self.handoff.receive(self.archive)
        self.assertEqual((self.archive/"identity/prop-name-evidence.json.gz").read_bytes(),newest)

    def test_unchanged_newer_build_prevents_late_older_upload(self):
        self.stage()
        self.handoff.receive(self.archive)
        applied = (self.archive / "identity/pc-evidence-receipt.json").read_bytes()
        original = self.payload
        blob = self.handoff.INBOX + ":prop-name-evidence.json.gz"
        original_blob = git(self.remote, "rev-parse", blob)
        self.save(day=12)
        self.assertFalse(self.stage())
        self.assertFalse(self.handoff.receive(self.archive))
        self.assertEqual(applied, (self.archive / "identity/pc-evidence-receipt.json").read_bytes())
        self.fixture["id"] = "stale"
        self.save(day=11)
        self.assertFalse(self.stage())
        self.assertEqual(git(self.remote, "rev-parse", blob), original_blob)
        self.assertEqual(git(self.remote, "show", blob), original)

    def test_resend_verifies_completed_build_and_main_provenance_first(self):
        import fable_dataset as dataset
        from types import SimpleNamespace
        opts = SimpleNamespace(archive=self.archive, warehouse=self.root / "db", native_source="test",
                               folder=self.folder.resolve(), require_main="b"*40)
        report = json.loads((self.folder / "report.json").read_bytes())
        report["private_archive"] = "c"*40
        (self.folder / "report.json").write_text(json.dumps(report))
        with patch.object(dataset, "BUILD_SCRATCH", self.root), patch.object(dataset, "checked_main_revision") as main, patch.object(dataset, "verify_build") as verify, \
                patch.object(dataset, "revision", return_value="c"*40), patch.object(subprocess,"run") as ancestor, \
                patch.object(dataset, "send_evidence") as send:
            verify.side_effect = ValueError("invalid build")
            with self.assertRaises(ValueError):
                dataset.resend_verified(opts)
            send.assert_not_called()
            verify.side_effect = None
            dataset.resend_verified(opts)
            self.assertTrue(main.called)
            self.assertIn("--is-ancestor", ancestor.call_args.args[0])
            send.assert_called_once_with(opts.folder, dataset.BUILD_SCRATCH, retry=True)

    def test_rejected_archive_commit_replays_against_winning_data_before_atomic_push(self):
        self.stage()
        for name in ("user.name","user.email"):
            git(self.archive,"config",name,"test@example.invalid")
        (self.archive/"state").write_text("first")
        git(self.archive,"add","state")
        git(self.archive,"commit","-qm","Initial state")
        git(self.archive,"push","origin","HEAD:main")
        other=self.root/"competing"
        git(self.root,"clone",self.remote,other)
        (other/"state").write_text("next")
        git(other,"add","state")
        git(other,"-c","user.name=Other","-c","user.email=test@example.invalid","commit","-qm","Updated registry")
        git(other,"push","origin","HEAD:main")
        runtimes=[]
        def replay():
            self.handoff.receive(self.archive)
            state=(self.archive/"state").read_text()
            runtimes.append(state)
            (self.archive/"identity/players.json").write_text(state)
            git(self.archive,"add","--","identity")
        replay()
        self.handoff.publish(self.archive,replay)
        self.assertEqual(runtimes,["first","next"])
        self.assertEqual(git(self.remote,"show","main:identity/players.json"),b"next")
        self.assertEqual(git(self.remote,"show","main:identity/prop-name-evidence.json.gz"),self.payload)
        self.assertEqual(git(self.remote,"rev-parse","main^"),git(other,"rev-parse","HEAD"))

    def test_host_consumes_in_existing_locked_job_and_ci_covers_both_ends(self):
        workflow=yaml.safe_load((ROOT/".github/workflows/football-identity-map.yml").read_bytes())
        job=workflow["jobs"]["map"]
        self.assertEqual(job["concurrency"]["group"],"match-archive-backup")
        step=next(s for s in job["steps"] if "replay_football_players.sh" in s.get("run",""))
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",step["if"])
        replay=(ROOT/"scripts/replay_football_players.sh").read_text()
        self.assertLess(replay.index("football_evidence_handoff.py receive"),replay.index("--review-report"))
        self.assertIn("git add -- identity/prop-name-evidence.json.gz identity/pc-evidence-receipt.json",replay)
        self.assertIn("scripts/football_evidence_handoff.py",workflow[True]["pull_request"]["paths"])
        self.assertIn("test_football_evidence_handoff.py",str(workflow["jobs"]["test"]))

    def test_main_builder_verifies_before_staging_and_preserves_failed_delivery_for_retry(self):
        import fable_dataset as dataset
        out=self.root/"out"
        args=["fable_dataset", "--archive",str(self.archive),"--golden",str(self.root),
              "--snapshots",str(self.root),"--warehouse",str(self.root/"db"),"--out",str(out),
              "--native-source","test","--require-main","a"*40]
        with patch.object(dataset.os, "environ", os.environ.copy()), patch.object(sys,"argv",args), patch.object(dataset,"BUILD_SCRATCH",self.root), \
                patch.object(dataset,"checked_main_revision"), patch.object(dataset,"build",return_value={"sources":[]}), \
                patch.object(dataset,"verify_build") as verify, patch.object(dataset,"send_evidence") as send:
            verify.side_effect=ValueError("bad outcomes")
            with self.assertRaises(ValueError): dataset.main()
            send.assert_not_called()
            self.assertFalse(out.exists())
            verify.side_effect=None
            send.side_effect=RuntimeError("inbox offline")
            with self.assertRaises(RuntimeError): dataset.main()
            self.assertTrue(out.is_dir())
            self.assertEqual(send.call_args.args[0],out)
