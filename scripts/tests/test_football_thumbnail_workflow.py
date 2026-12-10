from pathlib import Path
import sys
import unittest
import yaml

ROOT=Path(__file__).resolve().parents[2]


class ThumbnailWorkflow(unittest.TestCase):
    def test_player_writer_changes_run_the_thumbnail_contract(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/football-image-backup.yml").read_bytes())
        paths = workflow[True]["pull_request"]["paths"]
        for writer in ("football_player_map.py", "football_identity_map.py", "football_thumbnails.py"):
            self.assertIn("scripts/" + writer, paths)


    def test_private_writer_has_its_own_gate_uses_archive_lock_and_commits_only_manifest_and_maps(self):
        wf=yaml.safe_load((ROOT/".github/workflows/football-image-backup.yml").read_bytes())
        job=wf["jobs"]["images"]
        self.assertEqual(job["concurrency"],{"group":"match-archive-backup","cancel-in-progress":False})
        upload=next(s for s in job["steps"] if "football_thumbnails.py --archive" in s.get("run",""))
        gate="vars.FOOTBALL_IDENTITY_THUMBNAILS_ENABLED == 'true'"
        self.assertIn(gate,upload["if"])
        commit=next(s for s in job["steps"] if "git add -- images/thumbnails.json" in s.get("run",""))
        self.assertIn("steps.upload.outcome",commit["if"])
        self.assertEqual(commit["working-directory"],"archive-copy")
        self.assertEqual([x.strip() for x in commit["run"].splitlines() if x.strip().startswith("git add")],
                         ["git add -- images/thumbnails.json images/thumbnail-partials.json identity/players.json identity/clubs.json identity/leagues.json identity/takedowns.json"])
        self.assertIn("push_football_image_archive.py thumbnails",commit["run"])
        self.assertNotIn("--rebase",commit["run"])
        sync = next(s for s in job["steps"] if "football_image_takedowns.py --archive" in s.get("run", ""))
        self.assertLess(job["steps"].index(sync), job["steps"].index(upload))
        self.assertLess(job["steps"].index(upload),job["steps"].index(commit))
        self.assertNotIn("FOOTBALL_IDENTITY_PUBLIC_EXPORT_ENABLED",str(job))
