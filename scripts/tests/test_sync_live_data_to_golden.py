"""Data releases published straight to the live site are copied back into golden, so a golden deploy never brings
back old fixtures or archives (10 Dec 2026: the homepage fixtures went empty that way)."""
import json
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
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = scratch.name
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


    def seed_covered(self, version, *, complete=True):
        for kind in ("board", "evidence", "history") if complete else ("board",):
            write(self.repo, f"public/football-atlas/covered/{kind}-{version}.json", "{}")
        write(self.repo, "src/data/covered-leagues-release.json", json.dumps({
            "version": version,
            "boardUrl": f"/football-atlas/covered/board-{version}.json",
            "historyUrl": f"/football-atlas/covered/history-{version}.json",
        }))

    def covered_sync_fixture(self, complete=True):
        old, previous, current = ("111111111111", "222222222222", "333333333333")
        self.seed_covered(old)
        self.seed_covered(previous)
        write(self.repo, "public/football-atlas/covered/notes.json", "{}")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "golden covered snapshots", when="2026-12-10T12:00:00")
        git(self.repo, "checkout", "-qb", "covered-live")
        for kind in ("board", "evidence", "history"):
            git(self.repo, "rm", f"public/football-atlas/covered/{kind}-{old}.json")
        self.seed_covered(current, complete=complete)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "new covered release", when="2026-12-10T13:00:00")
        live = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "golden")
        return live, old, previous, current

    def test_covered_retention_mirrors_the_published_pair(self):
        live, old, previous, current = self.covered_sync_fixture()
        taken = S.sync(self.repo, live)
        covered = Path(self.repo) / "public/football-atlas/covered"
        for kind in ("board", "evidence", "history"):
            self.assertIn(f"public/football-atlas/covered/{kind}-{old}.json", taken)
            self.assertFalse((covered / f"{kind}-{old}.json").exists())
            for version in (previous, current):
                self.assertTrue((covered / f"{kind}-{version}.json").is_file())
        self.assertTrue((covered / "notes.json").is_file())
        git(self.repo, "commit", "-qm", "sync", when="2026-12-10T14:00:00")
        self.assertEqual(S.sync(self.repo, live), [])

    def test_missing_live_evidence_never_prunes_or_replaces_the_manifest(self):
        live, old, previous, current = self.covered_sync_fixture(complete=False)
        self.assertEqual(S.sync(self.repo, live), [])
        self.assertIn(previous, (Path(self.repo) / "src/data/covered-leagues-release.json").read_text())
        self.assertTrue((Path(self.repo) / f"public/football-atlas/covered/board-{old}.json").exists())

    def test_newer_golden_covered_release_is_left_intact(self):
        live, old, previous, current = self.covered_sync_fixture()
        newer = "444444444444"
        self.seed_covered(newer)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "newer golden release", when="2026-12-10T14:00:00")
        self.assertEqual(S.sync(self.repo, live), [])
        self.assertIn(newer, (Path(self.repo) / "src/data/covered-leagues-release.json").read_text())

    def test_static_headroom_uses_the_golden_compressor_and_warns_strictly_below_two_mb(self):
        module = "scripts/compress-matchup-output.mjs"
        check = Path(__file__).resolve().parents[1] / "check_golden_static_headroom.mjs"
        for public_bytes, warn in [(148_000_000, False), (148_000_001, True), (151_000_000, True)]:
            result = (f"throw Error('Static output {public_bytes} exceeds 150000000 byte budget')"
                      if public_bytes > 150_000_000 else
                      f"return {{publicBytes:{public_bytes},maxPublicBytes:150000000}}")
            write(self.repo, module, "export function compressMatchupOutput(root, options) {"
                  "if (options?.write !== false) throw Error('headroom check must be read-only');"
                  + result + "}")
            run = subprocess.run(["node", str(check), self.repo], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual("::warning::" in run.stdout, warn, run.stdout)


class Workflow(unittest.TestCase):
    def test_it_runs_after_atlas_on_a_timer_and_checks_headroom(self):
        import yaml
        flow = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github/workflows/live-data-to-golden.yml").read_text())
        on = flow.get("on", flow.get(True))
        self.assertEqual(on["workflow_run"]["workflows"], ["Football Atlas Weekly Pinnacle", "Private tennis price moves"])
        self.assertTrue(on["schedule"])
        steps = flow["jobs"]["sync"]["steps"]
        self.assertIn("fotmob.com", steps[0]["run"])
        save = next(s for s in steps if s.get("name") == "Save to golden")
        self.assertIn("git add -A src/data public", save["run"])
        warning = next(s for s in steps if s.get("name") == "Check golden static headroom")
        self.assertIn("check_golden_static_headroom.mjs golden", warning["run"])
        self.assertIn("conclusion != 'cancelled'", flow["jobs"]["sync"]["if"])   # also after a partly failed atlas run


if __name__ == "__main__":
    unittest.main()
