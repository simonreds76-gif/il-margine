"""Data releases published straight to the live site are copied back into golden, so a golden deploy never brings
back old fixtures or archives (10 Dec 2026: the homepage fixtures went empty that way)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync_live_data_to_golden as S


def git(repo, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def write(repo, path, text):
    target = Path(repo) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


class Sync(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        git(self.repo, "init", "-q", "-b", "golden")
        write(self.repo, "src/data/atlas-fixtures.json", '{"checkedAt": "2026-12-02"}')
        write(self.repo, "public/football-atlas/index-old.json", "old")
        write(self.repo, "src/app/page.tsx", "site v1")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base", when="2026-12-02T12:00:00")
        git(self.repo, "checkout", "-q", "-b", "release")
        write(self.repo, "src/data/atlas-fixtures.json", '{"checkedAt": "2026-12-08"}')
        write(self.repo, "public/football-atlas/index-new.json", "new")
        write(self.repo, "src/app/page.tsx", "site from the release")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "data release", when="2026-12-08T20:00:00")
        self.live = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "golden")
        write(self.repo, "src/app/page.tsx", "site v2 (newer code on golden)")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "golden code change", when="2026-12-10T10:00:00")

    def test_newer_live_data_comes_into_golden_and_code_is_left_alone(self):
        taken = S.sync(self.repo, self.live)
        self.assertEqual(sorted(taken), ["public/football-atlas/index-new.json", "src/data/atlas-fixtures.json"])
        self.assertIn("2026-12-08", (Path(self.repo) / "src/data/atlas-fixtures.json").read_text())
        self.assertEqual((Path(self.repo) / "src/app/page.tsx").read_text(), "site v2 (newer code on golden)")
        self.assertTrue((Path(self.repo) / "public/football-atlas/index-old.json").exists())   # never deletes

    def test_golden_data_newer_than_the_live_release_is_kept(self):
        write(self.repo, "src/data/atlas-fixtures.json", '{"checkedAt": "2026-12-10"}')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "newer data on golden", when="2026-12-10T11:00:00")
        taken = S.sync(self.repo, self.live)
        self.assertEqual(taken, ["public/football-atlas/index-new.json"])
        self.assertIn("2026-12-10", (Path(self.repo) / "src/data/atlas-fixtures.json").read_text())

    def test_nothing_to_do_when_golden_already_has_it(self):
        S.sync(self.repo, self.live)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "synced", when="2026-12-10T12:00:00")
        self.assertEqual(S.sync(self.repo, self.live), [])

    def test_only_release_data_folders_are_ever_copied(self):
        self.assertIn("src/data/atlas-fixtures.json", S.DATA_PATHS)
        self.assertNotIn("src", S.DATA_PATHS)
        self.assertTrue(all(p.startswith(("public/", "src/data/")) for p in S.DATA_PATHS))


class Workflow(unittest.TestCase):
    def test_it_runs_after_the_atlas_job_and_on_a_timer_and_only_adds_data(self):
        import yaml
        flow = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github/workflows/live-data-to-golden.yml").read_text())
        on = flow.get("on", flow.get(True))
        self.assertEqual(on["workflow_run"]["workflows"], ["Football Atlas Weekly Pinnacle"])
        self.assertTrue(on["schedule"])
        steps = flow["jobs"]["sync"]["steps"]
        self.assertIn("fotmob.com", steps[0]["run"])
        save = next(s for s in steps if s.get("name") == "Save to golden")
        self.assertIn("git add -A src/data public", save["run"])
        self.assertIn("conclusion != 'cancelled'", flow["jobs"]["sync"]["if"])   # also after a partly failed atlas run


if __name__ == "__main__":
    unittest.main()
