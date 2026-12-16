"""The weekly Atlas job runs its code from main, over the data branch, without changing behaviour."""
import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import atlas_job_code as job  # noqa: E402

FLOW = ROOT / ".github/workflows/football-atlas-weekly.yml"
CODE = ROOT / "jobs/football-atlas/scripts"


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


class Repo:
    """A tiny data branch checkout with one script and one data file."""

    def __enter__(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.checkout, self.code = root / "checkout", root / "code/scripts"
        (self.checkout / "scripts/config").mkdir(parents=True)
        (self.checkout / "src/data").mkdir(parents=True)
        (self.checkout / "scripts/same.py").write_text("print('same')\n")
        (self.checkout / "scripts/old.py").write_text("print('old')\n")
        (self.checkout / "scripts/config/c.json").write_text("{}\n")
        (self.checkout / "src/data/release.json").write_text('{"v": 1}\n')
        git(self.checkout, "init", "-q")
        git(self.checkout, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        git(self.checkout, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
        (self.code / "config").mkdir(parents=True)
        (self.code / "same.py").write_text("print('same')\n")
        (self.code / "old.py").write_text("print('fixed on main')\n")
        (self.code / "new.py").write_text("print('new on main')\n")
        (self.code / "config/c.json").write_text("{}\n")
        return self

    def __exit__(self, *exc):
        self.folder.cleanup()


class Overlay(unittest.TestCase):
    def test_main_code_replaces_branch_code_and_the_checkout_stays_clean(self):
        with Repo() as r:
            result = job.overlay(r.code, r.checkout)
            self.assertEqual(result, {"identical": 2, "replaced": ["scripts/old.py"], "added": ["scripts/new.py"]})
            self.assertEqual((r.checkout / "scripts/old.py").read_text(), "print('fixed on main')\n")
            self.assertEqual((r.checkout / "scripts/new.py").read_text(), "print('new on main')\n")
            # The job's own clean-checkout checks must still pass.
            self.assertEqual(git(r.checkout, "status", "--porcelain"), "")

    def test_a_sparse_checkout_also_stays_clean(self):
        # The Championship job checks the data branch out sparsely; git drops the
        # skip-worktree bit on files inside the sparse cone, so replaced code must stay hidden too.
        with Repo() as r:
            git(r.checkout, "sparse-checkout", "set", "--cone", "scripts", "src/data")
            (r.code / "config/c.json").write_text('{"1": "reviewed"}\n')
            result = job.overlay(r.code, r.checkout)
            self.assertEqual(result["replaced"], ["scripts/config/c.json", "scripts/old.py"])
            self.assertEqual(git(r.checkout, "status", "--porcelain"), "")
            self.assertEqual((r.checkout / "scripts/config/c.json").read_text(), '{"1": "reviewed"}\n')

    def test_identical_code_changes_nothing_at_all(self):
        with Repo() as r:
            (r.code / "old.py").write_text("print('old')\n")
            (r.code / "new.py").unlink()
            self.assertEqual(job.overlay(r.code, r.checkout), {"identical": 3, "replaced": [], "added": []})
            self.assertEqual(git(r.checkout, "ls-files", "-v").split(), ["H", "scripts/config/c.json", "H", "scripts/old.py",
                                                                         "H", "scripts/same.py", "H", "src/data/release.json"])

    def test_data_changes_are_still_seen_and_committed_without_code(self):
        with Repo() as r:
            job.overlay(r.code, r.checkout)
            (r.checkout / "src/data/release.json").write_text('{"v": 2}\n')
            self.assertEqual(git(r.checkout, "status", "--porcelain").split(), ["M", "src/data/release.json"])
            git(r.checkout, "add", "--all", "--", "src/data/release.json")
            git(r.checkout, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "data")
            self.assertEqual(git(r.checkout, "show", "--name-only", "--format=", "HEAD").split(), ["src/data/release.json"])
            self.assertEqual(git(r.checkout, "show", "HEAD:scripts/old.py"), "print('old')\n")

    def test_refuses_links_and_empty_code(self):
        with Repo() as r:
            (r.code / "link.py").symlink_to(r.code / "same.py")
            with self.assertRaises(ValueError):
                job.overlay(r.code, r.checkout)
        with Repo() as r, tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(ValueError):
                job.overlay(Path(empty), r.checkout)


class VendoredCode(unittest.TestCase):
    ENTRY = ["football_atlas_weekly.py", "manager_atlas_weekly.py", "refresh-manager-atlas.py", "atlas_fixture_board.py",
             "atlas_covered_history.py", "football_atlas_update.py", "refresh-return-atlas.py", "package-manager-release.py",
             "build-manager-atlas.py", "atlas_production_release.py", "football_atlas_holds.py",
             "manager_feed_coaches.py", "tests/test_football_atlas_weekly.py", "tests/test_atlas_covered_history.py",
             "tests/football-atlas.test.mjs", "tests/test_manager_feed_coaches.py"]
    # Loaded on purpose from this commit through the job's shared football tools path.
    SHARED = {"soccer_data_feed", "hosted_match_store", "hosted_match_consumers", "football_feed_fixtures",
              "football_feed_consumers", "football_feed_news"}
    THIRD_PARTY = {"requests", "yaml"}

    def test_entry_points_and_tests_the_job_runs_are_here(self):
        for name in self.ENTRY:
            self.assertTrue((CODE / name).is_file(), name)
        self.assertTrue(list(CODE.glob("tests/test_manager*.py")))
        self.assertTrue(list(CODE.glob("config/*.json")))

    def test_every_local_import_resolves_inside_the_job_code(self):
        missing = set()
        for path in CODE.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name.split(".")[0] for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module.split(".")[0]] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
                for name in names:
                    if (name in sys.stdlib_module_names or name in self.SHARED or name in self.THIRD_PARTY
                            or (CODE / (name + ".py")).is_file() or name.startswith("test_")):
                        continue
                    missing.add(f"{path.relative_to(CODE)}: {name}")
        self.assertEqual(sorted(missing), [])

    def test_json_config_is_valid(self):
        for path in CODE.glob("config/*.json"):
            json.loads(path.read_text(encoding="utf-8"))


class Workflow(unittest.TestCase):
    def setUp(self):
        self.jobs = yaml.safe_load(FLOW.read_text())["jobs"]

    def check_job(self, name, first_code_step):
        steps = self.jobs[name]["steps"]
        names = [s.get("name") for s in steps]
        data = next(i for i, s in enumerate(steps) if s.get("with", {}).get("ref") == "codex/fair-odds-daily-pitch-20260908")
        load = names.index("Load the weekly job code from main")
        use = names.index("Run the job code from main")
        self.assertLess(data, load)
        self.assertLess(load, use)
        self.assertLess(use, names.index(first_code_step))
        self.assertEqual(steps[load]["with"]["ref"], "${{ github.sha }}")
        self.assertIs(steps[load]["with"]["persist-credentials"], False)
        self.assertEqual(sorted(steps[load]["with"]["sparse-checkout"].split()),
                         ["/jobs/football-atlas/", "/scripts/atlas_job_code.py"])
        run = steps[use]["run"]
        self.assertIn("atlas_job_code.py", run)
        self.assertIn('rm -rf .atlas-job-code', run)
        # The code checkout never stays inside the publication checkout.
        self.assertLess(run.index("mv .atlas-job-code"), run.index("atlas_job_code.py"))

    def test_refresh_job_uses_main_code_before_any_test_or_update(self):
        self.check_job("refresh", "Check collector and archive invariants")

    def test_championship_job_uses_main_code_before_its_tests(self):
        self.check_job("championship", "Test independent extension contract")

    def test_data_still_comes_from_and_goes_to_the_data_branch(self):
        for job_name in ("refresh", "championship"):
            refs = [s["with"]["ref"] for s in self.jobs[job_name]["steps"]
                    if s.get("uses", "").startswith("actions/checkout") and "ref" in s.get("with", {}) and "path" not in s["with"]]
            self.assertEqual(refs, ["codex/fair-odds-daily-pitch-20260908"], job_name)


if __name__ == "__main__":
    unittest.main()
