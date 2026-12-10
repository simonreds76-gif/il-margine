import contextlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import requests
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import football_thumbnails as thumbnails
from football_thumbnail_store import Bucket
import test_football_thumbnails as fixtures


class Reconciliation(unittest.TestCase):
    def setUp(self):
        sample = fixtures.Thumbnails()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.root, self.store = sample.root, sample.store
        self.sync = sample.sync

    def test_recover_complete_and_partial_from_inventory_and_resume_once(self):
        self.sync()
        full = json.loads((self.root / "images/thumbnails.json").read_bytes())
        self.store.writes.clear()
        retained = "IMP-000003"
        partial = "IMP-000004"
        missing = next(k for k in self.store.objects if k.startswith(partial) and k.endswith("-256.webp"))
        self.store.objects.pop(missing)
        for key in list(self.store.objects):
            if key.startswith("IML"):
                del self.store.objects[key]
        (self.root / "images/thumbnails.json").unlink()
        report = thumbnails.synchronize(self.root, self.store, self.fail, reconcile_only=True)
        saved = json.loads((self.root / "images/thumbnails.json").read_bytes())
        pending = json.loads((self.root / "images/thumbnail-partials.json").read_bytes())
        self.assertEqual(set(saved), {"IMC-00010", retained})
        self.assertEqual(pending, {partial: {"version": full[partial]["version"],
                                             "sizes": {"96": full[partial]["sizes"]["96"]}}})
        players = json.loads((self.root / "identity/players.json").read_bytes())
        self.assertTrue(players[retained]["image"]["saved"])
        self.assertFalse(players[partial]["image"]["saved"])
        self.assertEqual((report["verified_objects"], report["uploaded"], self.store.writes), (5, 0, []))
        self.sync()
        self.assertEqual(len(self.store.writes), 3)
        self.assertIn(missing, self.store.writes)
        self.assertEqual(json.loads((self.root / "images/thumbnail-partials.json").read_bytes()), {})
        self.assertEqual(json.loads((self.root / "images/thumbnails.json").read_bytes()), full)

    def test_reconcile_rejects_corruption_obsolete_versions_and_blocked_players(self):
        self.sync()
        key = next(k for k in self.store.objects if k.startswith("IMP-000003") and k.endswith("-96.webp"))
        self.store.objects[key] = b"x" * len(self.store.objects[key])
        self.store.objects[key.replace(key.split("-")[2], "000000000000")] = b"old"
        self.store.objects[key.replace("000003", "000005")] = b"blocked"
        self.store.writes.clear()
        thumbnails.synchronize(self.root, self.store, self.fail, reconcile_only=True)
        manifest = json.loads((self.root / "images/thumbnails.json").read_bytes())
        partials = json.loads((self.root / "images/thumbnail-partials.json").read_bytes())
        self.assertNotIn("IMP-000003", manifest)
        self.assertEqual(set(partials), {"IMP-000003"})
        self.assertEqual(set(partials["IMP-000003"]["sizes"]), {"256"})
        self.assertNotIn("IMP-000005", manifest)
        self.assertFalse(self.store.writes)

    def test_reconcile_cli_only_reads_existing_bucket(self):
        with patch.object(thumbnails, "Bucket") as ctor, patch.object(thumbnails, "synchronize", return_value={}) as sync:
            with patch.dict(os.environ, NEXT_PUBLIC_SUPABASE_URL="https://example.invalid", SUPABASE_SERVICE_ROLE_KEY="key"):
                with patch.object(sys, "argv", ["tool", "--archive", str(self.root), "--reconcile-only"]):
                    thumbnails.main()
            ctor.return_value.ensure_private.assert_not_called()
            self.assertTrue(sync.call_args.kwargs["reconcile_only"])

    def test_successful_upload_response_with_missing_object_cannot_mark_player_saved(self):
        with patch.object(self.store, "upload", return_value=None):
            with self.assertRaisesRegex(Exception, "verify-upload"):
                self.sync()
        self.assertFalse((self.root / "images/thumbnails.json").exists())


