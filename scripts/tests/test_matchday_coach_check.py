from datetime import date
import unittest

from matchday_coach_check import audit, official_appointment, roster_rows

CLUBS = {
    "palace": {
        "club": "Crystal Palace", "name": "Thomas Frank", "rosterClub": "Crystal Palace",
        "rosterName": "T. Frank", "rosterAppointedOn": "2026-11-16", "appointedOn": "2026-11-16",
        "source": "https://www.cpfc.co.uk/news/frank", "league": "Premier League",
    },
}


class MatchdayCoaches(unittest.TestCase):
    def test_roster_reads_only_current_table_and_preserves_coach_date(self):
        html = """<h2>Latest appointments</h2><table><tr><td>Crystal Palace</td><td>Sage</td></tr></table>
        <h2>Premier League managers (20 teams)</h2><table>
        <tr><td><a>Crystal Palace</a></td><td><a>T. Frank</a></td><td>16 Nov 2026</td></tr></table>"""
        self.assertEqual(roster_rows(html), {("Premier League", "crystal palace"): ("T. Frank", date(2026, 11, 16))})

    def test_monday_checks_club_weekday_only_checks_recent_or_different_rows(self):
        rows = {("Premier League", "crystal palace"): ("T. Frank", date(2026, 11, 16))}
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
        self.assertIn("dongqiudi.com", item["secondarySource"])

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


if __name__ == "__main__":
    unittest.main()
