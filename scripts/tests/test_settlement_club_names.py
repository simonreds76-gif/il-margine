"""Bookmaker club spellings must still find the exact feed fixture (11 Dec 2026).

Five GK v1 tickets from 5-7 Dec stayed pending because "Strasbourg Alsace",
"Racing Club De Lens", "Venezia FC" and the like never equalled the feed's names.
The fixture is still pinned by competition and exact kickoff, both sides must fit,
and the answer must be unique.
"""
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from football_settlement_evidence import Evidence, same_club
from soccer_data_feed import LEAGUES, Pending

KICKOFF = datetime(2026, 12, 5, 19, 45, tzinfo=timezone.utc)


def fixture(league, home, away, kickoff=KICKOFF, fid=None):
    return dict(id=fid or f"{home}-{away}", competition_id=LEAGUES[league][0], status="finished",
                utc_date=kickoff.isoformat(), home_team=dict(id=home, name=home), away_team=dict(id=away, name=away))


def evidence(rows):
    feed = Mock()
    feed.clock.return_value = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
    feed.calendar.return_value = (rows, "")
    return Evidence(feed)


class ClubNames(unittest.TestCase):
    def test_stuck_tickets_find_their_fixture(self):
        cases = [("ligue-1", ("Strasbourg Alsace", "FC Lorient"), ("RC Strasbourg", "Lorient")),
                 ("ligue-1", ("Racing Club De Lens", "Le Havre AC"), ("RC Lens", "Le Havre")),
                 ("serie-a", ("SSC Napoli", "US Lecce"), ("Napoli", "Lecce")),
                 ("ligue-1", ("ESTAC Troyes", "Olympique Lyon"), ("Troyes", "Olympique Lyonnais")),
                 ("serie-a", ("Venezia FC", "Sassuolo Calcio"), ("Venezia", "Sassuolo"))]
        for league, ours, theirs in cases:
            with self.subTest(ours=ours):
                rows = [fixture(league, *theirs), fixture(league, "Other Home", "Other Away", fid="x")]
                found = evidence(rows).fixture(league, KICKOFF, *ours)
                self.assertEqual(found["id"], f"{theirs[0]}-{theirs[1]}")

    def test_sides_kickoff_and_competition_still_bind(self):
        rows = [fixture("serie-a", "Napoli", "Lecce")]
        for args in [("serie-a", KICKOFF, "US Lecce", "SSC Napoli"),
                     ("serie-a", KICKOFF.replace(minute=46), "SSC Napoli", "US Lecce"),
                     ("ligue-1", KICKOFF, "SSC Napoli", "US Lecce")]:
            with self.subTest(args=args), self.assertRaises(Pending):
                evidence(rows).fixture(*args)

    def test_two_possible_fixtures_are_never_guessed(self):
        rows = [fixture("la-liga", "Real Madrid", "Getafe"), fixture("la-liga", "Real Sociedad", "Getafe CF", fid="y")]
        with self.assertRaises(Pending):
            evidence(rows).fixture("la-liga", KICKOFF, "Real", "Getafe")

    def test_same_city_clubs_never_mix(self):
        pairs = [("AC Milan", "Inter"), ("Milan", "Inter Milan"), ("AC Milan", "Internazionale"),
                 ("Atletico Madrid", "Real Madrid"), ("Rayo Vallecano", "Real Madrid"), ("Getafe", "Atletico Madrid"),
                 ("Manchester United", "Manchester City"), ("Arsenal", "Tottenham Hotspur"), ("Chelsea", "Fulham"),
                 ("Lazio", "AS Roma"), ("Torino", "Juventus"), ("Genoa", "Sampdoria"), ("Espanyol", "Barcelona"),
                 ("Real Betis", "Sevilla"), ("Hertha BSC", "1. FC Union Berlin"), ("Paris FC", "Paris Saint-Germain"),
                 ("Everton", "Liverpool"), ("Hamburger SV", "FC St. Pauli")]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                self.assertFalse(same_club(a, b))
                self.assertFalse(same_club(b, a))

    def test_derby_settles_each_side_correctly(self):
        rows = [fixture("serie-a", "Inter", "Milan")]
        self.assertEqual(evidence(rows).fixture("serie-a", KICKOFF, "Inter Milan", "AC Milan")["id"], "Inter-Milan")
        with self.assertRaises(Pending):
            evidence(rows).fixture("serie-a", KICKOFF, "AC Milan", "Inter Milan")

    def test_same_club_rules(self):
        for a, b in [("Strasbourg Alsace", "RC Strasbourg"), ("Olympique Lyon", "Olympique Lyonnais"),
                     ("1. FC Cologne", "FC Köln"), ("Venezia FC", "Venezia"), ("Paris Saint-Germain", "Paris SG"),
                     ("Inter Milan", "Inter"), ("Internazionale", "Inter"), ("AC Milan", "Milan")]:
            with self.subTest(a=a, b=b):
                self.assertTrue(same_club(a, b))
        for a, b in [("Lens", "Lyon"), ("Paris FC", "Paris Saint-Germain"), ("Manchester United", "Manchester City"),
                     ("Inter", "Internacional Lisboa"), ("", "Lens"), ("FC", "AC")]:
            with self.subTest(a=a, b=b):
                self.assertFalse(same_club(a, b))


if __name__ == "__main__":
    unittest.main()
