from datetime import date
import unittest

from pathlib import Path
from unittest import mock
import io
import json
import tempfile

import matchday_coach_check as check
from matchday_coach_check import audit, league_coaches, league_page, official_appointment, read_rosters, same_coach

CLUBS = {
    "palace": {
        "club": "Crystal Palace", "name": "Thomas Frank", "rosterClub": "Crystal Palace",
        "rosterName": "T. Frank", "rosterAppointedOn": "2026-11-16", "appointedOn": "2026-11-16",
        "source": "https://www.cpfc.co.uk/news/frank", "league": "Premier League",
    },
}


class MatchdayCoaches(unittest.TestCase):
    PAGE = """<table class="wikitable"><tr><th rowspan="2">Team</th><th rowspan="2">Manager</th><th rowspan="2">Captain</th>
        <th colspan="2">Shirt sponsor</th></tr><tr><th>Front</th><th>Sleeve</th></tr>
        <tr><td>Crystal Palace</td><td><span class="flagicon"><img src="x.svg"></span> <a>Thomas Frank</a><sup class="reference">[1]</sup></td><td>A</td><td>B</td><td>C</td></tr>
        <tr><td>Ipswich Town</td><td><i>Vacant</i></td><td>A</td><td>B</td><td>C</td></tr>
        <tr><td>Hull City</td><td>Sergej Jakirović</td><td>A</td><td>B</td><td>C</td></tr></table>
        <table class="wikitable"><tr><th>Team</th><th>Outgoing manager</th><th>Manner of departure</th><th rowspan="2">Date of vacancy</th>
        <th>Position in the table</th><th>Incoming manager</th><th>Date of appointment</th></tr>
        <tr><td>Crystal Palace</td><td>Oliver Glasner</td><td>End of contract</td><td rowspan="2">Pre-season</td><td>Pierre Sage</td><td>15 June 2026</td></tr>
        <tr><td>Hull City</td><td>Someone Else</td><td>Sacked</td><td>Other Man</td><td>1 July 2026<sup class="reference">[2]</sup></td></tr>
        <tr><td>Crystal Palace</td><td>Pierre Sage</td><td>Sacked</td><td>12 November 2026</td><td>20th</td><td>Thomas Frank</td><td>16 November 2026</td></tr>
        <tr><td>Ipswich Town</td><td>Gary O'Neil</td><td>Sacked</td><td>20 December 2026</td><td>19th</td><td></td><td></td></tr></table>"""

    def test_reads_current_coach_start_and_empty_seats_from_a_league_page(self):
        self.assertEqual(league_coaches(self.PAGE), {
            "crystal palace": ("Thomas Frank", date(2026, 11, 16)),
            "ipswich town": (None, date(2026, 12, 20)),
            "hull city": ("Sergej Jakirović", None),
        })
        with self.assertRaises(ValueError):
            league_coaches("<table><tr><th>Team</th><th>Points</th></tr></table>")

    def test_season_page_changes_in_july(self):
        self.assertEqual(league_page("La Liga", date(2026, 12, 25)), "2026–27 La Liga")
        self.assertEqual(league_page("La Liga", date(2027, 6, 30)), "2026–27 La Liga")
        self.assertEqual(league_page("La Liga", date(2027, 7, 1)), "2027–28 La Liga")

    def test_same_person_with_a_longer_name_accents_or_interim_note(self):
        self.assertTrue(same_coach("Luis García", "Luis García Plaza"))
        self.assertTrue(same_coach("Ruben Amorim", "Rúben Amorim"))
        self.assertTrue(same_coach("Carles Martínez Novell", "Carles Martínez"))
        self.assertTrue(same_coach("Sone Aluko (caretaker)", "Sone Aluko (interim)"))
        self.assertFalse(same_coach("Paco López", "Diego López"))
        self.assertFalse(same_coach("Frank", "Frank Lampard"))
        self.assertFalse(same_coach(None, "Frank Lampard"))

    def test_an_empty_seat_is_reported_and_an_interim_is_left_alone(self):
        rows = {("Premier League", "crystal palace"): (None, date(2026, 12, 20))}
        report = audit(CLUBS, rows, date(2026, 12, 25), None, None)
        item, = report["changes"]
        self.assertTrue(item["vacant"])
        self.assertEqual((item["name"], item["previous"], item["appointedOn"]), ("No coach yet", "Thomas Frank", "2026-12-20"))
        interim = {"palace": {**CLUBS["palace"], "name": "Sone Aluko (interim)", "interim": True}}
        self.assertEqual(audit(interim, rows, date(2026, 12, 25), None, None)["rosterOnly"], 1)
        nobody = {"palace": {**CLUBS["palace"], "name": None, "rosterName": "Vacant"}}
        self.assertEqual(audit(nobody, rows, date(2026, 12, 25), None, None)["rosterOnly"], 1)

    def test_one_league_down_is_said_and_the_rest_still_checked(self):
        def read(league, today):
            if league == "Serie A":
                raise OSError("refused")
            return {"crystal palace": ("Thomas Frank", None)}
        rows, missing = read_rosters(date(2026, 12, 25), read)
        self.assertEqual(missing, ["Serie A"])
        self.assertIn(("Premier League", "crystal palace"), rows)
        lecce = {"lecce": {**CLUBS["palace"], "club": "Lecce", "league": "Serie A"}}
        held, = audit(lecce, rows, date(2026, 12, 25), None, None, missing)["held"]
        self.assertEqual(held["reason"], "Coaches not checked: the Serie A page could not be read")

    def test_no_league_readable_fails_with_a_plain_message(self):
        with tempfile.TemporaryDirectory() as folder:
            review = Path(folder, "review.json"); review.write_text(json.dumps({"clubs": CLUBS}))
            argv = ["x", "--review", str(review), "--output", str(Path(folder, "out.json"))]
            with mock.patch("sys.argv", argv), mock.patch.object(check, "league_roster", side_effect=OSError("403")), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out, self.assertRaises(SystemExit) as stop:
                check.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("Coaches not checked", out.getvalue())

    def test_every_club_on_file_has_its_name_in_the_league_pages(self):
        clubs = json.loads(Path(__file__).resolve().parents[2].joinpath("src/data/matchday-manager-review.json").read_text(encoding="utf-8"))["clubs"]
        self.assertEqual(len({(c["league"], c["rosterClub"]) for c in clubs.values()}), 96)
        self.assertNotIn("Man Utd", {c["rosterClub"] for c in clubs.values()})

    def test_monday_checks_club_weekday_only_checks_recent_or_different_rows(self):
        rows = {("Premier League", "crystal palace"): ("Thomas Frank", date(2026, 11, 16))}
        def check_present(url, coach):
            self.assertIn("cpfc.co.uk", url)
            self.assertEqual(coach, "Thomas Frank")
            return True
        def unused(*args):
            self.fail("Unexpected source lookup")
        self.assertEqual(audit(CLUBS, rows, date(2026, 12, 14), check_present, unused)["verified"], 1)
        self.assertEqual(audit(CLUBS, rows, date(2026, 12, 15), unused, unused)["rosterOnly"], 1)
        recent = {"palace": {**CLUBS["palace"], "appointedOn": "2026-12-14"}}
        self.assertEqual(audit(recent, rows, date(2026, 12, 15), check_present, unused)["verified"], 1)

    def test_change_requires_two_sources_and_reports_source_holds(self):
        rows = {("Premier League", "crystal palace"): ("New Coach", date(2026, 12, 14))}
        unconfirmed = audit(CLUBS, rows, date(2026, 12, 15), None, lambda *_: None)
        self.assertEqual(unconfirmed["changes"], [])
        self.assertEqual(unconfirmed["held"][0]["club"], "Crystal Palace")
        verified = audit(CLUBS, rows, date(2026, 12, 15), None, lambda *_: ("https://news.google.com/rss/articles/ABC", date(2026, 12, 14)))
        item, = verified["changes"]
        self.assertEqual(item["name"], "New Coach")
        self.assertEqual(item["appointedOn"], "2026-12-14")
        self.assertEqual(item["secondarySource"], "https://en.wikipedia.org/wiki/2026%E2%80%9327_Premier_League")

    def test_search_accepts_only_recent_official_appointment_headlines(self):
        def xml(title, source):
            return f"""<rss><channel><item><title>{title}</title><source url="{source}">Publisher</source>
            <link>https://news.google.com/rss/articles/ABC</link><pubDate>Mon, 14 Dec 2026 09:00:00 GMT</pubDate>
            </item></channel></rss>"""
        args = ("cpfc.co.uk", "New Coach", date(2026, 12, 14), date(2026, 12, 15))
        good = "Crystal Palace appoint New Coach as head coach"
        self.assertIsNone(official_appointment(xml(good, "https://cpfc.co.uk.other.example"), *args))
        self.assertIsNone(official_appointment(xml("Crystal Palace could appoint New Coach as head coach", "https://www.cpfc.co.uk"), *args))
        self.assertIsNone(official_appointment(xml("New Coach appointed Crystal Palace Women head coach", "https://www.cpfc.co.uk"), *args))
        url, day = official_appointment(xml(good, "https://www.cpfc.co.uk"), *args)
        self.assertIn("news.google.com", url)
        self.assertEqual(day, date(2026, 12, 14))
        self.assertIsNotNone(official_appointment(xml("New Coach, nuevo entrenador del Málaga CF", "https://www.cpfc.co.uk"), *args))
        # Without a start date in the league page, the 90-day window still applies.
        self.assertIsNotNone(official_appointment(xml(good, "https://www.cpfc.co.uk"), "cpfc.co.uk", "New Coach", None, date(2026, 12, 15)))


if __name__ == "__main__":
    unittest.main()
