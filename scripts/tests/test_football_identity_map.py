"""Step 2 uses only saved registry inputs and writes only the two private identity maps."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/football_identity_map.py"
WORKFLOW = ROOT / ".github/workflows/football-identity-map.yml"


class RegistryMap(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = {"leagues": [
            {"id": 92, "name": "East League", "country": "east"},
            {"id": 52, "name": "West League", "country": "west"},
            {"id": 94, "name": "Outside registry scope", "is_women": True},
        ], "worldcup": {"ids": [99922]}}
        self.teams = {"88501": {"name": "Union", "league_id": 92},
                      "77200": {"name": "Union", "league_id": 52},
                      "99922": {"name": None, "national": True}}
        self.save_registry()
        self.put("registry/players.json", {"ignored": "step 3"})
        self.put("match-evidence-v1/fixtures/fixture-history.json", ["original evidence"])
        self.put("bets/settled-history.json", ["original result"])

    def put(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def save_registry(self):
        self.put("registry/state.json", self.state)
        self.put("registry/teams.json", self.teams)

    def invoke(self, *args, success=True):
        result = subprocess.run([sys.executable, str(SCRIPT), "--archive", str(self.root), *args],
                                capture_output=True, text=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("88501", result.stdout + result.stderr)
        self.assertNotIn("Union", result.stdout + result.stderr)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def read_map(self, kind):
        rows = json.loads((self.root / "identity" / f"{kind}.json").read_text(encoding="utf-8"))
        self.assertTrue(all(key == row["id"] for key, row in rows.items()))
        return {row["ids"]["feed"]: row for row in rows.values()}

    def test_first_build_assigns_distinct_ids_and_uses_only_the_two_private_outputs(self):
        before = self.snapshot()
        totals = self.invoke()
        self.assertEqual(totals, {"clubs": 3, "new_clubs": 3, "leagues": 2, "new_leagues": 2})
        after = self.snapshot()
        self.assertEqual(set(after) - set(before), {"identity/clubs.json", "identity/leagues.json"})
        self.assertEqual(before, {p: after[p] for p in before})
        leagues, clubs = self.read_map("leagues"), self.read_map("clubs")
        self.assertEqual(set(leagues), {52, 92})
        self.assertEqual(leagues[52]["id"], "IML-0001")
        self.assertEqual(leagues[52]["country"], "west")
        self.assertEqual(clubs[77200]["id"], "IMC-00001")
        self.assertEqual(clubs[77200]["current_league"], leagues[52]["id"])
        self.assertEqual(clubs[88501]["current_league"], leagues[92]["id"])
        self.assertNotEqual(clubs[77200]["id"], clubs[88501]["id"])
        self.assertEqual(clubs[77200]["status"], "confirmed")
        self.assertTrue(clubs[99922]["national"])
        self.assertIsNone(clubs[99922]["name"])

    def test_order_and_reruns_do_not_change_either_map(self):
        self.invoke()
        initial = self.snapshot()
        self.state["leagues"].reverse()
        self.teams = dict(reversed(list(self.teams.items())))
        self.save_registry()
        self.assertEqual(self.invoke(), {"clubs": 3, "new_clubs": 0, "leagues": 2, "new_leagues": 0})
        for name in ("clubs", "leagues"):
            path = f"identity/{name}.json"
            self.assertEqual(self.snapshot()[path], initial[path])

    def test_missing_then_returning_ids_keep_identity_and_other_map_fields(self):
        self.invoke()
        previous = self.read_map("clubs")
        clubs_path = "identity/clubs.json"
        rows = json.loads(self.snapshot()[clubs_path])
        rows[previous[88501]["id"]]["image"] = {"blocked": True}
        rows[previous[88501]["id"]]["ids"]["pitchapi"] = "example"
        self.put(clubs_path, rows)
        former = self.teams.pop("99922")
        self.state["worldcup"]["ids"] = []
        self.teams["5"] = {"name": "New club", "league_id": 52}
        self.teams["88501"] = {"name": "Renamed club", "league_id": 52}
        self.state["leagues"][1]["name"] = "Renamed League"
        self.save_registry()
        self.assertEqual(self.invoke()["new_clubs"], 1)
        current = self.read_map("clubs")
        self.assertEqual(current[5]["id"], "IMC-00004")
        self.assertEqual(current[99922], previous[99922])
        self.assertEqual(current[88501]["id"], previous[88501]["id"])
        self.assertEqual(current[88501]["current_league"], "IML-0001")
        self.assertEqual(current[88501]["name"], "Renamed club")
        self.assertEqual(current[88501]["image"], {"blocked": True})
        self.assertEqual(current[88501]["ids"]["pitchapi"], "example")
        self.assertEqual(self.read_map("leagues")[52]["name"], "Renamed League")
        self.teams["99922"] = former
        self.save_registry()
        self.assertEqual(self.invoke()["new_clubs"], 0)
        self.assertEqual(self.read_map("clubs")[99922]["id"], previous[99922]["id"])

    def test_dry_run_returns_counts_without_writing(self):
        before = self.snapshot()
        self.assertEqual(self.invoke("--dry-run")["new_clubs"], 3)
        self.assertEqual(self.snapshot(), before)

    def test_world_cup_list_preserves_known_national_team_before_a_squad_arrives(self):
        self.state["worldcup"]["ids"].append(99200)
        self.save_registry()
        self.invoke()
        national = self.read_map("clubs")[99200]
        self.assertTrue(national["national"])
        self.assertIsNone(national["current_league"])
        self.assertIsNone(national["name"])

    def test_absent_league_is_retained_and_a_new_league_gets_the_next_id(self):
        self.invoke()
        self.state["leagues"][0] = {"id": 4, "name": "New League", "country": "north"}
        self.save_registry()
        self.assertEqual(self.invoke()["new_leagues"], 1)
        leagues = self.read_map("leagues")
        self.assertEqual(leagues[92]["id"], "IML-0002")
        self.assertEqual(leagues[4]["id"], "IML-0003")
        self.assertEqual(self.read_map("clubs")[88501]["current_league"], leagues[92]["id"])

    def test_missing_metadata_does_not_erase_a_known_national_team(self):
        self.invoke()
        self.state["worldcup"]["ids"] = []
        self.teams["99922"] = {"name": "West national team"}
        self.save_registry()
        self.invoke()
        national = self.read_map("clubs")[99922]
        self.assertEqual(national["name"], "West national team")
        self.assertTrue(national["national"])

    def test_invalid_reference_does_not_partially_update_the_maps(self):
        self.invoke()
        self.state["leagues"][0]["name"] = "Next name"
        self.teams["88501"]["league_id"] = 123456
        self.save_registry()
        before = self.snapshot()
        self.invoke(success=False)
        self.assertEqual(self.snapshot(), before)

    def test_incomplete_or_ambiguous_existing_maps_are_never_reseeded(self):
        self.invoke()
        rows = json.loads(self.snapshot()["identity/clubs.json"])
        rows["IMC-00002"]["ids"]["feed"] = rows["IMC-00001"]["ids"]["feed"]
        self.put("identity/clubs.json", rows)
        before = self.snapshot()
        self.invoke(success=False)
        self.assertEqual(self.snapshot(), before)
        (self.root / "identity/clubs.json").unlink()
        before = self.snapshot()
        self.invoke(success=False)
        self.assertEqual(self.snapshot(), before)


class Workflow(unittest.TestCase):
    def test_public_export_is_separately_gated_and_only_stages_the_projection(self):
        job=yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["public-export"]
        self.assertEqual(job["needs"],"map")
        self.assertIn("FOOTBALL_IDENTITY_PUBLIC_EXPORT_ENABLED == 'true'",job["if"])
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED == 'true'",job["if"])
        self.assertEqual(job["concurrency"]["group"],"football-public-identity-export")
        writer=next(s for s in job["steps"] if "git push" in s.get("run",""))
        self.assertEqual(writer["working-directory"],"golden")
        self.assertIn("GH_TOKEN",writer["env"])
        script=writer["run"]
        for before,after in (("git fetch","git checkout --detach"),("git checkout --detach","football_publication_due.py"),
                             ("football_publication_due.py","git add"),("git add","git push")):
            self.assertLess(script.index(before),script.index(after))
        self.assertNotIn("--rebase",script)
        self.assertNotIn("--force",script)
        self.assertEqual([line.strip() for line in writer["run"].splitlines() if line.strip().startswith("git add")],
                         ["git add -- data/identity/map.json.gz"])

    def test_private_job_waits_for_consent_and_successful_main_registry_and_only_commits_the_maps(self):
        flow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        events = flow.get("on", flow.get(True))
        self.assertEqual(events["workflow_run"]["workflows"], ["Football squad registry"])
        job = flow["jobs"]["map"]
        self.assertIn("vars.FOOTBALL_IDENTITY_MAP_ENABLED == 'true'", job["if"])
        self.assertIn("github.ref == 'refs/heads/main'", job["if"])
        self.assertIn("github.event.workflow_run.head_branch == 'main'", job["if"])
        self.assertIn("github.event.workflow_run.conclusion == 'success'", job["if"])
        self.assertNotIn("pull_request", job["if"])
        self.assertEqual(job["concurrency"], {"group": "match-archive-backup", "cancel-in-progress": False})
        self.assertEqual(flow["permissions"], {"contents": "read"})
        checkouts = [s for s in job["steps"] if s.get("with", {}).get("repository")]
        self.assertEqual(len(checkouts), 1)
        self.assertEqual(checkouts[0]["with"]["repository"], "simonreds76-gif/il-margine-match-archive")
        writer = next(s for s in job["steps"] if "football_evidence_handoff.py publish" in s.get("run", ""))
        self.assertEqual(writer["working-directory"], checkouts[0]["with"]["path"])
        adds = [line.strip() for line in writer["run"].splitlines() if line.strip().startswith("git add ")]
        self.assertEqual(adds, ["git add -- identity/leagues.json identity/clubs.json"])
