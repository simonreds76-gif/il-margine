import base64
import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match_archive_backup as backup
import match_archive_size as size
import soccer_data_feed as feed

ROOT = "football-evidence-v1/match-evidence-v1/"
NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


def body(doc):
    raw = json.dumps(doc).encode()
    sha = hashlib.sha256(raw).hexdigest()
    saved = json.dumps({"encoding": "gzip+base64", "sha256": sha, "body": base64.b64encode(gzip.compress(raw, mtime=0)).decode()}).encode()
    return sha, saved


class Archive:
    """Stands in for the private storage: a flat mapping of path -> bytes, listed one folder level at a time."""
    def __init__(self, files):
        self.files, self.fetched = dict(files), []

    def listing(self, prefix, limit, offset):
        names = {}
        for path, data in self.files.items():
            if path.startswith(prefix):
                head, _, rest = path[len(prefix):].partition("/")
                names[head] = {"name": head, "id": None} if rest else {"name": head, "id": "x", "metadata": {"size": len(data)}}
        return [names[n] for n in sorted(names)][offset:offset + limit]

    def fetch(self, path):
        self.fetched.append(path)
        return self.files[path]


def current(kickoff):
    return json.dumps({"fixture": {"id": 1, "event_date": kickoff}, "resources": {}}).encode()


class ArchiveBackup(unittest.TestCase):
    def setUp(self):
        self.sha_a, self.body_a = body({"match": "a"})
        self.sha_b, self.body_b = body({"match": "b"})
        self.archive = Archive({
            ROOT + f"bodies/{self.sha_a}.json": self.body_a,
            ROOT + f"bodies/{self.sha_b}.json": self.body_b,
            ROOT + "fixtures/101/current.json": current("2026-12-05T15:00:00+00:00"),
            ROOT + "fixtures/101/history/lineups/aa.json": b'{"status":"confirmed"}',
            ROOT + "fixtures/102/current.json": current("2026-11-01T15:00:00+00:00"),
            ROOT + "fixtures/102/history/stats/bb.json": b'{"status":"available"}',
        })

    def run_backup(self, folder):
        return backup.backup(self.archive.listing, self.archive.fetch, Path(folder), NOW, page=2)

    def test_every_saved_file_is_copied_once_and_checked_against_its_name(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.run_backup(folder)
            self.assertEqual((report["bodies"], report["bodies_new"], report["fixtures"], report["fixtures_refreshed"]), (2, 2, 2, 2))
            kept = Path(folder) / "match-evidence-v1"
            self.assertEqual((kept / "bodies" / self.sha_a[:2] / f"{self.sha_a}.json").read_bytes(), self.body_a)
            self.assertTrue((kept / "fixtures/101/history/lineups/aa.json").exists())
            self.assertTrue((kept / "fixtures/102/current.json").exists())
            self.archive.fetched.clear()
            again = self.run_backup(folder)
            self.assertEqual((again["bodies_new"], again["fixtures_refreshed"]), (0, 1))
            self.assertEqual(self.archive.fetched, [ROOT + "fixtures/101/current.json"])

    def test_a_fixture_still_within_two_weeks_of_kick_off_is_read_again_and_gains_its_new_history(self):
        with tempfile.TemporaryDirectory() as folder:
            self.run_backup(folder)
            self.archive.files[ROOT + "fixtures/101/history/stats/cc.json"] = b'{"status":"available"}'
            self.archive.files[ROOT + "fixtures/102/history/stats/dd.json"] = b'{"status":"late"}'
            self.run_backup(folder)
            kept = Path(folder) / "match-evidence-v1/fixtures"
            self.assertTrue((kept / "101/history/stats/cc.json").exists())
            self.assertFalse((kept / "102/history/stats/dd.json").exists())

    def test_a_body_that_does_not_match_its_checksum_stops_the_run_and_is_not_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            self.archive.files[ROOT + f"bodies/{self.sha_b}.json"] = self.body_a
            with self.assertRaisesRegex(ValueError, "checksum"):
                self.run_backup(folder)
            self.assertFalse((Path(folder) / "match-evidence-v1/bodies" / self.sha_b[:2] / f"{self.sha_b}.json").exists())

    def test_other_saved_folders_are_copied_too(self):
        with tempfile.TemporaryDirectory() as folder:
            self.archive.files[ROOT + "notes/2026/run.json"] = b"{}"
            report = self.run_backup(folder)
            self.assertEqual(report["other_files"], 1)
            self.assertTrue((Path(folder) / "match-evidence-v1/notes/2026/run.json").exists())


def answer(status):
    reply = requests.Response()
    reply.status_code, reply._content = status, b"ok"
    return reply


class BusyStorage(unittest.TestCase):
    """23 December: one 503 among 3,000 small reads ended the whole run."""
    def call(self, kind, answers):
        send = mock.Mock(side_effect=answers)
        store = SimpleNamespace(base="https://storage.example", http=SimpleNamespace(get=send, post=send))
        with mock.patch.object(feed.time, "sleep") as sleep:
            try:
                if kind == "fetch":
                    result = backup.storage_fetch(store)("a.json")
                else:
                    result = size.storage_listing(store)("a/", 10, 0)
            except Exception as error:
                result = error
        return result, send.call_count, [c.args[0] for c in sleep.call_args_list]

    def test_a_busy_reply_or_a_dropped_connection_is_tried_again(self):
        for trouble in (answer(503), answer(429), requests.ConnectionError("dropped"), requests.Timeout("slow")):
            result, calls, waits = self.call("fetch", [trouble, answer(200)])
            self.assertEqual((result, calls, waits), (b"ok", 2, [2]))

    def test_the_folder_listing_is_tried_again_too(self):
        good = answer(200)
        good._content = b"[]"
        self.assertEqual(self.call("listing", [answer(503), good])[:2], ([], 2))

    def test_a_long_outage_still_fails_the_run(self):
        result, calls, waits = self.call("fetch", [answer(503)] * 9)
        self.assertIsInstance(result, requests.HTTPError)
        self.assertEqual((calls, waits), (4, [2, 5, 15]))

    def test_a_missing_file_or_a_refused_key_is_not_retried(self):
        for status in (400, 401, 403, 404):
            result, calls, _ = self.call("fetch", [answer(status)] * 9)
            self.assertIsInstance(result, requests.HTTPError)
            self.assertEqual(calls, 1)


if __name__ == "__main__":
    unittest.main()
