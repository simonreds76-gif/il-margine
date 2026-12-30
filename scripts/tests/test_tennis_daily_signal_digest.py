from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tennis-daily-signal-digest.py"
SPEC = importlib.util.spec_from_file_location("tennis_daily_signal_digest", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class TennisDailySignalDigestTests(unittest.TestCase):
    def setUp(self):
        guard = patch("tennis_digest_relay.gh", side_effect=RuntimeError("Network disabled in unit tests"))
        guard.start()
        self.addCleanup(guard.stop)

    def test_special_letters_do_not_resend_existing_alerts(self):
        original = '2026-09-13|tomas machac|łukasz kubot|łukasz kubot|ml'
        plain = '2026-09-13|lukasz kubot|tomas machac|lukasz kubot|ml'
        self.assertEqual(MODULE.comparison_id(original), MODULE.comparison_id(plain))
        self.assertNotEqual(MODULE.comparison_id(original), MODULE.comparison_id(plain.replace('|ml', '|aces|4.5|OVER')))

    def test_render_stays_within_telegram_limit(self) -> None:
        signals = [
            MODULE.Signal(
                section="SHADOW / RESEARCH",
                priority=20,
                labels=["TEST"],
                match=f"Player {index} vs Opponent {index}",
                selection="Player selection @ 2.0 | edge +10.0% | 1u " + ("x" * 200),
                edge_pct=10.0,
            )
            for index in range(50)
        ]
        messages = MODULE.render_messages("2026-07-16", signals, [])
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(len(message) <= MODULE.TELEGRAM_LIMIT for message in messages))

    def test_new_only_state_returns_only_unseen_selections(self) -> None:
        old = MODULE.Signal("CORE", 0, ["STRICT"], "A vs B", "A ML", 10.0, key=("old",))
        new = MODULE.Signal("BET365 PROPS", 40, ["ACES/DF"], "C vs D", "C aces Over", 9.0, key=("new",))
        state = {"date": "2026-08-04", "signal_ids": [MODULE.signal_id(old)]}
        self.assertEqual(
            MODULE.new_signals_since_state([old, new], state, "2026-08-04"),
            [new],
        )

    def test_update_message_explains_that_only_new_props_are_included(self) -> None:
        signal = MODULE.Signal(
            "BET365 PROPS", 40, ["ACES/DF"], "A vs B", "A aces Over 7.5 @ 2", 9.0, key=("new",)
        )
        message = MODULE.render_messages("2026-08-04", [signal], [], update_only=True)[0]
        self.assertIn("TENNIS SIGNAL UPDATE", message)
        self.assertIn("Only selections not included in the earlier alert", message)
        self.assertIn("evidence only, not bets", message)

    def test_github_auth_prefers_gh_cli_before_credential_manager(self) -> None:
        completed = MODULE.subprocess.CompletedProcess(["gh", "auth", "token"], 0, "token-from-gh\n", "")
        with patch.dict(MODULE.os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": ""}, clear=False), patch.object(
            MODULE.subprocess, "run", return_value=completed
        ) as run:
            self.assertEqual(MODULE.github_token(), "token-from-gh")
        self.assertEqual(run.call_args.args[0], ["gh", "auth", "token"])

    def test_same_digest_state_can_be_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            path.write_text('{"date":"2026-07-16","digest_hash":"abc"}', encoding="utf-8")
            self.assertEqual(MODULE.load_state(path)["digest_hash"], "abc")

    def test_new_only_noop_preserves_same_day_dispatch_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "state.json"
            report_path = Path(temp_dir) / "report.txt"
            ready_path = Path(temp_dir) / "ready.json"
            ready_path.write_text('{"date":"2026-08-04","status":"ok"}', encoding="utf-8")
            state_path.write_text(
                '{"date":"2026-08-04","digest_hash":"old","signal_ids":[],"dispatched_at":"2026-08-04T08:00:00Z"}',
                encoding="utf-8",
            )
            with (
                patch.object(MODULE, "collect_signals", return_value=([], [])),
                patch.object(
                    MODULE.sys,
                    "argv",
                    [
                        str(SCRIPT),
                        "--date",
                        "2026-08-04",
                        "--report",
                        str(report_path),
                        "--state",
                        str(state_path),
                        "--ready-state",
                        str(ready_path),
                        "--new-only",
                    ],
                ),
            ):
                self.assertEqual(MODULE.main(), 0)

            updated = MODULE.load_state(state_path)
            self.assertEqual(updated["dispatched_at"], "2026-08-04T08:00:00Z")

    def test_ready_state_requires_matching_date_and_ok_status(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "ready.json"
            path.write_text('{"date":"2026-07-16","status":"ok"}', encoding="utf-8")
            self.assertTrue(MODULE.signal_generation_is_ready(path, "2026-07-16"))
            self.assertFalse(MODULE.signal_generation_is_ready(path, "2026-07-17"))
            path.write_text('{"date":"2026-07-16","status":"failed"}', encoding="utf-8")
            self.assertFalse(MODULE.signal_generation_is_ready(path, "2026-07-16"))

    def test_digest_dispatch_defaults_to_golden(self) -> None:
        self.assertEqual(MODULE.DEFAULT_REF, "golden-with-speed-insights")

    def test_dispatch_requires_confirmed_delivery(self) -> None:
        with patch("tennis_digest_relay.confirmed_dispatch", return_value={"run_id": 123}) as confirmed:
            MODULE.dispatch(["summary"], repository="owner/repo", workflow="digest.yml", ref="test")
            self.assertEqual(confirmed.call_args.args[0], ["summary"])
            self.assertEqual(confirmed.call_args.kwargs["root"], MODULE.ROOT)


if __name__ == "__main__":
    unittest.main()
