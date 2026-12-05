from __future__ import annotations

import runpy
import unittest
from pathlib import Path

MODEL = runpy.run_path(str(Path(__file__).resolve().parents[1] / "goalscorer-model.py"))
team_key = MODEL["_team_key"]

# Club names as the line-up feed spells them, against the names in the player match logs.
# A club whose feed name does not reach its history key gets no forecast for any starter.
FEED_TO_HISTORY = (
    ("Bayer 04 Leverkusen", "Bayer Leverkusen"),
    ("1. FC Union Berlin", "Union Berlin"),
    ("1. FSV Mainz 05", "Mainz 05"),
    ("FC Schalke 04", "Schalke 04"),
    ("SV Werder Bremen", "Werder Bremen"),
    ("RC Lens", "Lens"),
    ("Stade Brestois", "Brest"),
    ("Hull City", "Hull"),
    ("Coventry City", "Coventry"),
    ("Racing de Santander", "Racing Santander"),
)

# Feed names that already resolved; they must keep doing so.
ALREADY_MATCHED = (
    ("FC Augsburg", "Augsburg"),
    ("SC Freiburg", "Freiburg"),
    ("TSG Hoffenheim", "Hoffenheim"),
    ("RB Leipzig", "RasenBallsport Leipzig"),
    ("Borussia M'gladbach", "Borussia M.Gladbach"),
    ("1. FC Köln", "FC Cologne"),
    ("Deportivo La Coruña", "Deportivo La Coruna"),
    ("Levante UD", "Levante"),
    ("Olympique Lyonnais", "Lyon"),
    ("Stade Rennais", "Rennes"),
)


class FeedClubNameTests(unittest.TestCase):
    def test_feed_club_names_reach_the_history_club(self) -> None:
        for feed_name, history_name in FEED_TO_HISTORY + ALREADY_MATCHED:
            with self.subTest(feed_name=feed_name):
                self.assertEqual(team_key(feed_name), team_key(history_name))


if __name__ == "__main__":
    unittest.main()
