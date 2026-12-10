import importlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    return result.stdout


def commit_file(repo, path, data):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    git(repo, "add", "--", path)
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-qm", "Save " + path)


class ArchivePush(unittest.TestCase):
    def setUp(self):
        self.helper = importlib.import_module("push_football_image_archive")

    def competing_writers(self, local_path, remote_path):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        remote, other, runner = (root / name for name in ("remote", "other", "runner"))
        git(root, "init", "--bare", "-b", "main", str(remote))
        git(root, "clone", str(remote), str(other))
        commit_file(other, "registry/state.json", b"{}")
        git(other, "push", "origin", "HEAD:main")
        git(root, "clone", "--depth=1", remote.as_uri(), str(runner))
        git(runner, "config", "user.name", "Runner")
        git(runner, "config", "user.email", "runner@example.invalid")
        commit_file(runner, local_path, b"image job")
        commit_file(other, remote_path, b"concurrent job")
        git(other, "push", "origin", "HEAD:main")
        return runner, remote

    def test_price_writer_wins_first_push_both_outputs_survive_on_shallow_checkout(self):
        for stage, path in (("originals", "images/player/123.webp"),
                            ("thumbnails", "images/thumbnails.json")):
            with self.subTest(stage=stage):
                runner, remote = self.competing_writers(path, "prices/board.json")
                with patch.object(self.helper.time, "sleep"):
                    self.assertTrue(self.helper.push_archive(runner, stage))
                self.assertEqual(git(remote, "show", "main:" + path), b"image job")
                self.assertEqual(git(remote, "show", "main:prices/board.json"), b"concurrent job")

    def test_changed_thumbnail_inputs_hold_stale_manifest_even_if_git_would_merge(self):
        runner, remote = self.competing_writers("images/thumbnails.json", "identity/players.json")
        with patch.object(self.helper.time, "sleep"):
            self.assertFalse(self.helper.push_archive(runner, "thumbnails"))
        self.assertEqual(git(remote, "ls-tree", "--name-only", "main", "images/thumbnails.json"), b"")
        self.assertEqual(git(remote, "show", "main:identity/players.json"), b"concurrent job")

    def test_overlapping_original_changes_keep_both_commits_and_abort_the_rebase(self):
        path = "images/index.json"
        runner, remote = self.competing_writers(path, path)
        original_commit = git(runner, "rev-parse", "HEAD")
        with patch.object(self.helper.time, "sleep"):
            self.assertFalse(self.helper.push_archive(runner, "originals"))
        self.assertEqual(git(runner, "rev-parse", "HEAD"), original_commit)
        self.assertEqual(git(runner, "status", "--porcelain"), b"")
        self.assertEqual(git(remote, "show", "main:" + path), b"concurrent job")

    def test_third_retry_can_succeed_and_a_fourth_rejection_fails(self):
        for final_status in (0, 1):
            with self.subTest(final_status=final_status):
                pushes = iter((1, 1, 1, final_status))
                calls = []

                def simulate(repo, *args):
                    calls.append(args[0])
                    if args[0] == "push":
                        return next(pushes)
                    return int(args[:3] == ("merge-base", "--is-ancestor", "HEAD"))

                with patch.object(self.helper, "git", simulate), patch.object(self.helper.time, "sleep"):
                    self.assertEqual(self.helper.push_archive(Path("."), "originals"), final_status == 0)
                self.assertEqual([cmd for cmd in calls if cmd in ("push", "fetch", "rebase")],
                                 ["push"] + ["fetch", "rebase", "push"] * 3)


class ImageWorkflow(unittest.TestCase):
    def test_both_commits_use_the_retry_helper_and_its_changes_run_ci(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/football-image-backup.yml").read_bytes())
        helper = "scripts/push_football_image_archive.py"
        self.assertIn(helper, wf[True]["pull_request"]["paths"])
        steps = {s.get("name"): s for s in wf["jobs"]["images"]["steps"]}
        for step, stage in (("Save the private copy", "originals"),
                            ("Save the verified thumbnail manifest and image states", "thumbnails")):
            command = steps[step]["run"]
            self.assertIn("python ../" + helper + " " + stage, command)
            self.assertLess(command.index("git commit"), command.index("python ../"))