class StorageDiagnostics(unittest.TestCase):
    def setUp(self):
        self.secret = "my-actual-configured-service-key"
        self.bucket = Bucket("https://example.invalid", self.secret)
        self.session = self.bucket.local.session = Mock()

    def fail_response(self, status, body, json_body=True):
        response = self.session.request.return_value
        response.status_code = status
        response.text = body
        if json_body:
            response.json.return_value = {"error": "StorageError", "message": body}
        else:
            response.json.side_effect = ValueError()

    def test_errors_at_each_http_stage_carry_status_and_only_safe_detail(self):
        jwt = "eyJabcdef.abcdefgh.abcdefgh"
        for stage, name, call in (("bucket-list", "GET", self.bucket.ensure_private),
                                  ("bucket-check", "GET", self.bucket.inventory),
                                  ("read", "GET", lambda: self.bucket.read("ignored")),
                                  ("upload", "POST", lambda: self.bucket.upload("key", b"data"))):
            with self.subTest(stage=stage):
                self.fail_response(429, "Rate limit reached; " + self.secret + " Authorization: Bearer xyzSecret "
                                   + "https://signed.example/private?token=onceSecret api_key=anotherSecret " + jwt)
                with self.assertRaises(Exception) as err:
                    call()
                message = str(err.exception)
                for value in (stage, "429", "Rate limit reached"):
                    self.assertIn(value, message)
                for value in (self.secret, "xyzSecret", "signed.example", "onceSecret", "anotherSecret", jwt):
                    self.assertNotIn(value, message)

    def test_cli_logs_sanitized_plain_text_and_handles_network_failure(self):
        self.fail_response(503, "upstream storage unavailable", json_body=False)
        for transport in (False, True):
            if transport:
                self.session.request.side_effect = requests.Timeout("https://example.invalid?token=private-token")
            err = io.StringIO()
            with patch.object(thumbnails, "Bucket", return_value=self.bucket), patch.dict(os.environ,
                    NEXT_PUBLIC_SUPABASE_URL="https://example.invalid", SUPABASE_SERVICE_ROLE_KEY=self.secret):
                with patch.object(sys, "argv", ["tool", "--archive", "."]), contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit) as caught:
                        thumbnails.main()
            self.assertNotEqual(caught.exception.code, 0)
            msg = err.getvalue()
            self.assertIn("bucket-list", msg)
            self.assertIn("unavailable" if transport else "503", msg)
            self.assertIn("timeout" if transport else "upstream storage unavailable", msg.lower())
            self.assertNotIn("private-token", msg)

    def test_success_response_with_malformed_inventory_has_safe_stage_and_status(self):
        self.session.request.return_value.status_code = 206
        self.session.request.return_value.json.side_effect = [
            {"public":False,"id":self.bucket.name}, [{"name":"object","metadata":{"size":"secret text"}}]]
        with self.assertRaisesRegex(Exception, "inventory.*206.*size"):
            self.bucket.inventory()

    def test_signed_relative_paths_and_header_values_are_removed(self):
        self.fail_response(403, 'invalid signature at /storage/file?X-Amz-Signature=abcDEF '
                           'x-api-key: secondaryKey Cookie: session=sessionCookie')
        with self.assertRaises(Exception) as err:
            self.bucket.read("x")
        detail = str(err.exception)
        self.assertIn("invalid signature", detail)
        for token in ("/storage/file", "abcDEF", "secondaryKey", "sessionCookie"):
            self.assertNotIn(token, detail)

    def test_nested_storage_message_and_existing_request_callers(self):
        self.session.request.return_value.status_code = 403
        self.session.request.return_value.json.return_value = {"error": {"message":"access denied"}}
        with self.assertRaisesRegex(Exception, "request.*403.*access denied"):
            self.bucket.request("GET", "bucket")

    def test_failure_workflow_can_commit_only_after_successful_reconciliation(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/football-image-backup.yml").read_bytes())
        steps = wf["jobs"]["images"]["steps"]
        repair = next(s for s in steps if "--reconcile-only" in s.get("run", ""))
        self.assertIn("failure()", repair["if"])
        self.assertIn("steps.upload.outcome == 'failure'", repair["if"])
        commit = next(s for s in steps if "git add -- images/thumbnails.json" in s.get("run", ""))
        self.assertIn("steps.reconcile.outcome == 'success'", commit["if"])
        self.assertIn("images/thumbnail-partials.json", commit["run"])

    def test_explicit_inventory_only_dispatch_can_record_pairs_with_uploads_disabled(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/football-image-backup.yml").read_bytes())
        self.assertEqual(wf[True]["workflow_dispatch"]["inputs"]["reconcile_only"]["default"], False)
        job = wf["jobs"]["images"]
        steps = {s.get("name"): s for s in job["steps"]}
        for name in ("Save new images", "Save the private copy", "Upload private identity thumbnails"):
            self.assertIn("!inputs.reconcile_only", steps[name]["if"])
        repair = next(s for s in steps.values() if "--reconcile-only" in s.get("run", ""))
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.reconcile_only", repair["if"])
        commit = steps["Save the verified thumbnail manifest and image states"]
        self.assertIn("git config user.name", commit["run"])
