import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import oddspapi_backfill_notify as N

NOW = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)


def progress(atp_pending, football_pending=1938, ch_pending=12415):
    return {"batches": {"atp": {"listed": 3869, "pulled": 3869 - atp_pending, "failed": 0, "pending": atp_pending},
                        "football": {"listed": 1938, "pulled": 1938 - football_pending, "failed": 0, "pending": football_pending},
                        "challenger": {"listed": 12415, "pulled": 12415 - ch_pending, "failed": 0, "pending": ch_pending}}}


class Messages(unittest.TestCase):
    def test_first_call_sends_progress_and_remembers(self):
        texts, state = N.decide(progress(3000), {}, NOW)
        self.assertEqual(len(texts), 1)
        self.assertIn("ATP 869/3869", texts[0])
        self.assertEqual(state["last_progress"], NOW.isoformat())

    def test_progress_at_most_hourly(self):
        _, state = N.decide(progress(3000), {}, NOW)
        texts, _ = N.decide(progress(2900), state, NOW + timedelta(minutes=30))
        self.assertEqual(texts, [])
        texts, _ = N.decide(progress(2500), state, NOW + timedelta(minutes=61))
        self.assertEqual(len(texts), 1)

    def test_batch_done_is_announced_once_with_the_astra_note_for_atp(self):
        _, state = N.decide(progress(10), {}, NOW)
        texts, state = N.decide(progress(0), state, NOW + timedelta(minutes=10))
        self.assertTrue(any("ATP done" in t and "Astra" in t for t in texts))
        texts, _ = N.decide(progress(0), state, NOW + timedelta(minutes=20))
        self.assertFalse(any("ATP done" in t for t in texts))

    def test_no_progress_messages_once_everything_is_done(self):
        _, state = N.decide(progress(0, 0, 10), {}, NOW)
        texts, state = N.decide(progress(0, 0, 0), state, NOW + timedelta(minutes=10))
        self.assertTrue(any("Challenger done" in t for t in texts))
        texts, _ = N.decide(progress(0, 0, 0), state, NOW + timedelta(hours=2))
        self.assertEqual(texts, [])

    def test_a_womens_batch_added_later_gets_its_own_messages(self):
        _, state = N.decide(progress(0, 0, 0), {}, NOW)
        p = progress(0, 0, 0)
        p["batches"]["wta"] = {"listed": 3818, "pulled": 100, "failed": 0, "pending": 3718}
        texts, state = N.decide(p, state, NOW + timedelta(hours=2))
        self.assertEqual(len(texts), 1)
        self.assertIn("WTA 100/3818", texts[0])
        p["batches"]["wta"].update(pulled=3818, pending=0)
        self.assertIn("WTA done", N.decide(p, state, NOW + timedelta(hours=3))[0][0])

    def test_failures_show_in_the_text(self):
        p = progress(5)
        p["batches"]["atp"]["failed"] = 3
        texts, _ = N.decide(p, {}, NOW)
        self.assertIn("3 failed", texts[0])


class Sending(unittest.TestCase):
    def test_token_never_printed_on_error(self):
        with mock.patch.object(N.requests, "post", side_effect=N.requests.ConnectionError("https://api.telegram.org/botSECRET/sendMessage")), \
                mock.patch("builtins.print") as out:
            self.assertFalse(N.send("SECRET", "1", "hi"))
        self.assertNotIn("SECRET", " ".join(str(c) for c in out.call_args_list))

    def test_main_without_telegram_settings_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "progress.json").write_text(json.dumps(progress(100)))
            with mock.patch.dict("os.environ", {}, clear=True):
                N.main([str(root)])
            self.assertFalse((root / "notify.json").exists())


if __name__ == "__main__":
    unittest.main()


class OwnLabels(unittest.TestCase):
    def test_props_progress_uses_its_own_labels_and_notes(self):
        p = {"batches": {"pilot": {"listed": 5, "pulled": 5, "failed": 0, "pending": 0}},
             "telegram": {"title": "OddsPapi props", "labels": {"pilot": "Props pilot"}, "done_notes": {"pilot": " Report ready."}}}
        texts, state = N.decide(p, {}, NOW)
        self.assertEqual(texts, ["OddsPapi props: Props pilot done (5 pulled, 0 failed). Report ready."])
        self.assertEqual(state["done"], ["pilot"])
