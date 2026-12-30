"""Golden and PC copies of the Bet365 props scraper, merged (16 Dec 2026).

Kept from golden: break point markets and the hosted Match Shape quotes branch that fails
the hosted job on error. Taken from the PC: whole-file writes, --defer-model-refresh and
the observers run after the lines file is saved.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bet365_merge", SCRIPTS / "tennis-props-scrape-bet365.py")
m = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(SCRIPTS))
spec.loader.exec_module(m)


def args(defer=False, dry=False):
    return types.SimpleNamespace(dry_run=dry, defer_model_refresh=defer)


class Writes(unittest.TestCase):
    def test_rows_are_written_whole_with_no_temp_left(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "lines.csv"
            m.write_rows(out, [{"a": "1", "b": "2"}], ["a", "b"])
            self.assertEqual(out.read_text(encoding="utf-8").splitlines(), ["a,b", "1,2"])
            self.assertEqual(sorted(p.name for p in Path(t).iterdir()), ["lines.csv"])


class Options(unittest.TestCase):
    def test_defer_option_is_accepted(self):
        # run-tennis-props-daily.py passes --defer-model-refresh to this script.
        r = subprocess.run([sys.executable, str(SCRIPTS / "tennis-props-scrape-bet365.py"), "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertIn("--defer-model-refresh", r.stdout)

    def test_break_point_markets_are_kept(self):
        self.assertEqual(m.BREAK_POINT_MARKETS, {"player_break_points", "match_break_points"})


class Observers(unittest.TestCase):
    def fake(self, name, **attrs):
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        return mod

    def test_old_quote_collectors_stay_off_and_the_running_ones_still_run(self):
        """Match Shape stopped on 30 Dec 2026; Sisal still reads the fresh quotes."""
        def stopped(*a, **k):
            raise AssertionError("a stopped collector was called")
        for hosted in (True, False):
            calls = []
            mods = {
                "tennis_match_shape_quotes": self.fake("q", capture_quotes=stopped),
                "tennis_match_shape_collect": self.fake("c", capture_shared=stopped),
                "sisal_capture_handoff": self.fake("s", run=lambda root, out: calls.append("sisal") or {"ok": 1}),
                "tennis_breakpoint_evidence": self.fake("b", ingest=lambda *a: calls.append("bp")),
            }
            with self.subTest(hosted=hosted), patch.dict(sys.modules, mods), patch.dict(os.environ, {"GITHUB_ACTIONS": "true"} if hosted else {}):
                if not hosted:
                    os.environ.pop("GITHUB_ACTIONS", None)
                m.run_capture_observers(args(False), Path("raw.json.gz"), {}, [])
                self.assertIn("sisal", calls)


if __name__ == "__main__":
    unittest.main()
