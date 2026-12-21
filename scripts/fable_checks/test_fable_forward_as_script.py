"""The scheduled job starts fable_forward.py as a script, so the join is __main__ and not a module called
fable_forward. The other tests import it and cannot see a fault that only shows on that path. This one starts the
real script, the way run-fable-forward.ps1 does, on a window with no captures, and lets it run to the end twice."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1]/"fable_forward.py"


class StartedAsAScript(unittest.TestCase):
    def test_the_real_script_runs_through_every_stage_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("props", "value", "archive/identity", "archive/registry", "golden", "scratch"):
                (root/folder).mkdir(parents=True)
            for name in ("players", "clubs", "leagues", "review"):
                (root/"archive/identity"/(name+".json")).write_text("{}", encoding="utf-8")
            (root/"archive/registry/state.json").write_text('{"teams":{}}', encoding="utf-8")
            with closing(sqlite3.connect(root/"warehouse.sqlite3")) as db:
                db.executescript("""
                  create table observation(id integer primary key, provider text not null, route text not null,
                    started text not null, ended text, status int, quota text, sha text);
                  create table body(sha text primary key, size int not null, raw blob not null);
                  create table fixture(provider text not null, match_id text not null, competition text, league_id text,
                    season text, when_utc text not null, home_id text, away_id text, home text, away text,
                    home_score int, away_score int, source_observation integer not null, primary key(provider,match_id));
                """)
            command = [sys.executable, "-E", "-s", "-B", str(SCRIPT), "--first", "2026-12-01", "--last", "2026-12-14",
                       "--props", str(root/"props"), "--value", str(root/"value"), "--warehouse", str(root/"warehouse.sqlite3"),
                       "--out", str(root/"out"), "--archive", str(root/"archive"), "--golden", str(root/"golden"),
                       "--min-free-gb", "0", "--min-commit-headroom-gb", "0", "--memory-cap-mb", "0"]
            modes = []
            for _ in range(2):
                done = subprocess.run(command, cwd=SCRIPT.parent, env={**os.environ, "ILMARGINE_SCRATCH": str(root/"scratch")},
                                      capture_output=True, text=True, timeout=300)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                report = json.loads((root/"out/report.json").read_text(encoding="utf-8"))
                self.assertEqual(set(report["run"]["minutes_by_stage"]), {"read_inputs", "choose", "resolve", "append", "export"})
                modes.append(report["run"]["unchanged_fixtures"]["mode"])
            self.assertEqual(modes, ["full", "skip-unchanged"])
            self.assertTrue((root/"out/quotes.csv.gz").is_file())
            self.assertEqual(list((root/"scratch").iterdir()), [])          # the run's scratch folder is gone


if __name__ == "__main__":
    unittest.main()
