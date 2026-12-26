"""Live altitude must come from reviewed venues only.

oncourt_tours.altitude is wrong for many events (Antalya 1,472 m, Yokohama
2,333 m, Indian Wells 1,105 m: all near sea level), found 15 Dec 2026.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ctx = load("pricing_context_under_test", "scripts/tennis_pricing_context.py")
geo = load("context_geo_under_test", "scripts/refresh-tennis-context-research.py")

YOKOHAMA = {"id": 500, "name": "Yokohama Challenger", "country": "JPN", "court_id": "1", "rank": "1"}
STORED = {"500": {"id": 500, "name": "Yokohama Challenger", "court_id": "1", "altitude": 2333.0}}
KITZ = {"id": 600, "name": "Generali Open - Kitzbuhel", "country": "AUT", "court_id": "2", "rank": "2"}
REVIEWED = [{"event": "kitzbuhel", "country": "AUT", "court_id": "2", "valid_from": "2024-01-01",
             "valid_to": "2026-12-31", "altitude_m": 758.0, "venue_id": "osm:kitz"}]
EDITIONS = {700: {"tour_id": 700, "name": "Bogota Challenger", "country": "COL", "court_id": "2",
                  "valid_from": "2026-06-01", "valid_to": "2026-06-10", "altitude_m": 2561.0,
                  "confidence": "primary_venue_terrain", "venue": "Bogota club"}}
BOGOTA = {"id": 700, "name": "Bogota Challenger", "country": "COL", "court_id": "2", "rank": "1"}


class LiveAltitudeReviewedOnly(unittest.TestCase):
    def test_unreviewed_stored_altitude_is_unknown(self):
        alt, status, _ = ctx.venue(YOKOHAMA, "2026-06-03", EDITIONS, REVIEWED, STORED, geo)
        self.assertIsNone(alt)
        self.assertNotEqual(status, "legacy_unverified")

    def test_reviewed_venue_is_kept(self):
        alt, status, _ = ctx.venue(KITZ, "2026-07-20", EDITIONS, REVIEWED, STORED, geo)
        self.assertEqual((alt, status), (758.0, "reviewed_terrain"))

    def test_reviewed_edition_is_kept(self):
        alt, status, _ = ctx.venue(BOGOTA, "2026-06-03", EDITIONS, REVIEWED, STORED, geo)
        self.assertEqual((alt, status), (2561.0, "primary_venue_terrain"))


if __name__ == "__main__":
    unittest.main()
