import unittest

from oddspapi_coverage_probe import as_rows, pick, lines_report

CATALOGUE = [
    {"marketId": 1, "marketType": "playertotals-shots", "playerProp": True},
    {"marketId": 2, "marketType": "totals-corners", "playerProp": False},
]


class ProbeHelpers(unittest.TestCase):
    def test_rows_come_from_any_wrapper(self):
        self.assertEqual(as_rows([{"a": 1}]), [{"a": 1}])
        self.assertEqual(as_rows({"data": [{"a": 1}]}), [{"a": 1}])
        self.assertEqual(as_rows({"fixtures": [{"a": 2}]}), [{"a": 2}])
        self.assertEqual(as_rows(None), [])

    def test_pick_matches_names_once_each_in_order(self):
        rows = [{"tournamentId": 1, "tournamentName": "ATP Paris"}, {"tournamentId": 2, "tournamentName": "Challenger Lyon"},
                {"tournamentId": 3, "tournamentName": "Australian Open Men"}]
        self.assertEqual(pick(rows, ("australian open", "paris"), "tournamentId", "tournamentName"), [3, 1])

    def test_lines_report_counts_player_lines_and_price_history_before_kickoff(self):
        raw = {"bookmakers": {"bet365": {"markets": {
            "1": {"outcomes": {"11": {"players": {"77": [
                {"createdAt": "2026-12-13T10:00:00Z", "price": 2.0, "limit": 50},
                {"createdAt": "2026-12-13T14:30:00Z", "price": 1.9, "limit": 50}]}}}},
            "2": {"outcomes": {"21": {"players": {"0": [{"createdAt": "2026-12-12T15:00:00Z", "price": 1.8}]}}}}}}}}
        out = lines_report(raw, CATALOGUE, "2026-12-13T15:00:00Z")["bet365"]
        self.assertEqual(out["player_types"], {"playertotals-shots": 1})
        self.assertEqual(out["players"], 1)
        self.assertEqual(out["types"], {"playertotals-shots": 1, "totals-corners": 1})
        self.assertEqual(out["max_prices_per_line"], 2)
        self.assertEqual(out["earliest_hours_before"], 24.0)
        self.assertEqual(out["latest_minutes_before"], 30.0)
        self.assertTrue(out["has_limits"])


if __name__ == "__main__":
    unittest.main()
