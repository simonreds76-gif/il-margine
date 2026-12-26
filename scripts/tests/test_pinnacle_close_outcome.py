"""Offline subprocess tests. The wrapper only sees a disposable scripts/ and data/."""
import csv
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests


SCRIPTS = Path(__file__).resolve().parents[1]
SHELL = (shutil.which("powershell.exe") or shutil.which("pwsh")) if os.name == "nt" else None
SECRET = "private-sentinel"


def offline_history():
    """Run the actual entry point, including run_status, without any external I/O."""
    sys.path.insert(0, str(Path.cwd()))
    from scripts._lib import run_status

    scenario = os.environ["CASE"]

    def get(url, **kwargs):
        with Path("calls").open("a") as log:
            print("request", file=log)
        response = requests.Response()
        response.status_code = 200
        response.headers["Authorization"] = SECRET
        if "/sports/" in url:
            if scenario == "timeout":
                raise requests.Timeout(f"https://user:{SECRET}@example.invalid/")
            if scenario in ("403", "503"):
                response.status_code = int(scenario)
                response._content = SECRET.encode()
                return response
            if scenario == "invalid":
                response._content = SECRET.encode()
                return response
            data = [{"id": 7, "name": "ATP Test"}]
            if scenario == "empty":
                data = []
            if scenario == "object":
                data = {"error": SECRET}
        elif url.endswith("/matchups"):
            if scenario == "matchups_down":
                response.status_code = 503
                return response
            data = [{"id": 9, "startTime": "2026-12-21T16:00:00Z",
                     "participants": [{"name": "Player One"}, {"name": "Player Two"}]}]
        elif url.endswith("/markets/straight"):
            data = [{"type": "moneyline", "period": 0, "matchupId": 9,
                     "prices": [{"designation": "home", "price": -125},
                                {"designation": "away", "price": 110}]}]
        else:
            data = []
        response._content = json.dumps(data).encode()
        return response

    def finalize(run_id, *, status, handle, error=None):
        Path("run.json").write_text(json.dumps({"status": status, "error": str(error),
                                                "details": handle.details, "rows": handle.rows_out}))

    with patch.object(run_status, "_insert_running"), patch.object(run_status, "_finalize", finalize), \
            patch("time.sleep"), patch.object(requests, "get", get), \
            patch.object(requests, "post", return_value=Mock(ok=True)), \
            patch.object(requests.Session, "request", side_effect=AssertionError("network disabled")):
        runpy.run_path("scripts/history.py", run_name="__main__")


