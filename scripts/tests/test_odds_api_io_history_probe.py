import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import odds_api_io_history_probe as probe


class Summary(unittest.TestCase):
    def test_each_bookmakers_markets_are_counted_and_player_ones_picked_out(self):
        event = {"id": 1, "bookmakers": {
            "Bet365": [{"name": "ML", "odds": [{"home": "2.1"}]},
                       {"name": "Player Shots", "odds": [{"label": "A", "hdp": 1.5, "over": "1.9"}, {"label": "B", "hdp": 0.5, "over": "1.5"}]},
                       {"name": "Anytime Goalscorer", "odds": [{"label": "A", "odds": "2.5"}]}],
            "Paddy Power": [{"name": "ML", "odds": [{"home": "2.0"}]}]}}
        self.assertEqual(probe.summarise(event), {
            "Bet365": {"markets": 3, "player_markets": {"Player Shots": 2, "Anytime Goalscorer": 1}},
            "Paddy Power": {"markets": 1, "player_markets": {}}})

    def test_an_event_with_no_prices_reports_nothing_rather_than_failing(self):
        self.assertEqual(probe.summarise({"id": 1, "bookmakers": {}}), {})
        self.assertEqual(probe.summarise({"id": 1}), {})

    def test_uk_books_are_chosen_from_the_providers_own_list(self):
        names = ["Bet365", "Bet365 BR", "Paddy Power", "DraftKings", "William Hill", "Stake", "Sky Bet", "Kambi"]
        self.assertEqual(probe.uk_books(names), ["Bet365", "Paddy Power", "William Hill", "Sky Bet", "Kambi"])
        self.assertEqual(probe.uk_books(names, paid=False), ["Paddy Power", "William Hill", "Sky Bet", "Kambi"])


class Allowance(unittest.TestCase):
    def test_only_the_limit_headers_are_reported(self):
        headers = {"X-RateLimit-Limit": "100", "x-ratelimit-remaining": "86", "X-RateLimit-Reset": "2026-12-05T20:00:00Z",
                   "Content-Type": "application/json", "Set-Cookie": "secret"}
        self.assertEqual(probe.allowance(headers), {"x-ratelimit-limit": "100", "x-ratelimit-remaining": "86",
                                                    "x-ratelimit-reset": "2026-12-05T20:00:00Z"})


class Reselect(unittest.TestCase):
    def test_the_old_pair_is_cleared_before_the_new_pair_is_chosen(self):
        calls = []

        def put(path, **params):
            calls.append((path, params))
            return 200, {}

        chosen = probe.reselect(put, lambda: ["Paddy Power", "Ladbrokes"], "Paddy Power,Ladbrokes")
        self.assertEqual(calls, [("/bookmakers/selected/clear", {}),
                                 ("/bookmakers/selected/select", {"bookmakers": "Paddy Power,Ladbrokes"})])
        self.assertEqual(chosen, ["Paddy Power", "Ladbrokes"])

    def test_a_refused_clear_stops_before_anything_is_chosen(self):
        calls = []

        def put(path, **params):
            calls.append(path)
            return 429, {"timeRemaining": 3600}

        with self.assertRaisesRegex(ValueError, "3600"):
            probe.reselect(put, lambda: [], "Paddy Power,Ladbrokes")
        self.assertEqual(calls, ["/bookmakers/selected/clear"])

    def test_a_selection_that_did_not_take_is_reported_as_a_failure(self):
        with self.assertRaisesRegex(ValueError, "did not take"):
            probe.reselect(lambda path, **params: (200, {}), lambda: ["Paddy Power", "Sisal IT"], "Paddy Power,Ladbrokes")


class Windows(unittest.TestCase):
    def test_named_dates_become_nine_day_windows_and_replace_the_standard_ones(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        got = probe.windows_for("2025-12-20, 2026-04-10", now)
        self.assertEqual([(label, start.date().isoformat(), end.date().isoformat()) for label, start, end in got],
                         [("2025-12-20", "2025-12-20", "2025-12-29"), ("2026-04-10", "2026-04-10", "2026-04-19")])
        self.assertEqual([label for label, *_ in probe.windows_for("", now)],
                         ["last week", "spring 2026", "February 2026", "January 2026"])
        with self.assertRaises(ValueError):
            probe.windows_for("20 December", now)


if __name__ == "__main__":
    unittest.main()
