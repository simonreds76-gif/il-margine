import unittest

from matchday_thumbnail_notice import messages


class MatchdayThumbnailNotice(unittest.TestCase):
    def test_every_gap_appears_and_messages_stay_within_telegram_limit(self):
        rows = [{"name": f"Name {i} \N{LATIN SMALL LETTER E WITH ACUTE}" * 8, "club": "Team", "kind": "player"} for i in range(70)]
        report = {"day": "2026-12-13", "missing": rows}
        rendered = list(messages(report))
        self.assertGreater(len(rendered), 1)
        self.assertTrue(all(len(body.encode()) < 4096 for body in rendered))
        for row in rows:
            self.assertEqual(sum(body.count(row["name"]) for body in rendered), 1)

    def test_empty_report_does_not_alert(self):
        self.assertEqual(list(messages({"day": "2026-12-13", "missing": []})), [])