class CaptureOutcome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        scripts = self.root / "scripts"
        (scripts / "_lib").mkdir(parents=True)
        for name in ("pinnacle-scrape-odds.py", "player_name_matching.py", "tennis_qualifying_coverage.py",
                     "pinnacle-close-capture.ps1", "use-local-python.ps1", "task-lock.ps1", "_lib/run_status.py"):
            shutil.copy(SCRIPTS / name, scripts / name)
        shutil.copy(SCRIPTS / "pinnacle-capture-history.py", scripts / "history.py")
        shutil.copy(__file__, scripts / "offline.py")
        (scripts / "pinnacle-capture-history.py").write_text("from offline import offline_history\noffline_history()\n")
        for name in ("challenger_qualifying_source.py", "tennis-props-shadow-tracker.py"):
            (scripts / name).write_text("pass\n")
        (scripts / "tennis-props-scrape-bet365-direct.py").write_text(
            "import os\nfrom pathlib import Path\nPath('bet-ran').touch()\nraise SystemExit(int(os.environ['BET']))\n")
        self.data = self.root / "data"
        self.history = self.data / "pinnacle-history"
        self.history.mkdir(parents=True)
        self.good = self.history / "pinnacle-history-20261220-154429.csv"
        self.good.write_bytes(b"previous capture")

    def invoke(self, case, *, wrapper=False, bet=0):
        env = dict(os.environ, CASE=case, BET=str(bet), PYTHONPATH="", PYTHONUTF8="1",
                   NEXT_PUBLIC_SUPABASE_URL="https://example.invalid", SUPABASE_SERVICE_ROLE_KEY=SECRET)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
        cmd = [sys.executable, "scripts/pinnacle-capture-history.py", "--capture-mode", "close"]
        if wrapper:
            cmd = [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", "scripts/pinnacle-close-capture.ps1"]
        proc = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, timeout=30)
        output = (proc.stdout + proc.stderr).decode(errors="replace")
        self.assertEqual(self.good.read_bytes(), b"previous capture")
        self.assertNotIn(SECRET, output)
        self.assertNotIn("https://", output)
        receipt = self.root / "run.json"
        self.assertTrue(receipt.exists(), output)
        self.assertNotIn(SECRET, receipt.read_text())
        self.run_receipt = json.loads(receipt.read_text())
        self.status = self.run_receipt["status"]
        self.files = [p for p in self.history.glob("*.csv") if p != self.good]
        if wrapper:
            self.assertTrue((self.root / "bet-ran").exists(), output)
            hb = (self.data / "pinnacle-close-capture-heartbeat.json").read_text(encoding="utf-8-sig")
            self.assertNotIn(SECRET, hb)
            self.heartbeat = json.loads(hb)
        return proc.returncode, output

    def check_failure(self, case, attempts, diagnostic):
        code, output = self.invoke(case)
        self.assertNotEqual(code, 0, output)
        self.assertEqual(self.status, "failed")
        self.assertIn(diagnostic, output)
        self.assertNotIn("no_fixtures", output)
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), attempts)
        self.assertEqual(self.files, [])

    def test_forbidden_without_retry(self):
        self.check_failure("403", 1, "HTTP 403")

    def test_transient_exhausts_league_retries(self):
        self.check_failure("503", 6, "HTTP 503")

    def test_no_prices_after_failed_matchups_is_not_an_empty_slate(self):
        self.check_failure("matchups_down", 4, "HTTP 503")

    def test_timeout_does_not_log_credentials(self):
        self.check_failure("timeout", 6, "Timeout")

    def test_malformed_json(self):
        self.check_failure("invalid", 6, "JSONDecodeError")

    def test_error_envelope_is_not_a_slate(self):
        self.check_failure("object", 1, "InvalidLeagueResponse")

    def test_valid_empty(self):
        code, output = self.invoke("empty")
        self.assertEqual((code, self.status, self.files), (0, "ok", []), output)
        self.assertIn("no_fixtures", output)
        self.assertNotIn("Failed to fetch", output)
        self.assertEqual(self.run_receipt["details"]["outcome"], "no_fixtures")
        self.assertEqual(self.run_receipt["rows"], 0)

    def check_csv(self):
        self.assertEqual(len(self.files), 1)
        with self.files[0].open(newline="") as stream:
            row, = csv.DictReader(stream)
        self.assertEqual((row["capture_mode"], row["odds1"], row["odds2"]), ("close", "1.8", "2.1"))

    def test_valid_nonempty(self):
        code, output = self.invoke("prices")
        self.assertEqual((code, self.status), (0, "ok"), output)
        self.check_csv()
        self.assertEqual(self.run_receipt["details"]["csv_file"], self.files[0].name)
        self.assertEqual(self.run_receipt["rows"], 1)

    @unittest.skipUnless(SHELL, "PowerShell required")
    def test_wrapper_rejects_silent_zero_exit_with_an_old_csv(self):
        (self.root / "scripts/history.py").write_text("pass\n")
        (self.root / "run.json").write_text('{"status": "ok"}')
        code, output = self.invoke("silent", wrapper=True)
        self.assertNotEqual(code, 0, output)
        self.assertEqual(self.heartbeat["state"], "failed")
        self.assertEqual(self.files, [])

    @unittest.skipUnless(SHELL, "PowerShell required")
    def test_wrapper_failure_survives_bet_success(self):
        code, output = self.invoke("403", wrapper=True)
        self.assertNotEqual(code, 0, output)
        self.assertEqual(self.heartbeat["state"], "failed")
        self.assertNotEqual(self.heartbeat["exit_code"], 0)
        self.assertEqual(self.heartbeat["bet365_breaks_exit_code"], 0)
        self.assertEqual(self.files, [])

    @unittest.skipUnless(SHELL, "PowerShell required")
    def test_wrapper_empty(self):
        code, output = self.invoke("empty", wrapper=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.heartbeat["state"], "ok")
        self.assertEqual(self.heartbeat["outcome"], "no_fixtures")
        self.assertEqual(self.heartbeat["rows"], 0)
        self.assertEqual(self.files, [])

    @unittest.skipUnless(SHELL, "PowerShell required")
    def test_wrapper_prices_survive_bet_failure(self):
        code, output = self.invoke("prices", wrapper=True, bet=7)
        self.assertEqual(code, 0, output)
        self.check_csv()
        self.assertEqual(self.heartbeat["state"], "ok")
        self.assertEqual(self.heartbeat["bet365_breaks_exit_code"], 7)
        self.assertEqual(self.heartbeat["outcome"], "captured")
        self.assertEqual(self.heartbeat["rows"], 1)
        self.assertEqual(self.heartbeat["csv_file"], self.files[0].name)


if __name__ == "__main__":
    unittest.main()
