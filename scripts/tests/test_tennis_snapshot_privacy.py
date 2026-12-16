import importlib.util
import io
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

if __name__ == "__main__":
    unittest.main()
