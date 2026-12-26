from datetime import date
import unittest

from matchday_coach_check import archive_links


class TestMatchdayArchiveLinks(unittest.TestCase):
    def test_confirmed_changes_link_only_to_unique_archive_identities(self):
        managers = [
            {"id": "mgr-1", "name": "Édin Terzić"},
            {"id": "mgr-2", "name": "José Contreras"},
            {"id": "mgr-3", "name": "Jose Contreras"},
        ]
        changes = [
            {"club": "A", "name": "Edin Terzic", "source": "https://club-a.example/hire", "secondarySource": "https://league.example/a"},
            {"club": "B", "name": "Jose Contreras", "source": "https://club-b.example/hire", "secondarySource": "https://league.example/b"},
            {"club": "C", "name": "New Coach", "source": "https://club-c.example/hire", "secondarySource": "https://league.example/c"},
        ]
        rows = archive_links(changes, managers)
        self.assertEqual(rows[0]["archiveId"], "mgr-1")
        self.assertEqual(rows[0]["archiveUrl"], "https://ilmargine.bet/manager-atlas?manager=mgr-1")
        self.assertEqual(rows[1]["archiveStatus"], "ambiguous")
        self.assertEqual(rows[2]["archiveStatus"], "record-needed")
        self.assertIsNone(rows[2].get("archiveUrl"))
        self.assertEqual(rows[2]["identityEvidence"], [changes[2]["source"], changes[2]["secondarySource"]])
