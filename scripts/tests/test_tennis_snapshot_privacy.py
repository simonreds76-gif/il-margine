import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import urllib.error

spec = importlib.util.spec_from_file_location("snapshot_privacy", Path(__file__).resolve().parents[1] / "tennis-evidence-snapshot.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class SnapshotPrivacyTests(unittest.TestCase):
    def test_hidden_row_passes(self):
        with patch.dict(m.os.environ, {"NEXT_PUBLIC_SUPABASE_ANON_KEY": "public-test"}), patch.object(m.urllib.request, "urlopen", return_value=io.BytesIO(b"[]")):
            self.assertTrue(m.snapshot_is_private("https://test.invalid", m.DEFAULT_SNAPSHOT_KEY))

    def test_visible_row_blocks(self):
        with patch.dict(m.os.environ, {"NEXT_PUBLIC_SUPABASE_ANON_KEY": "public-test"}), patch.object(m.urllib.request, "urlopen", return_value=io.BytesIO(b'[{"snapshot_key":"tennis_evidence_v1"}]')):
            self.assertFalse(m.snapshot_is_private("https://test.invalid", m.DEFAULT_SNAPSHOT_KEY))

    def test_network_error_blocks(self):
        with patch.dict(m.os.environ, {"NEXT_PUBLIC_SUPABASE_ANON_KEY": "public-test"}), patch.object(m.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
            self.assertFalse(m.snapshot_is_private("https://test.invalid", m.DEFAULT_SNAPSHOT_KEY))

    def test_missing_public_key_blocks(self):
        with patch.dict(m.os.environ, {}, clear=True), patch.object(m.urllib.request, "urlopen") as request:
            self.assertFalse(m.snapshot_is_private("https://test.invalid", m.DEFAULT_SNAPSHOT_KEY))
            request.assert_not_called()

    def test_failed_privacy_check_never_posts(self):
        with patch.dict(m.os.environ, {"NEXT_PUBLIC_SUPABASE_URL":"https://test.invalid", "SUPABASE_SERVICE_ROLE_KEY":"private-test"}), patch.object(m,"load_env_files"), patch.object(m,"snapshot_is_private",return_value=False), patch.object(m.urllib.request,"urlopen") as request:
            self.assertFalse(m.upload_snapshot(m.DEFAULT_SNAPSHOT_KEY,{"generated_at":"2026-09-30"}))
            request.assert_not_called()

class UploadTimeTests(unittest.TestCase):
    """1 January 2027, 23:05: the build took 98 of the 105 seconds, so the upload could not be read back."""

    def run_main(self, build_seconds):
        clock = {"now": 1000.0}
        seen = {}

        def build():
            clock["now"] += build_seconds
            return {"sections": {}, "payload_hash": "new", "generated_at": "2027-01-01T23:05:32Z"}

        def upload(key, payload, *, deadline):
            seen["left"] = deadline - clock["now"]
            return True

        with tempfile.TemporaryDirectory() as folder, patch.object(m.time, "monotonic", side_effect=lambda: clock["now"]), \
                patch.object(m, "build_snapshot", side_effect=build), patch.object(m, "upload_snapshot", side_effect=upload), \
                patch.object(m.sys, "argv", ["x", "--supabase", "--output", str(Path(folder) / "out.json")]), patch("builtins.print"):
            self.assertEqual(m.main(), 0)
        return seen["left"]

    def test_a_slow_build_still_leaves_a_minute_to_upload(self):
        self.assertEqual(self.run_main(98), 60)
        self.assertEqual(self.run_main(140), 60)

    def test_a_quick_build_keeps_the_time_it_has(self):
        self.assertEqual(self.run_main(20), 85)

    def test_no_time_left_to_check_is_not_called_a_mismatch(self):
        with patch.object(m.urllib.request, "urlopen") as request:
            with self.assertRaises(TimeoutError):
                m.verify_uploaded_snapshot("https://test.invalid", "k", "row", {}, m.time.monotonic() - 1)
            request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
