import json
from unittest.mock import patch
import io
import os
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from test_private_corner_prices import c
from corner_allowance import spare

T = datetime(2030, 1, 2, 14, tzinfo=timezone.utc)


class Allowance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.health = self.root / "analysis/sharp-feed-health/2030-01-02.jsonl"
        self.health.parent.mkdir(parents=True)

    def write(self, **data):
        row = {"checked_at": c.stamp(T), "event_count": 4, **data}
        self.health.write_text(json.dumps(row) + "\n")

    def test_missing_bad_or_stale(self):
        self.assertFalse(c.can_use_sharp(self.root, T)["spare"])
        self.health.write_text("bad input")
        self.assertFalse(c.can_use_sharp(self.root, T)["spare"])
        self.write(checked_at=c.stamp(T-timedelta(minutes=31)))
        self.assertFalse(c.can_use_sharp(self.root, T)["spare"])

    def test_desk_and_reserve(self):
        self.write()
        usage = spare(self.root, T)
        self.assertGreaterEqual(usage["desk"], 96)
        self.assertEqual(usage["spare"], 4)
        self.write(daily_used=4403)
        self.assertEqual(spare(self.root, T)["spare"], 0)
        self.write(daily_used=4402)
        self.assertEqual(spare(self.root, T)["spare"], 1)

    def test_daily_cap_includes_failed_reads(self):
        self.write()
        for n in range(4):
            c.store(self.root/"prices/football-corners",
                    {"observed_at":c.stamp(T-timedelta(minutes=n+1)), "lines":[],
                     "sharp":{"attempted":True, "status":"http_500"}})
        self.assertFalse(c.can_use_sharp(self.root, T)["spare"])

    def test_count_health_attempts_even_without_usage_field(self):
        self.write()
        self.health.write_text(self.health.read_text()*2202)
        self.assertEqual(spare(self.root, T)["spare"], 0)

    def test_stop_for_day(self):
        self.write()
        for code in (401, 403, 429):
            c.store(self.root/"prices/football-corners",
                        {"observed_at":c.stamp(T-timedelta(seconds=code)), "lines":[],
                         "sharp":{"attempted":True, "status":f"http_{code}"}})
            self.assertEqual(spare(self.root,T)["reason"],"blocked_today")
            self.assertFalse(spare(self.root,T)["spare"])
            # The first refusal already closes the day.

    def test_prior_remaining(self):
        self.write()
        c.store(self.root/"prices/football-corners",
                {"observed_at":c.stamp(T-timedelta(hours=1)), "lines":[],
                 "sharp":{"attempted":True,"remaining":597}})
        self.assertFalse(spare(self.root,T)["spare"])

    def test_remaining_parser(self):
        self.assertEqual(c.remaining({"X-RateLimit-Remaining":"765"}, {}), 765)
        self.assertEqual(c.remaining({}, {"usage":{"requests_remaining":888}}),888)
        self.assertEqual(c.remaining({"RateLimit":"daily;r=123;t=800"},{}),123)
        self.assertEqual(c.remaining({}, {"events":[{"remaining":900}]}),None)
        self.assertEqual(c.remaining({}, {"meta":{"calls_remaining":0}}),0)
        self.assertIsNone(c.remaining({}, {"remaining":"unknown"}))

    def test_unfinished_reservation_blocks_further_calls(self):
        self.write()
        r = self.root/"prices/football-corners/2030-01-02/attempts"
        r.mkdir(parents=True)
        (r/"first.json").write_text("{}")
        self.assertEqual(spare(self.root,T)["reason"], "unfinished_attempt")

    def test_reserve_then_refusal_without_retry(self):
        self.write()
        slot = c.window(T, self.root/"prices/football-corners")
        with patch.object(c, "direct", return_value=([], [{"status":"http_403"}])), \
             patch.object(c, "now", return_value=T), patch.object(c, "emit") as emit:
            self.assertIsNone(c.plan(self.root, None, T, slot))
            emit.assert_called_once_with("reserved",slot)
            self.assertIsNone(c.window(T, self.root/"prices/football-corners"))
            emit.reset_mock()
            import requests
            response = requests.Response()
            response.status_code = 403
            response.headers["Content-Type"] = "application/json"
            response._content = b'{"usage":{"remaining":910}}'
            with patch.dict(os.environ, {"FEED_URL":"https://example.invalid","FEED_ACCESS":"fake"}), \
                 patch("requests.get", return_value=response) as get, \
                 patch("urllib.request.build_opener", side_effect=AssertionError):
                snapshot = c.complete(self.root, slot, T)
                get.assert_called_once()
            emit.assert_called_once_with("alert","http_403")
            self.assertEqual(snapshot["sharp"]["remaining"],910)
            self.assertEqual(snapshot["private_reads"],0)
            c.store(self.root/"prices/football-corners",snapshot)
            self.assertEqual(spare(self.root,T)["reason"],"blocked_today")
            with self.assertRaises(ValueError):
                c.complete(self.root,slot,T)

    def test_a_window_with_direct_or_private_lines_is_read_once_for_cards(self):
        self.write()
        folder = self.root/"prices/football-corners"
        slot = c.window(T, folder)
        read = {"observed_at": c.stamp(T), "lines": [{"line": 9}], "cards": [{"line": 4.5}]}
        for direct, private, route in [([{"line": 8}], [], "direct"), ([], [{"line": 7}], "sharp feed")]:
            with patch.object(c, "direct", return_value=(direct, [{"status": "x"}])), \
                 patch.object(c, "private_lines", return_value=private), \
                 patch.object(c, "now", return_value=T), patch.object(c, "emit"), \
                 patch.object(c, "read_sharp", return_value=read) as call:
                self.assertIsNone(c.plan(self.root, None, T, slot))
                receipt = c.complete(self.root, slot, T)
                call.assert_called_once()
            self.assertEqual(receipt["lines"][0]["route"], route)
            self.assertEqual(receipt["cards"][0]["observed_at"], c.stamp(T))
            self.assertNotIn("cards", receipt["sharp"])
            (folder/"2030-01-02/attempts"/(slot+".json")).unlink()

    def test_alert_contains_no_price(self):
        with patch.dict(os.environ, {"OPS_CHAT":"demo", "OPS_BOT":"not-a-real-access-value"}), \
             patch.object(c.urllib.request, "build_opener") as opener:
            client = opener.return_value
            client.open.return_value.__enter__.return_value = io.BytesIO(b'{"ok":true}')
            c.alert("http_429")
            client.open.assert_called_once()
            data = client.open.call_args.kwargs["data"]
            self.assertIn(b"429", data)
            self.assertNotIn(b"access-value", data)
            with self.assertRaises(ValueError):
                c.alert("http_500")
            client.open.assert_called_once()

    def failed_slot(self, status="http_403", matched=False):
        self.write()
        folder = self.root/"prices/football-corners"
        failed = {"window":"2030-01-02-810", "observed_at":c.stamp(T-timedelta(minutes=5)),
                  "sharp":{"attempted":True,"status":status},
                  "direct":[{"status":"http_403"},{"status":"no_pairs"}],
                  "private_status":"no_recent_pair", "lines":[{}] if matched else []}
        return c.store(folder,failed)

    def test_owner_check_is_one_call_and_never_reopens_scheduled_reads(self):
        self.failed_slot()
        folder = self.root/"prices/football-corners"
        self.assertFalse(spare(self.root,T)["spare"])
        slot = c.review_slot(T)
        with patch.object(c, "emit") as emit, patch.object(c, "now", return_value=T), \
             patch.object(c, "direct", side_effect=AssertionError), \
             patch.object(c, "private_lines", side_effect=AssertionError):
            self.assertIsNone(c.plan(self.root,None,T,slot,review=True))
            emit.assert_called_once_with("reserved",slot)
            with patch.object(c,"read_sharp",return_value={"observed_at":c.stamp(T),"lines":[{"line":9}]}) as read:
                with self.assertRaises(ValueError):
                    c.complete(self.root,slot,T)
                receipt = c.complete(self.root,slot,T,review=True)
                read.assert_called_once()
                self.assertEqual(receipt["review_of"],"2030-01-02-810")
                self.assertEqual(receipt["lines"][0]["route"],"sharp feed")
                self.assertEqual(receipt["observed_at"],c.stamp(T))
                c.store(folder,receipt)
                self.assertFalse(spare(self.root,T)["spare"])
                self.assertFalse(spare(self.root,T,review=True)["spare"])
                with self.assertRaises(ValueError):
                    c.plan(self.root,None,T,slot,review=True)
                self.assertFalse(c.complete(self.root,slot,T,review=True)["sharp"]["attempted"])
                read.assert_called_once()

    def test_owner_check_requires_refused_empty_run_and_headroom(self):
        self.write()
        self.assertFalse(spare(self.root,T,review=True)["spare"])
        path=self.failed_slot()
        self.assertEqual(spare(self.root,T,review=True)["spare"],1)
        self.write(daily_used=4450)
        self.assertFalse(spare(self.root,T,review=True)["spare"])
        self.write()
        path.write_bytes(b"invalid")
        self.assertFalse(c.can_use_sharp(self.root,T,review=True)["spare"])

    def test_owner_check_does_not_override_other_stops(self):
        self.failed_slot(status="http_429")
        self.assertFalse(spare(self.root,T,review=True)["spare"])

    def test_owner_check_never_reuses_a_priced_run(self):
        self.failed_slot(matched=True)
        self.assertFalse(spare(self.root,T,review=True)["spare"])

    def test_owner_check_rechecks_before_call(self):
        self.failed_slot()
        slot = c.review_slot(T)
        with patch.object(c,"emit"),patch.object(c,"now",return_value=T):
            c.plan(self.root,None,T,slot,review=True)
        self.write(daily_used=4499)
        with patch.object(c,"read_sharp",side_effect=AssertionError) as read:
            self.assertFalse(c.complete(self.root,slot,T,review=True)["sharp"]["attempted"])
            read.assert_not_called()
            with self.assertRaises(ValueError):
                c.complete(self.root,slot,T+timedelta(days=1),review=True)
