"""One rejected save must not kill the worker, and a stop must say why (23 Dec 2026).

Two workers stopped on 22 and 23 Dec with only "RuntimeError" in the log.
"""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_drop as d
import odds_drop_worker as w

URL = "https://abc123.supabase.co"
SECRET = "service-secret-value"


class Answer:
    def __init__(self, code):
        self.status_code = code
        self.content = b""


class StorageCallTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            w.os.environ, NEXT_PUBLIC_SUPABASE_URL=URL, SUPABASE_SERVICE_ROLE_KEY=SECRET
        )
        env.start()
        self.addCleanup(env.stop)
        self.store = w.Storage()
        self.naps = []

    def call(self, codes, method="POST", path="object/odds-drop-state/checkpoint-v1.bin"):
        answers = iter(codes)

        def send(*args, **kwargs):
            item = next(answers)
            if isinstance(item, Exception):
                raise item
            return Answer(item)

        with patch.object(w.requests, "request", side_effect=send) as sent, patch.object(
            w.time, "sleep", side_effect=self.naps.append
        ):
            try:
                return self.store.call(method, path), sent.call_count
            except w.Halt as halt:
                return halt, sent.call_count

    def test_a_busy_answer_is_tried_again_and_then_succeeds(self):
        found, tries = self.call([503, 200])
        self.assertEqual((found.status_code, tries), (200, 2))
        self.assertEqual(len(self.naps), 1)

    def test_a_dropped_connection_is_tried_again(self):
        found, tries = self.call([w.requests.ConnectionError("x"), 200])
        self.assertEqual((found.status_code, tries), (200, 2))

    def test_it_gives_up_after_four_tries_with_a_safe_reason(self):
        halt, tries = self.call([503, 502, 500, 503, 200])
        self.assertEqual(tries, 4)
        self.assertTrue(halt.retry)
        self.assertEqual(halt.reason, "storage answered 503 on POST odds-drop-state/checkpoint-v1.bin")

    def test_a_refusal_is_not_retried_and_names_the_status(self):
        halt, tries = self.call([413, 200])
        self.assertEqual(tries, 1)
        self.assertFalse(halt.retry)
        self.assertIn("413", halt.reason)

    def test_the_reason_never_holds_the_address_or_the_key(self):
        for codes in ([403], [w.requests.ConnectionError(URL + " " + SECRET)] * 4):
            halt, _ = self.call(codes)
            self.assertIsInstance(halt, RuntimeError)
            for secret in (URL, "abc123", SECRET):
                self.assertNotIn(secret, halt.reason)
                self.assertNotIn(secret, str(halt))

    def test_query_text_is_left_out_of_the_reason(self):
        halt, _ = self.call([404], "GET", "object/authenticated/odds-drop-private/desk-v1.bin")
        self.assertEqual(halt.reason, "storage answered 404 on GET odds-drop-private/desk-v1.bin")


class KeepTests(unittest.TestCase):
    def run_keep(self, outcomes):
        left = list(outcomes)
        naps = []

        def step():
            item = left.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        out = io.StringIO()
        with redirect_stdout(out):
            try:
                found = w.keep(step, "Checkpoint", sleep=naps.append)
            except w.Halt as halt:
                found = halt
        return found, naps, out.getvalue()

    def test_a_rejected_save_is_repeated_before_the_next_scan(self):
        found, naps, said = self.run_keep([w.Halt("storage answered 503", retry=True), "saved"])
        self.assertEqual(found, "saved")
        self.assertEqual(naps, [w.SAVE_WAITS[0]])
        self.assertIn("Checkpoint not saved (storage answered 503)", said)

    def test_it_stops_with_the_reason_when_storage_stays_down(self):
        down = [w.Halt("storage answered 503", retry=True)] * (len(w.SAVE_WAITS) + 1)
        found, naps, _ = self.run_keep(down)
        self.assertEqual(found.reason, "Checkpoint not saved: storage answered 503")
        self.assertEqual(naps, list(w.SAVE_WAITS))

    def test_a_refusal_stops_at_once(self):
        found, naps, _ = self.run_keep([w.Halt("snapshot too large")])
        self.assertEqual((found.reason, naps), ("Checkpoint not saved: snapshot too large", []))


class GuardTests(unittest.TestCase):
    def test_a_reservation_that_cannot_be_saved_defers_the_scan(self):
        db = d.connect(":memory:")
        self.addCleanup(db.close)
        now = w.window(1798027200)[1] + 3600

        def save(marker):
            raise w.Halt("storage answered 503", retry=True)

        with self.assertRaises(d.Stop):
            w.guard(db, save, now, 100, clock=lambda: now)(now)

    def test_a_refused_reservation_still_stops_the_worker(self):
        db = d.connect(":memory:")
        self.addCleanup(db.close)
        now = w.window(1798027200)[1] + 3600

        def save(marker):
            raise w.Halt("private storage required")

        with self.assertRaises(w.Halt):
            w.guard(db, save, now, 100, clock=lambda: now)(now)


class LastWordTests(unittest.TestCase):
    def test_a_stop_states_its_safe_reason(self):
        self.assertEqual(
            w.last_word(w.Halt("storage answered 503 on POST odds-drop-state/checkpoint-v1.bin")),
            "Collector stopped safely (storage answered 503 on POST odds-drop-state/checkpoint-v1.bin). "
            "Check storage, ledger and configuration.",
        )

    def test_anything_else_shows_its_kind_only(self):
        said = w.last_word(ValueError("https://abc123.supabase.co secret"))
        self.assertEqual(said, "Collector stopped safely (ValueError). Check storage, ledger and configuration.")


if __name__ == "__main__":
    unittest.main()
