import sqlite3
import unittest

from fable_forward import append
from fable_theo_ladder import append_ladder, ladder_observations


class FullLadderTests(unittest.TestCase):
    def test_view_keeps_ladder_separate_and_migrates_existing_database(self):
        row = dict(playerId=101, playerName="Keeper", teamName="Villarreal", marketType="goalkeeperSaves",
                   line=1.5, side="over", at="2026-12-12T17:40:00Z",
                   scannerHorizon=None, scannerFairOdds=1.72, scannerModelName="gk-saves-glm",
                   theoFairOdds={"gk-saves-glm":{"base":1.8}}, books={"Bet365":1.9})
        # 18:30 UTC kickoff. The prediction can be saved before an outcome is available.
        doc = dict(schemaVersion=1, capture_kind="theo-full-ladder", status="done",
                   fixture=dict(id="123", start="2026-12-12T18:30:00Z", tournamentId=8, home="Villarreal", away="Rayo"),
                   markets=[dict(marketType="goalkeeperSaves",status="done",at=row["at"])], rows=[row])
        incoming = list(ladder_observations(doc,"2026-12-12T17:45:00Z"))
        self.assertEqual(len(incoming),1)
        with sqlite3.connect(":memory:") as db:
            append(db,[])
            self.assertEqual(append_ladder(db,incoming),(1,0))
            self.assertEqual(append_ladder(db,incoming),(0,0))
            self.assertEqual(db.execute("select kind,source_event,source_player,market,scanner_fair_odds,outcome_value "
                                        "from research_observations where capture_kind='theo-full-ladder'").fetchall(),
                             [("theo-ladder","123","101","goalkeeper_saves",1.72,None)])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("delete from theo_full_ladder")
        self.assertEqual(list(ladder_observations(doc,"2026-12-12T17:39:59Z")),[])
