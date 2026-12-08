"""The month files load to exactly the same matches as the single season files they replace."""
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gk_saves_fable as SAVES
import goalscorer_v3 as V3
import goalscorer_v3_board as BOARD
import pitchapi_player_logs as LOGS
import pitchapi_store as STORE
import shots_fable as SHOTS

REAL = Path(__file__).resolve().parents[2] / "data/goalscorer/pitchapi"
LEAGUES = ("epl", "serie-a", "la-liga", "bundesliga", "ligue-1")
PLACE = Path("data/goalscorer/pitchapi")


def single(path, season):
    """A season as the export wrote it until 8 Dec 2026: one file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(season, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
        handle.write(data)


def match(identity, date, **more):
    return dict({"id": identity, "date": date, "time_utc": date + "T15:00:00Z", "status": "finished"}, **more)


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "epl.json.gz"
        self.header = {"league": "epl", "league_id": "l_x", "season": None, "exported_at": "2026-12-08T06:31:00+00:00"}
        self.matches = {"m_b": match("m_b", "2026-11-29"), "m_a": match("m_a", "2026-12-05"), "m_c": match("m_c", "2026-12-06")}

    def test_month_files_read_back_as_the_single_file_did(self):
        single(self.path, dict(self.header, matches=self.matches))
        before = STORE.read(self.path)
        self.path.unlink()
        written = STORE.write(self.path, self.header, self.matches)
        self.assertEqual([str(file.relative_to(self.tmp.name)) for file in written], ["epl/2026-11.json.gz", "epl/2026-12.json.gz"])
        after = STORE.read(self.path)
        self.assertEqual(after, before)
        self.assertEqual(list(after["matches"]), ["m_a", "m_b", "m_c"])           # id order, as the single file had it
        self.assertTrue(STORE.exists(self.path))

    def test_nothing_saved_reads_as_empty(self):
        self.assertEqual(STORE.read(self.path), {})
        self.assertFalse(STORE.exists(self.path))

    def test_an_old_single_file_is_still_read_and_a_month_file_wins(self):
        single(self.path, dict(self.header, matches=self.matches))
        newer = dict(self.matches["m_a"], status="finished", extra=1)
        STORE.write(self.path, dict(self.header, exported_at="2026-12-09T06:31:00+00:00"),
                    {"m_a": newer, "m_d": match("m_d", "2026-12-08")}, months=["2026-12"])
        season = STORE.read(self.path)
        self.assertEqual(sorted(season["matches"]), ["m_a", "m_b", "m_c", "m_d"])
        self.assertEqual(season["matches"]["m_a"], newer)
        self.assertEqual(season["exported_at"], "2026-12-09T06:31:00+00:00")
        self.assertNotIn("month", season)

    def test_only_the_named_month_is_rewritten(self):
        STORE.write(self.path, self.header, self.matches)
        november = Path(self.tmp.name) / "epl/2026-11.json.gz"
        untouched = november.read_bytes()
        self.matches["m_e"] = match("m_e", "2026-12-08")
        written = STORE.write(self.path, dict(self.header, exported_at="later"), self.matches, months={"2026-12"})
        self.assertEqual([file.name for file in written], ["2026-12.json.gz"])
        self.assertEqual(november.read_bytes(), untouched)
        self.assertEqual(sorted(STORE.read(self.path)["matches"]), ["m_a", "m_b", "m_c", "m_e"])

    def test_a_match_moved_to_another_month_leaves_no_copy_behind(self):
        STORE.write(self.path, self.header, self.matches)
        self.matches["m_b"] = match("m_b", "2026-12-01")
        STORE.write(self.path, self.header, self.matches, months={"2026-11", "2026-12"})
        self.assertFalse((Path(self.tmp.name) / "epl/2026-11.json.gz").exists())
        self.assertEqual(STORE.read(self.path)["matches"]["m_b"]["date"], "2026-12-01")

    def test_a_match_with_no_date_is_filed_by_kick_off_or_apart(self):
        self.assertEqual(STORE.month_of({"date": None, "time_utc": "2026-10-03T14:00:00Z"}), "2026-10")
        self.assertEqual(STORE.month_of({"id": "m_x"}), "undated")


@unittest.skipUnless(any(STORE.exists(REAL / f"{league}.json.gz") for league in LEAGUES), "no saved matches in this checkout")
class RealSeasons(unittest.TestCase):
    """Today's saved seasons, written both ways, give every reader exactly the same matches."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old, cls.new = Path(cls.tmp.name) / "old", Path(cls.tmp.name) / "new"
        cls.names, cls.total = [], 0
        for league in LEAGUES:
            for name in (f"{league}-2025-2026.json.gz", f"{league}.json.gz"):
                season = STORE.read(REAL / name)
                if not season:
                    continue
                single(cls.old / PLACE / name, season)
                STORE.write(cls.new / PLACE / name, season, season["matches"])
                cls.names.append((league, name))
                cls.total += len(season["matches"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_month_files_hold_the_same_matches(self):
        self.assertGreater(self.total, 1000)
        for _, name in self.names:
            old, new = STORE.read(self.old / PLACE / name), STORE.read(self.new / PLACE / name)
            self.assertFalse((self.new / PLACE / name).exists())
            self.assertGreater(len(STORE.month_files(self.new / PLACE / name)), 1)
            self.assertEqual(list(new["matches"]), list(old["matches"]), name)
            self.assertEqual(new, old, name)

    def test_the_shots_and_saves_models_load_the_same_matches(self):
        for league in LEAGUES:
            shots = SHOTS.load_league(self.old / PLACE, league)
            self.assertGreater(len(shots), 100)
            self.assertEqual(SHOTS.load_league(self.new / PLACE, league), shots)
            self.assertEqual(SAVES.load_league(self.new / PLACE, league), SAVES.load_league(self.old / PLACE, league))

    def test_the_goalscorer_engine_and_board_load_the_same_matches(self):
        for league, name in self.names:
            season = V3.load_season(self.old / PLACE / name, league)
            self.assertGreater(len(season), 50)
            self.assertEqual(V3.load_season(self.new / PLACE / name, league), season)
        history = BOARD.load_history(self.old)
        self.assertGreater(len(history), 1000)
        self.assertEqual(BOARD.load_history(self.new), history)

    def test_the_player_logs_read_the_same_export(self):
        for _, name in self.names:
            self.assertEqual(LOGS.read_export(self.new / PLACE / name), LOGS.read_export(self.old / PLACE / name))


if __name__ == "__main__":
    unittest.main()
