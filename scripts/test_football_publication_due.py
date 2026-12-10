import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from football_publication_due import should_publish, latest_change


class PublicationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.current = Path(tmp.name) / "map.json.gz"
        self.candidate = Path(tmp.name) / "new.json.gz"
        self.candidate.write_bytes(gzip.compress(b'{"new":true}', mtime=0))
        self.now = datetime(2026, 12, 11, 0, 5, tzinfo=timezone.utc)

    def test_new_and_deleted_map(self):
        self.assertTrue(should_publish(self.current, self.candidate, lambda: None, self.now))
        self.assertFalse(should_publish(self.current, self.candidate, lambda: self.now, self.now))

    def test_unchanged_content_skips_even_with_different_gzip_metadata(self):
        self.current.write_bytes(gzip.compress(b'{"new":true}', mtime=12345))
        self.assertFalse(should_publish(self.current, self.candidate, lambda: self.fail("history requested"), self.now))

    def test_changed_document_waits_full_day_including_across_midnight(self):
        self.current.write_bytes(gzip.compress(b'{}', mtime=0))
        for elapsed, expected in [(timedelta(minutes=10), False), (timedelta(seconds=86399), False),
                                  (timedelta(days=1), True), (timedelta(days=2), True)]:
            with self.subTest(elapsed=elapsed):
                self.assertEqual(should_publish(self.current, self.candidate, lambda: self.now-elapsed, self.now), expected)

    def test_history_required_for_existing_file(self):
        self.current.write_bytes(gzip.compress(b'{}', mtime=0))
        with self.assertRaises(ValueError):
            should_publish(self.current, self.candidate, lambda: None, self.now)

    @patch("football_publication_due.subprocess.check_output")
    def test_history_scoped_to_exact_golden_revision_and_path(self, run):
        run.return_value = json.dumps([{"commit":{"committer":{"date":"2026-12-10T23:55:00Z"}}}])
        self.assertEqual(latest_change("test/repo", "resolved-sha"), self.now - timedelta(minutes=10))
        args = run.call_args.args[0]
        self.assertIn("sha=resolved-sha", args)
        self.assertIn("path=data/identity/map.json.gz", args)
        self.assertIn("per_page=1", args)
