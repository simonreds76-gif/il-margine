import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import second_divisions as sd

HEAD = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSCH,PSCD,PSCA,B365CH,B365CD,B365CA\n"
CONFIG = {"crests": {"Bari": "/b.webp"}, "leagues": {"serie-b": {"code": "I2", "name": "Serie B", "clubs": {"Bari": "Bari", "Spal": "SPAL", "Lecco": "Lecco"}}},
          "notPlayed": {"serie-b": [{"season": "2025-2026", "club": "Lecco", "without": "odds"}]}}
NOW = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)
OLD = HEAD + "I2,10/09/2025,Bari,Spal,1,0,H,2,3,4,2.1,3.2,3.9\nI2,12/09/2025,Lecco,Bari,0,3,A,,,,,,\n"
RUN = HEAD + "I2,05/09/2026,Bari,Spal,2,2,D,9,9,9,2.1,3.2,3.9\n"


def fetcher(files):
    return lambda start, code: files.get(start, HEAD).encode() if files.get(start, HEAD) is not None else None


class SecondDivisions(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / "src/data").mkdir(parents=True)
        self.addCleanup(self.folder.cleanup)

    def run_job(self, files, now=NOW):
        return sd.refresh(self.root, now, fetcher(files), CONFIG)

    def rows(self, manifest, kind):
        return sd.unpack(json.loads((self.root / "public" / manifest["leagues"]["serie-b"][kind].lstrip("/")).read_text()))

    def test_first_build_splits_finished_seasons_from_the_running_one(self):
        manifest, changed = self.run_job({2025: OLD, 2026: RUN})
        self.assertTrue(changed)
        self.assertEqual(self.rows(manifest, "history")["2025-2026"], [["2025-09-10", "Bari", "SPAL", 1, 0, 2.1, 3.2, 3.9, 4]])
        self.assertEqual(self.rows(manifest, "current"), {"2026-2027": [["2026-09-05", "Bari", "SPAL", 2, 2, 2.1, 3.2, 3.9, 4]]})
        self.assertEqual(manifest["leagues"]["serie-b"]["matches"], 2)

    def test_pinnacle_first_until_it_went_stale(self):
        row = dict(PSCH="2", PSCD="3.4", PSCA="4", B365CH="2.1", B365CD="3.2", B365CA="3.9")
        self.assertEqual(sd.odds_of(row, "2025-07-22")[3], 1)
        self.assertEqual(sd.odds_of(row, "2025-07-23")[3], 4)
        self.assertEqual(sd.odds_of({**row, "PSCH": "1.01"}, "2024-01-01")[3], 4)    # odds that do not add up are not used

    def test_an_update_adds_matches_and_touches_only_the_running_season(self):
        first, _ = self.run_job({2025: OLD, 2026: RUN})
        second, changed = self.run_job({2025: None, 2026: RUN + "I2,19/12/2026,Spal,Bari,0,1,A,,,,3,3.2,2.5\n"})
        self.assertTrue(changed)
        self.assertEqual(first["leagues"]["serie-b"]["history"], second["leagues"]["serie-b"]["history"])
        self.assertEqual(len(self.rows(second, "current")["2026-2027"]), 2)
        self.assertEqual(self.run_job({2026: RUN + "I2,19/12/2026,Spal,Bari,0,1,A,,,,3,3.2,2.5\n"})[1], False)
        self.assertEqual(len(list((self.root / sd.FOLDER).glob("*.json"))), 3)       # previous file kept for open tabs

    def test_a_changed_or_missing_result_stops_the_job(self):
        self.run_job({2025: OLD, 2026: RUN})
        with self.assertRaisesRegex(ValueError, "changed from 2-2 to 3-2"):
            self.run_job({2026: RUN.replace("2,2,D", "3,2,H")})
        with self.assertRaisesRegex(ValueError, "has gone"):
            self.run_job({2026: HEAD})

    def test_published_odds_are_not_rewritten(self):
        self.run_job({2025: OLD, 2026: RUN})
        manifest, changed = self.run_job({2026: RUN.replace("2.1,3.2,3.9", "2.2,3.2,3.6")})
        self.assertFalse(changed)

    def test_yesterday_waits_and_unfinished_matches_are_left_out(self):
        manifest, _ = self.run_job({2025: OLD, 2026: RUN + "I2,23/12/2026,Spal,Bari,0,1,A,,,,3,3.2,2.5\nI2,01/12/2026,Lecco,Bari,,,,,,,,,\n"})
        self.assertEqual(manifest["leagues"]["serie-b"]["through"], "2026-09-05")

    def test_a_checked_score_replaces_a_wrong_one(self):
        fix = {"serie-b": [{"date": "2026-09-05", "home": "Bari", "away": "SPAL", "score": [2, 3]}]}
        manifest, _ = sd.refresh(self.root, NOW, fetcher({2025: OLD, 2026: RUN}), {**CONFIG, "corrections": fix})
        self.assertEqual(self.rows(manifest, "current")["2026-2027"][0][3:5], [2, 3])

    def test_bad_rows_and_new_clubs_stop_the_job(self):
        for extra, words in (("I2,19/12/2026,Newco,Bari,0,1,A,,,,,,\n", "no site name for Newco"), ("I2,19/12/2026,Spal,Bari,0,1,H,,,,,,\n", "disagree"),
                             ("I2,19/12/2026,Bari,Spal,0,1,A,,,,,,\n", "listed twice"), ("E1,19/12/2026,Spal,Bari,0,1,A,,,,,,\n", "wrong division")):
            with self.assertRaisesRegex(ValueError, words):
                self.run_job({2025: OLD, 2026: RUN + extra})

    def test_a_new_season_moves_the_last_one_to_the_fixed_file(self):
        self.run_job({2025: OLD, 2026: RUN})
        summer = datetime(2027, 7, 20, tzinfo=timezone.utc)
        manifest, changed = self.run_job({2027: None}, summer)
        self.assertTrue(changed)
        self.assertIn("2026-2027", self.rows(manifest, "history"))
        self.assertEqual(self.rows(manifest, "current"), {})
        self.assertFalse(self.run_job({2027: None}, summer)[1])
        manifest, _ = self.run_job({2027: HEAD + "I2,21/08/2027,Bari,Spal,1,1,D,,,,2,3.2,4\n"}, datetime(2027, 8, 25, tzinfo=timezone.utc))
        self.assertEqual(manifest["leagues"]["serie-b"]["matches"], 3)

    def test_the_real_setup_names_every_club_once(self):
        config = json.loads(sd.CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(set(config["leagues"]), {"serie-b", "segunda", "bundesliga-2", "ligue-2"})
        self.assertEqual({v["code"] for v in config["leagues"].values()}, {"I2", "SP2", "D2", "F2"})


if __name__ == "__main__":
    unittest.main()
