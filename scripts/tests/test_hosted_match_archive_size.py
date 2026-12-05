import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match_archive_size as size


class Listing:
    """Stands in for the storage listing: folders hold rows, served in pages like the real service."""
    def __init__(self, folders):
        self.folders, self.calls = folders, []

    def __call__(self, prefix, limit, offset):
        self.calls.append((prefix, offset))
        return self.folders.get(prefix, [])[offset:offset + limit]


def stored(name, bytes_, when="2026-12-03T10:00:00Z"):
    return {"name": name, "id": "x", "created_at": when, "metadata": {"size": bytes_}}


class ArchiveSize(unittest.TestCase):
    def test_every_page_of_stored_bodies_is_counted_and_fixture_folders_are_counted_once(self):
        root = "football-evidence-v1/match-evidence-v1/"
        bodies = [stored(f"{i:064x}.json", 1000 + i) for i in range(5)]
        bodies[4]["created_at"] = "2026-12-05T09:00:00Z"
        listing = Listing({root + "bodies/": bodies,
                           root + "fixtures/": [{"name": "101", "id": None}, {"name": "102", "id": None}, {"name": "103", "id": None}]})
        report = size.measure(listing, page=2)
        self.assertEqual(report, {"bodies": 5, "body_bytes": 5010, "fixtures": 3,
                                  "first_saved": "2026-12-03", "last_saved": "2026-12-05"})
        self.assertEqual([c for c in listing.calls if c[0].endswith("bodies/")],
                         [(root + "bodies/", 0), (root + "bodies/", 2), (root + "bodies/", 4)])

    def test_an_empty_archive_reports_zero_not_an_error(self):
        self.assertEqual(size.measure(Listing({}), page=2),
                         {"bodies": 0, "body_bytes": 0, "fixtures": 0, "first_saved": None, "last_saved": None})


if __name__ == "__main__":
    unittest.main()
