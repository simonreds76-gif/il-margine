import subprocess
import tempfile
import unittest
from pathlib import Path

from fable_dataset import checked_main_revision


class MainSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        self.source = self.repo / "builder.py"
        self.source.write_text("pass\n", encoding="utf-8")
        self.git("add", "builder.py")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "Fixture")
        self.main = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.main)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()

    def test_accept_clean_fetched_main(self):
        self.assertEqual(checked_main_revision(self.repo, self.main), self.main)

    def test_refuse_branch_and_obsolete_main(self):
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "--allow-empty", "-qm", "Branch change")
        branch = self.git("rev-parse", "HEAD")
        for revision in (self.main, branch):
            with self.assertRaises(ValueError):
                checked_main_revision(self.repo, revision)
        self.git("update-ref", "refs/remotes/origin/main", branch)
        with self.assertRaises(ValueError):
            checked_main_revision(self.repo, self.main)

    def test_refuse_local_or_staged_changes_and_untracked_helpers(self):
        extra = self.repo / "extra.py"
        extra.write_text("pass\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            checked_main_revision(self.repo, self.main)
        extra.unlink()
        self.source.write_text("# edited\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            checked_main_revision(self.repo, self.main)
        self.git("add", "builder.py")
        with self.assertRaises(ValueError):
            checked_main_revision(self.repo, self.main)
