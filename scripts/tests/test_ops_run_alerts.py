"""Telegram alerts for problems that GitHub runs only show as warnings (a dead key, MoviOdds, prop odds saves)."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ops_run_alerts as A
import moviodds_scorer_prices as M

NOW = datetime(2026, 12, 9, 18, 40, tzinfo=timezone.utc)
HOT = "goalscorer-hot-live.yml"


def run(run_id, minutes_ago, conclusion="success", workflow=HOT):
    ended = NOW - timedelta(minutes=minutes_ago)
    return dict(id=run_id, workflow=workflow, conclusion=conclusion, status="completed",
                updated_at=ended.strftime("%Y-%m-%dT%H:%M:%SZ"), html_url=f"https://github.com/x/runs/{run_id}")


def warn(text):
    return dict(annotation_level="warning", message=text)


PITCH = warn("PitchAPI refused the key (HTTP 401); team sheets not refreshed. Replace the key.")


class Alerts(unittest.TestCase):
    def check(self, runs, notes, state=None):
        return A.find_alerts(runs, notes, NOW, state or {})

    def test_a_watched_warning_in_a_new_run_is_sent_once(self):
        alerts, state = self.check([run(1, 10)], {1: [PITCH]})
        self.assertEqual(len(alerts), 1)
        self.assertIn("PitchAPI refused the key", alerts[0])
        self.assertIn("Hourly goalscorer job", alerts[0])
        self.assertIn("18:30 UK", alerts[0])
        self.assertIn("https://github.com/x/runs/1", alerts[0])
        again, _ = self.check([run(1, 10)], {1: [PITCH]}, state)
        self.assertEqual(again, [])

    def test_unrelated_warnings_and_notices_are_ignored(self):
        alerts, _ = self.check([run(1, 10)], {1: [warn("Node.js 20 actions are deprecated"),
                                                  dict(annotation_level="notice", message="MoviOdds fine")]})
        self.assertEqual(alerts, [])

    def test_a_failed_run_is_sent(self):
        alerts, _ = self.check([run(1, 10, conclusion="failure")], {1: []})
        self.assertEqual(len(alerts), 1)
        self.assertIn("failed", alerts[0])

    def test_on_a_first_check_older_runs_are_not_replayed(self):
        alerts, _ = self.check([run(1, 5 * 60)], {1: [PITCH]})
        self.assertFalse(any("PitchAPI" in a for a in alerts))

    def test_the_same_warning_in_later_runs_is_not_sent_again_the_same_day(self):
        alerts, state = self.check([run(1, 50)], {1: [PITCH]})
        again, state = self.check([run(1, 50), run(2, 20)], {2: [PITCH]}, state)
        self.assertEqual((len(alerts), again), (1, []))
        later = A.find_alerts([run(3, 5)], {3: [PITCH]}, NOW + timedelta(hours=13), state)[0]
        self.assertEqual(len([a for a in later if "PitchAPI" in a]), 1)

    def test_a_job_that_stopped_running_is_sent_once_until_it_runs_again(self):
        runs = [run(1, 4 * 60), run(2, 10, conclusion="skipped")]
        alerts, state = self.check(runs, {})
        self.assertEqual(len(alerts), 1)
        self.assertIn("has not run for 4 hours", alerts[0])
        again, state = self.check(runs, {}, state)
        self.assertEqual(again, [])
        back, state = self.check(runs + [run(3, 5)], {3: []}, state)
        self.assertEqual(back, [])
        self.assertEqual(state["stale"], {})

    def test_messages_have_no_em_dashes(self):
        alerts, _ = self.check([run(1, 10, conclusion="failure"), run(2, 9)], {2: [PITCH]})
        self.assertTrue(alerts and all("—" not in a for a in alerts))

    def test_the_hourly_job_resting_overnight_is_not_an_alert(self):
        night = datetime(2026, 12, 10, 5, 30, tzinfo=timezone.utc)           # 05:30 UK, job last ran 01:08
        last = dict(run(1, 0), updated_at="2026-12-10T01:08:00Z")
        self.assertEqual(A.find_alerts([last], {}, night, {})[0], [])
        morning = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)          # 2 hours into the day: still fine
        self.assertEqual(A.find_alerts([last], {}, morning, {})[0], [])
        late = datetime(2026, 12, 10, 10, 30, tzinfo=timezone.utc)           # 3.5 hours into the day: alert
        self.assertIn("has not run", A.find_alerts([last], {}, late, {})[0][0])

    def test_state_comes_back_from_the_newest_saved_copy(self):
        listing = {"artifacts": [{"id": 7, "name": "ops-run-alerts-state", "expired": False, "created_at": "2026-12-10T08:00:00Z"},
                                 {"id": 9, "name": "ops-run-alerts-state", "expired": False, "created_at": "2026-12-10T09:00:00Z"},
                                 {"id": 11, "name": "other", "expired": False, "created_at": "2026-12-10T09:30:00Z"}]}
        import io, zipfile
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as z:
            z.writestr("state.json", '{"checked_at": "2026-12-10T09:00:00Z"}')
        calls = []
        def get(path, raw=False):
            calls.append(path)
            return blob.getvalue() if raw else listing
        self.assertEqual(A.saved_state("o/r", get), {"checked_at": "2026-12-10T09:00:00Z"})
        self.assertIn("/repos/o/r/actions/artifacts/9/zip", calls)
        self.assertEqual(A.saved_state("o/r", lambda p, raw=False: {"artifacts": []}), {})


class MoviOddsWarnings(unittest.TestCase):
    def test_a_refused_or_capped_read_prints_a_warning_the_alerts_can_see(self):
        self.assertIn("MoviOdds", M.warning_for(dict(status="ERROR", error="HTTP 429")))
        self.assertIn("HTTP 429", M.warning_for(dict(status="ERROR", error="HTTP 429")))
        self.assertIn("daily cap", M.warning_for(dict(status="DAILY_CAP_REACHED")))
        self.assertIn("not saved", M.warning_for(dict(status="OK", prop_snapshot_error="OSError")))
        self.assertIn("no MoviOdds key", M.warning_for(dict(status="NO_KEY")))
        for fine in ("OK", "NOTHING_DUE"):
            self.assertIsNone(M.warning_for(dict(status=fine)))


if __name__ == "__main__":
    unittest.main()


def test_saved_state_download_drops_the_github_login_on_the_storage_redirect():
    """GitHub sends artifact downloads to outside storage, which refuses a request carrying the GitHub login."""
    import http.server
    import io
    import threading
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("state.json", '{"sent": {"x": "2026-12-11T18:42:00Z"}}')
    body = buf.getvalue()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/zip"):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/blob")
                self.end_headers()
            elif self.headers.get("Authorization"):
                self.send_response(401)
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    old = A.API
    try:
        A.API = f"http://127.0.0.1:{server.server_port}"
        raw = A.github("/zip", "secret", raw=True)
    finally:
        A.API = old
        server.shutdown()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert '"sent"' in z.read("state.json").decode()
