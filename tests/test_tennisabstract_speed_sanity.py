"""A court speed outside 0.2 to 3.0 is a parsing fault, never a real reading.

The 13 Dec 2026 scrape stored Tour Finals 2026 as 15.0; the page shows 1.75.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ta_speed", ROOT / "scripts/scrape-tennisabstract-surface-speed.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

HTML = """<table>
<tr><td>2026-11-09</td><td>Tour Finals</td><td>Hard</td><td>15.2%</td><td>15.0</td></tr>
<tr><td>2026-10-27</td><td>Paris</td><td>Hard</td><td>11.0%</td><td>1.12</td></tr>
</table>"""


class SpeedSanity(unittest.TestCase):
    def test_implausible_speed_is_dropped(self):
        rows = mod._parse_year_rows_from_html(HTML, 2026, "https://example.test", "2026-12-15T00:00:00Z")
        self.assertEqual([(r["tournament_name"], r["cpi"]) for r in rows], [("Paris", 1.12)])

    def test_bounds(self):
        self.assertTrue(mod._plausible_speed(0.43))
        self.assertTrue(mod._plausible_speed(2.0))
        self.assertFalse(mod._plausible_speed(15.0))
        self.assertFalse(mod._plausible_speed(0.0))


if __name__ == "__main__":
    unittest.main()
