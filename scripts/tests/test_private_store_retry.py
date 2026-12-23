"""The shared storage helper rides out a brief database blip (23 December: a 503 and a 520 each ended a job)."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import soccer_data_feed as feed

ENV = {"NEXT_PUBLIC_SUPABASE_URL": "https://nuqcgzbagxtbxlqrhtvc.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "test"}


def answer(status, body=None):
    reply = requests.Response()
    reply.status_code, reply._content = status, json.dumps(body or {}).encode()
    return reply


BUCKET_OK = answer(200, {"id": feed.BUCKET, "public": False})


class PrivateStoreRetry(unittest.TestCase):
    def setUp(self):
        self.http = mock.Mock(headers={})
        for patch in (mock.patch.dict(os.environ, ENV), mock.patch.object(feed.requests, "Session", return_value=self.http)):
            patch.start()
            self.addCleanup(patch.stop)
        self.sleep = mock.patch.object(feed.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.http.get.side_effect = [BUCKET_OK]
        self.store = feed.PrivateStore()
        self.http.get.reset_mock()

    def test_opening_the_store_rides_out_a_blip(self):
        self.http.get.side_effect = [answer(503), BUCKET_OK]
        feed.PrivateStore()
        self.assertEqual(self.http.get.call_count, 2)

    def test_a_read_is_tried_again(self):
        for trouble in (answer(503), answer(520), answer(429), requests.ConnectionError("dropped"), requests.Timeout("slow")):
            self.http.get.reset_mock()
            self.http.get.side_effect = [trouble, answer(200, {"a": 1})]
            self.assertEqual(self.store.get("queue.json"), {"a": 1})
            self.assertEqual(self.http.get.call_count, 2)

    def test_a_missing_file_is_still_none_at_once(self):
        self.http.get.side_effect = [answer(400, {"statusCode": "404"})]
        self.assertIsNone(self.store.get("queue.json"))
        self.sleep.assert_not_called()

    def test_saving_over_a_file_is_tried_again(self):
        self.http.post.side_effect = [answer(520), answer(200)]
        self.assertTrue(self.store.put("queue.json", {"a": 1}))
        self.assertEqual(self.http.post.call_count, 2)

    def test_a_create_only_save_is_never_repeated(self):
        """Claims guard call limits and one-time messages. A repeat could meet its own first copy and look already taken."""
        self.http.post.side_effect = [answer(520), answer(200)]
        with self.assertRaises(requests.HTTPError):
            self.store.put("claim.json", {"a": 1}, replace=False)
        self.assertEqual(self.http.post.call_count, 1)

    def test_a_long_outage_and_a_refused_key_still_fail(self):
        self.http.get.side_effect = [answer(503)] * 9
        with self.assertRaises(requests.HTTPError):
            self.store.get("queue.json")
        self.assertEqual((self.http.get.call_count, [c.args[0] for c in self.sleep.call_args_list]), (4, [2, 5, 15]))
        self.http.get.reset_mock()
        self.http.get.side_effect = [answer(403)] * 9
        with self.assertRaises(requests.HTTPError):
            self.store.get("queue.json")
        self.assertEqual(self.http.get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
