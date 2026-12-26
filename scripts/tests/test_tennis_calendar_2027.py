"""The 2027 ATP calendar, checked on the names OnCourt itself lists for the season (export of 26 Dec 2026)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tennis_tournament_category import CALENDARS, resolve_category

ATP250 = (
    ("2027-01-04", "Brisbane International - Brisbane"), ("2027-01-04", "Hong Kong Tennis Open - Hong Kong"),
    ("2027-01-11", "Adelaide International - Adelaide"), ("2027-01-11", "ASB Classic - Auckland"),
    ("2027-02-01", "Open Occitanie - Montpellier"), ("2027-02-08", "Argentina Open - Buenos Aires"),
    ("2027-02-15", "Delray Beach Open - Delray Beach"), ("2027-02-22", "BCI Seguros Chile Open - Santiago"),
    ("2027-03-29", "Tiriac Open - Bucharest"), ("2027-03-29", "US Men's Clay Court Championship - Houston"),
    ("2027-03-29", "Grand Prix Hassan II - Marrakech"), ("2027-05-17", "Gonet Geneva Open - Geneva"),
    ("2027-06-07", "Libema Open - 's-Hertogenbosch"), ("2027-06-07", "Boss Open - Stuttgart"),
    ("2027-06-21", "Mallorca Championships - Mallorca"), ("2027-06-21", "Lexus Eastbourne Open - Eastbourne"),
    ("2027-07-12", "Plava Laguna Croatia Open - Umag"), ("2027-07-12", "Nordea Open - Bastad"),
    ("2027-07-12", "EFG Swiss Open - Gstaad"), ("2027-07-19", "Generali Open - Kitzbuhel"),
    ("2027-07-19", "Millennium Estoril Open - Estoril"), ("2027-07-26", "Mifel Tennis Open - Los Cabos"),
    ("2027-08-23", "Winston-Salem Open - Winston-Salem"), ("2027-09-20", "Chengdu Open - Chengdu"),
    ("2027-09-20", "Hangzhou Open - Hangzhou"), ("2027-10-18", "Almaty Open - Almaty"),
    ("2027-10-18", "Bybit Stockholm Open - Stockholm"), ("2027-10-18", "Grand Prix Auvergne-Rhone-Alpes - Lyon"),
    ("2027-11-08", "European Open - Brussels"),
)
ATP500 = (
    ("2027-02-08", "Dallas Open - Dallas"), ("2027-02-08", "ABN AMRO Open - Rotterdam"),
    ("2027-02-15", "Qatar ExxonMobil Open - Doha"), ("2027-02-15", "Rio Open - Rio de Janeiro"),
    ("2027-02-22", "Abierto Mexicano Telcel - Acapulco"), ("2027-02-22", "Dubai Duty Free Tennis Championships - Dubai"),
    ("2027-04-12", "Barcelona Open Banc Sabadell - Barcelona"), ("2027-04-12", "BMW Open - Munich"),
    ("2027-05-17", "Hamburg Open - Hamburg"), ("2027-06-14", "Terra Wortmann Open - Halle"),
    ("2027-06-14", "HSBC Championships - London"), ("2027-07-26", "Mubadala DC Open - Washington"),
    ("2027-09-27", "Japan Open Tennis Championships - Tokyo"), ("2027-09-27", "China Open - Beijing"),
    ("2027-10-25", "Swiss Indoors Basel - Basel"), ("2027-10-25", "Erste Bank Open - Vienna"),
)
MASTERS = (
    ("2027-03-01", "BNP Paribas Open - Indian Wells"), ("2027-03-15", "Miami Open - Miami"),
    ("2027-04-05", "Monte-Carlo Rolex Masters - Monte-Carlo"), ("2027-04-19", "Mutua Madrid Open - Madrid"),
    ("2027-05-03", "Internazionali BNL d'Italia - Rome"), ("2027-08-02", "National Bank Open - Toronto"),
    ("2027-08-09", "Cincinnati Open - Cincinnati"), ("2027-10-04", "Rolex Shanghai Masters - Shanghai"),
    ("2027-11-01", "Rolex Paris Masters - Paris"),
)


class Calendar2027(unittest.TestCase):
    def test_every_2027_event_gets_its_level_and_can_be_priced(self):
        self.assertEqual((len(ATP250), len(ATP500), len(MASTERS)), (29, 16, 9))
        for level, events in (("ATP250", ATP250), ("ATP500", ATP500), ("Masters 1000", MASTERS)):
            for day, name in events:
                with self.subTest(name):
                    got = resolve_category(name, day, 2, 4)
                    self.assertEqual((got["official_category"], got["model_bucket"], got["season"]), (level, level, 2027))
                    self.assertTrue(got["candidate_eligible"])
                    self.assertEqual(got["best_of"], 3)

    def test_the_source_named_is_the_2027_calendar(self):
        self.assertIn("2027", resolve_category("Brisbane International - Brisbane", "2027-01-04", 2, 4)["category_source"])
        self.assertIn("2026", resolve_category("Brisbane International - Brisbane", "2026-01-05", 2, 4)["category_source"])

    def test_the_canadian_masters_moves_city_with_the_year(self):
        self.assertEqual(resolve_category("National Bank Open - Montreal", "2026-08-03", 3, 4)["official_category"], "Masters 1000")
        self.assertEqual(resolve_category("National Bank Open - Montreal", "2027-08-02", 3, 4)["official_category"], "Unknown")
        self.assertEqual(resolve_category("National Bank Open - Toronto", "2026-08-03", 3, 4)["official_category"], "Unknown")

    def test_team_events_slams_and_challengers_are_as_before(self):
        self.assertFalse(resolve_category("United Cup - Australia", "2027-01-04", 2, 4)["candidate_eligible"])
        self.assertFalse(resolve_category("Laver Cup - London", "2027-09-20", 2, 4)["candidate_eligible"])
        self.assertEqual(resolve_category("Australian Open - Melbourne", "2027-01-18", 4, 4)["best_of"], 5)
        self.assertEqual(resolve_category("Brisbane Challenger - Brisbane", "2027-02-01", 1, 4)["official_category"], "Challenger")

    def test_a_year_without_a_calendar_is_still_refused(self):
        self.assertNotIn(2028, CALENDARS)
        self.assertEqual(resolve_category("Brisbane International - Brisbane", "2028-01-03", 2, 4)["official_category"], "Unknown")


if __name__ == "__main__":
    unittest.main()
