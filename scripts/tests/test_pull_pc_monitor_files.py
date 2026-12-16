"""The weekly job takes the PC's copy of PC-built monitor files (16 Dec 2026)."""
import hashlib
import importlib.util
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pull_pc", SCRIPTS / "pull-pc-monitor-files.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

STATUS = "data/vnext/tennis-derivatives-evidence-status.json"
TXT = "data/vnext/tennis-derivatives-evidence-report.txt"
NOW = datetime(2026, 12, 16, 18, 30, tzinfo=timezone.utc)


def entry(text, bom=False):
    raw = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
    return {"content": text, "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def snap(files, generated_at="2026-12-16T10:05:00Z"):
    return {"generated_at": generated_at, "files": files}


class Pull(unittest.TestCase):
    def run_pull(self, snapshot, paths=(STATUS, TXT)):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        ok, lines = m.pull(list(paths), lambda: snapshot, root=root, now=NOW)
        return ok, lines, root

    def tearDown(self):
        if hasattr(self, "tmp"):
            self.tmp.cleanup()

    def test_writes_both_files_when_present(self):
        ok, lines, root = self.run_pull(snap({STATUS: entry('{"a": 1}\n'), TXT: entry("Real line rows: 600 / 600\n")}))
        self.assertTrue(ok)
        self.assertEqual((root / TXT).read_text(encoding="utf-8"), "Real line rows: 600 / 600\n")
        self.assertEqual((root / STATUS).read_text(encoding="utf-8"), '{"a": 1}\n')
        self.assertTrue(any("2026-12-16T10:05:00Z" in l for l in lines))

    def test_bom_files_still_match_their_hash(self):
        ok, _, _ = self.run_pull(snap({STATUS: entry("{}", bom=True), TXT: entry("x\n")}))
        self.assertTrue(ok)

    def test_missing_file_writes_nothing(self):
        ok, lines, root = self.run_pull(snap({STATUS: entry("{}")}))
        self.assertFalse(ok)
        self.assertFalse((root / STATUS).exists())
        self.assertTrue(any(TXT in l for l in lines))

    def test_hash_mismatch_writes_nothing(self):
        bad = entry("x\n"); bad["sha256"] = "0" * 64
        ok, _, root = self.run_pull(snap({STATUS: entry("{}"), TXT: bad}))
        self.assertFalse(ok)
        self.assertFalse((root / TXT).exists())

    def test_no_snapshot(self):
        ok, _, _ = self.run_pull(None)
        self.assertFalse(ok)

    def test_fetch_error_is_not_fatal(self):
        def boom():
            raise OSError("network")
        with tempfile.TemporaryDirectory() as t:
            ok, lines = m.pull([STATUS], boom, root=Path(t), now=NOW)
        self.assertFalse(ok)
        self.assertTrue(any("OSError" in l for l in lines))

    def test_old_copy_is_still_used_with_a_warning(self):
        # The PC skips the upload when nothing changed, so an old date is not an error.
        ok, lines, _ = self.run_pull(snap({STATUS: entry("{}"), TXT: entry("x\n")}, "2026-11-30T10:00:00Z"))
        self.assertTrue(ok)
        self.assertTrue(any(l.startswith("::warning::") for l in lines))

    def test_paths_outside_the_repo_are_refused(self):
        ok, _, _ = self.run_pull(snap({"../x": entry("x")}), paths=("../x",))
        self.assertFalse(ok)


class Manifest(unittest.TestCase):
    def test_pc_snapshot_carries_both_report_files(self):
        import json
        manifest = json.loads((SCRIPTS.parent / "data/tennis-props/monitor-file-manifest.json").read_text(encoding="utf-8"))
        self.assertIn(STATUS, manifest["files"])
        self.assertIn(TXT, manifest["files"])


if __name__ == "__main__":
    unittest.main()
