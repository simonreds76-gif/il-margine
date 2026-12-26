"""Replay the confirmed 12 December goalkeeper alert receipts."""
import csv
from datetime import datetime
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = spec_from_file_location("gk_svilar_alerts", SCRIPTS / "goalkeeper-saves-alerts.py")
alerts = module_from_spec(spec)
spec.loader.exec_module(alerts)
bundle = json.loads((Path(__file__).parent / "fixtures/svilar-alert-20261212.json").read_text(encoding="utf-8"))
ID = next(iter(bundle["claimed"]))


class SvilarAlert(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name) / "goalkeeper-saves"
        self.dir.mkdir()
        self.state = self.dir / "state.json"
        self.candidates = self.dir / "candidates.csv"
        self.held = self.dir / "bet365-unconfirmed-latest.json"
        self.ledger = self.dir / "ledger.csv"
        offer = {k: v for k, v in bundle["claimed"][ID]["signal"].items()
                 if k not in ("display_prices", "price_comparison", "price_checked_at")}
        for path in (self.candidates, self.ledger):
            with path.open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=offer)
                writer.writeheader()
                writer.writerow(offer)
        response = Mock(ok=True)
        response.json.return_value = {"ok": True, "result": {"message_id": 999}}
        self.post = Mock(return_value=response)

    def install(self, version):
        self.state.write_text(json.dumps({"signals": bundle[version]}), encoding="utf-8")

    def held_version(self, fresh):
        payload = bundle["held"] if fresh else {"generated_at": bundle["prior_capture_generated_at"], "rows": []}
        self.held.write_text(json.dumps(payload), encoding="utf-8")

    def held_price(self, decimal, captured, read):
        q = dict(bundle["held"]["rows"][0], odds_decimal=str(decimal), captured_at=captured)
        proof = json.loads(q["quote_verification"])
        proof.update(odds_decimal=decimal, polled_at=captured, read_at=read)
        q["quote_verification"] = json.dumps(proof)
        self.held.write_text(json.dumps({"generated_at": read, "rows": [q]}), encoding="utf-8")

    def run_phase(self, phase, at, token="later"):
        argv = ["alerts", phase, "--state", str(self.state), "--candidates", str(self.candidates),
                "--ledger", str(self.ledger), "--report", str(self.dir / "no-report.json")]
        env = dict(GITHUB_RUN_ID=token, GITHUB_RUN_ATTEMPT="1",
                   OPS_ALERT_TELEGRAM_BOT_TOKEN="mock", OPS_ALERT_TELEGRAM_CHAT_ID="mock")
        with patch.object(sys, "argv", argv), patch.dict(os.environ, env), \
                patch.object(alerts, "datetime") as clock, patch.object(alerts.requests, "post", self.post):
            clock.now.return_value = datetime.fromisoformat(at)
            clock.fromisoformat = datetime.fromisoformat
            alerts.main()
        return json.loads(self.state.read_text(encoding="utf-8"))["signals"]

    def test_send_keeps_same_run_held_quote_that_was_displayed_at_claim(self):
        self.install("claimed")
        self.held_version(fresh=True)
        token = bundle["claimed"][ID]["run_token"].split(":")[0]
        state = self.run_phase("--send", "2026-12-12T11:54:59+00:00", token)
        self.post.assert_called_once()
        self.assertIn("Bet365 · Mile Svilar · <b>2.625</b>", self.post.call_args.kwargs["json"]["text"])
        self.assertIn("unconfirmed feed quote", self.post.call_args.kwargs["json"]["text"])
        self.assertEqual(state[ID]["signal"]["odds_decimal"], "2.3500")

    def test_send_uses_quote_even_when_it_arrives_between_claim_and_send(self):
        self.install("claimed")
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["signals"][ID]["signal"].pop("display_prices")
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.held_version(fresh=True)
        token = bundle["claimed"][ID]["run_token"].split(":")[0]
        self.run_phase("--send", "2026-12-12T11:54:59+00:00", token)
        self.assertIn("Bet365 · Mile Svilar · <b>2.625</b>", self.post.call_args.kwargs["json"]["text"])

    def test_followup_claims_and_sends_one_short_reply_for_an_already_delivered_alert(self):
        self.install("sent")
        self.held_version(fresh=False)
        self.run_phase("--prepare", "2026-12-12T11:55:10+00:00", "early")
        self.run_phase("--send", "2026-12-12T11:55:11+00:00", "early")
        self.post.assert_not_called()

        self.held_version(fresh=True)
        prepared = self.run_phase("--prepare", "2026-12-12T11:56:00+00:00")
        self.assertEqual(prepared[ID]["bet365_followup"]["status"], "claimed")
        state = self.run_phase("--send", "2026-12-12T11:56:01+00:00")
        self.assertEqual(state[ID]["bet365_followup"]["status"], "sent")
        self.assertEqual(state[ID]["status"], "sent")
        self.assertEqual(state[ID]["signal"], bundle["sent"][ID]["signal"])
        post = self.post.call_args.kwargs["json"]
        self.assertIn("Bet365", post["text"])
        self.assertIn("Mile Svilar", post["text"])
        self.assertIn("2.625", post["text"])
        self.assertIn("unconfirmed", post["text"])
        self.assertNotIn("\n", post["text"])
        self.assertEqual(post["reply_parameters"]["message_id"], bundle["sent"][ID]["message_id"])

        self.run_phase("--prepare", "2026-12-12T11:57:00+00:00", "replay")
        self.run_phase("--send", "2026-12-12T11:57:01+00:00", "replay")
        self.post.assert_called_once()

    def test_a_later_shorter_poll_cancels_the_unattempted_followup(self):
        self.install("sent")
        self.held_version(fresh=True)
        prepared = self.run_phase("--prepare", "2026-12-12T11:56:00+00:00")
        self.assertEqual(prepared[ID]["bet365_followup"]["status"], "claimed")
        self.held_price(2.30, "2026-12-12T11:56:02Z", "2026-12-12T11:56:03Z")
        after = self.run_phase("--send", "2026-12-12T11:56:10+00:00")
        self.post.assert_not_called()
        self.assertNotIn("bet365_followup", after[ID])

    def test_an_alert_that_already_showed_bet365_gets_no_followup(self):
        self.install("sent")
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["signals"][ID]["signal"]["display_prices"] = bundle["claimed"][ID]["signal"]["display_prices"]
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.held_version(fresh=True)
        after = self.run_phase("--prepare", "2026-12-12T11:56:00+00:00")
        self.assertNotIn("bet365_followup", after[ID])
        self.run_phase("--send", "2026-12-12T11:56:01+00:00")
        self.post.assert_not_called()

    def test_reused_event_id_with_a_different_kickoff_does_not_enter_alert(self):
        self.install("claimed")
        q = dict(bundle["held"]["rows"][0], kickoff_at="2026-12-13T12:30:00Z")
        self.held.write_text(json.dumps(dict(bundle["held"], rows=[q])), encoding="utf-8")
        token = bundle["claimed"][ID]["run_token"].split(":")[0]
        self.run_phase("--send", "2026-12-12T11:54:59+00:00", token)
        self.assertIn("Bet365: no verified price", self.post.call_args.kwargs["json"]["text"])

    def test_freshest_exact_keeper_quote_wins_even_when_the_newer_price_is_lower(self):
        row = bundle["claimed"][ID]["signal"]
        shown, tracked = row["display_prices"]
        now = datetime.fromisoformat("2026-12-12T11:54:59+00:00")
        held = bundle["held"]["rows"]
        for capture, expected, unconfirmed in (
            ("2026-12-12T11:20:00Z", 2.625, True),
            ("2026-12-12T11:54:40Z", 2.50, False),
        ):
            checked = dict(shown, odds=2.50, captured_at=capture, observed_only=False)
            result = alerts.display_with_latest_bet365(row, [checked, tracked], held, ({}, {}, {}), now)
            self.assertEqual((result[0]["odds"], result[0]["observed_only"]), (expected, unconfirmed))

    def test_ambiguous_delivery_never_retries_a_followup(self):
        self.install("sent")
        self.held_version(fresh=True)
        self.run_phase("--prepare", "2026-12-12T11:56:00+00:00")
        self.post.side_effect = alerts.requests.exceptions.Timeout
        with self.assertRaises(SystemExit):
            self.run_phase("--send", "2026-12-12T11:56:01+00:00")
        self.run_phase("--prepare", "2026-12-12T11:57:00+00:00", "retry")
        self.run_phase("--send", "2026-12-12T11:57:01+00:00", "retry")
        self.post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
