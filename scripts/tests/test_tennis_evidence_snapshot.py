from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tennis-evidence-snapshot.py"
SPEC = importlib.util.spec_from_file_location("tennis_evidence_snapshot", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class TennisEvidenceSnapshotTests(unittest.TestCase):
    def test_snapshot_contains_all_hosted_tennis_sections(self) -> None:
        payload = MODULE.build_snapshot()
        self.assertEqual(payload["schema_version"], 3)
        self.assertIn("tennis_model_evidence", payload["sections"])
        self.assertIn("lanes", payload["sections"]["tennis_model_evidence"])
        self.assertIn("lane_source", payload["sections"]["tennis_model_evidence"])
        self.assertIn("lane_strict", payload["source_files"])
        self.assertIn("tennis_props_market_benchmark", payload["sections"])
        self.assertIn("tennis_props_shadow_decision", payload["sections"])
        self.assertIn("tennis_props_pipeline_health", payload["sections"])
        self.assertIn("tennis_props_feature_audit", payload["sections"])
        for section, file in [("tennis_props_pipeline_health", "data/tennis-props/pipeline-health.json"),
                              ("tennis_props_feature_audit", "data/tennis-props/experiments/break-point-feature-audit.json")]:
            if file not in payload["files"]:
                continue  # these two files are written on the PC only; a hosted checkout has neither
            self.assertEqual(payload["sections"][section], json.loads(payload["files"][file]["content"]))
        self.assertFalse(any(name.startswith("data/oncourt/") for name in payload["files"]))

    def test_refresh_freshness_is_saved_before_input_freshness_reads_it(self) -> None:
        """19 Dec: the snapshot read refresh-freshness.json for the input rows, then rewrote it,
        so a run that stopped early showed yesterday's profile time as STALE."""
        import tennis_input_freshness
        import tennis_refresh_freshness
        order = []
        real_summary = tennis_refresh_freshness.summary
        real_local = tennis_input_freshness.write_local

        def summary(*args, **kwargs):
            order.append("refresh")
            return real_summary(*args, **kwargs)

        def write_local(root):
            order.append("input")
            return real_local(root)

        with patch.object(tennis_refresh_freshness, "summary", side_effect=summary), \
                patch.object(tennis_input_freshness, "write_local", side_effect=write_local):
            MODULE.build_snapshot()
        self.assertEqual(order[:2], ["refresh", "input"])

    def test_payload_hash_ignores_generation_time(self) -> None:
        MODULE.build_snapshot()  # a fresh checkout has no local status files yet; the first build writes them
        first = MODULE.build_snapshot()
        second = MODULE.build_snapshot()
        self.assertEqual(first["payload_hash"], second["payload_hash"])

    def test_missing_supabase_credentials_fail_closed_without_network(self) -> None:
        with patch.dict(MODULE.os.environ, {}, clear=True), patch.object(MODULE, "load_env_files"), patch.object(
            MODULE.urllib.request, "urlopen"
        ) as urlopen:
            self.assertFalse(MODULE.upload_snapshot("test", {"generated_at": "2026-08-04T00:00:00Z"}))
        urlopen.assert_not_called()

    def test_written_snapshot_is_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "snapshot.json"
            payload = MODULE.build_snapshot()
            MODULE.write_json(output, payload)
            self.assertEqual(MODULE.read_json(output)["payload_hash"], payload["payload_hash"])

    def test_monitor_bundle_selects_only_latest_canonical_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixtures = {
                "data/tennis-props/player-props-board.csv": "date,generation_date\n2026-09-06,2026-09-05\n",
                "data/tennis-props/pipeline-health.json": '{"generated_at":"2026-09-05T10:00:00Z","structural_error":true,"actionable_public_rows":0}',
                "data/tennis-props/experiments/break-point-feature-audit.json": '{"status":"FEATURE_AUDIT_ONLY","board_rows":48}',
                "data/tennis-props/model-monitor-report.txt": "Generated UTC: 2026-09-05T10:00:00Z\n",
                "data/tennis-props/comparison-2026-09-04.csv": "old",
                "data/tennis-props/comparison-2026-09-05.csv": "canonical",
                "data/tennis-props/comparison-2026-09-06.csv": "future comparison must not displace capture-date pair",
                "data/tennis-props/comparison-v3-aces-2026-09-06.csv": "challenger",
                "data/tennis-props/comparison-2026-09-06-unmatched.csv": "unmatched",
                "data/tennis-props/inbox/tennis-props-lines-2026-09-05.csv": "combined",
                "data/tennis-props/inbox/bet365-lines-2026-09-05.csv": "bet365",
                "data/tennis-props/inbox/bet365-lines-history-2026-09.csv": "history",
                "data/oncourt/stat_atp.csv": "not a monitor file",
            }
            for name, content in fixtures.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode("utf-8"))
            bundle = MODULE.build_monitor_files(root)
            files = bundle["files"]
            for name in ["data/tennis-props/pipeline-health.json", "data/tennis-props/experiments/break-point-feature-audit.json",
                         "data/tennis-props/model-monitor-report.txt", "data/tennis-props/comparison-2026-09-05.csv",
                         "data/tennis-props/inbox/tennis-props-lines-2026-09-05.csv"]:
                self.assertEqual(files[name]["content"], fixtures[name])
            self.assertNotIn("data/tennis-props/comparison-2026-09-04.csv", files)
            self.assertFalse(any("v3-aces" in name or "unmatched" in name or "history" in name or "oncourt" in name for name in files))
            self.assertEqual(bundle["monitor_bundle"]["missing_required_files"], [])
            self.assertNotIn("mtime", files["data/tennis-props/player-props-board.csv"])

    def test_selected_capture_pair_has_priority_over_optional_size_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "MAX_MONITOR_BUNDLE_BYTES", 100):
            root = Path(tmp)
            inputs = {
                "data/tennis-props/player-props-board.csv": "board",
                "data/tennis-props/pipeline-health.json": "{}",
                "data/tennis-props/inbox/tennis-props-lines-2026-09-05.csv": "combined",
                "data/tennis-props/comparison-2026-09-05.csv": "paired",
                "data/tennis-props/comparison-2026-09-06.csv": "other" * 30,
                "data/tennis-props/player-props-baseline.csv": "optional" * 30,
            }
            for name, content in inputs.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode())
            bundle = MODULE.build_monitor_files(root)
            self.assertEqual(bundle["monitor_bundle"]["missing_required_files"], [])
            self.assertIn("data/tennis-props/comparison-2026-09-05.csv", bundle["files"])
            self.assertIn("data/tennis-props/inbox/tennis-props-lines-2026-09-05.csv", bundle["files"])
            self.assertNotIn("data/tennis-props/player-props-baseline.csv", bundle["files"])

    def test_missing_and_oversized_inputs_are_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "MAX_MONITOR_FILE_BYTES", 4):
            root = Path(tmp)
            target = root / "data/tennis-props/player-props-board.csv"
            target.parent.mkdir(parents=True)
            target.write_text("too large", encoding="utf-8")
            bundle = MODULE.build_monitor_files(root)
            self.assertEqual(bundle["monitor_bundle"]["status"], "REQUIRED_INPUTS_MISSING")
            self.assertEqual(bundle["monitor_bundle"]["omitted_files"]["data/tennis-props/player-props-board.csv"], "file_size_limit")
            self.assertNotIn("data/tennis-props/pipeline-health.json", bundle["files"])

    def test_failed_upload_retries_without_new_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "snapshot.json"
            payload = {"generated_at": "2026-09-05T10:00:00Z", "payload_hash": "same-evidence", "sections": {}}
            with patch.object(MODULE, "build_snapshot", side_effect=lambda: dict(payload)), patch.object(
                MODULE, "upload_snapshot", side_effect=[False, True]
            ) as upload, patch.object(sys, "argv", [str(SCRIPT), "--output", str(output), "--supabase"]):
                self.assertEqual(MODULE.main(), 1)
                self.assertNotIn("last_uploaded_payload_hash", MODULE.read_json(output))
                self.assertEqual(MODULE.main(), 0)
                self.assertEqual(MODULE.read_json(output)["last_uploaded_payload_hash"], "same-evidence")
                self.assertEqual(MODULE.main(), 0)
                self.assertEqual(upload.call_count, 2)


if __name__ == "__main__":
    unittest.main()
