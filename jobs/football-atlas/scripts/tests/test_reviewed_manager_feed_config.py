"""The reviewed coach links must point at distinct, registered identities."""
from datetime import date
import json
from pathlib import Path
import unittest


CONFIG = Path(__file__).resolve().parents[1] / "config"


class ReviewedManagerFeedConfig(unittest.TestCase):
    def test_reviewed_links_are_complete_and_one_to_one(self):
        identities = json.loads((CONFIG / "manager-atlas-identities.json").read_text(encoding="utf-8"))
        known = {row["id"] for row in identities["managers"]}
        links = json.loads((CONFIG / "manager-feed-coaches.json").read_text(encoding="utf-8"))
        owners = {}
        for number, row in links.items():
            with self.subTest(coach_number=number):
                self.assertTrue(number.isascii() and number.isdecimal())
                self.assertEqual(str(int(number)), number)
                self.assertTrue(row.get("managerId"))
                self.assertIn(row["managerId"], known)
                self.assertIsInstance(row.get("evidence"), str)
                self.assertTrue(row["evidence"].strip())
                self.assertEqual(date.fromisoformat(row["reviewedAt"]).isoformat(), row["reviewedAt"])
                self.assertNotIn(row["managerId"], owners)
                owners[row["managerId"]] = number


if __name__ == "__main__":
    unittest.main()
