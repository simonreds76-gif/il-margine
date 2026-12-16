import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tennis_sharp_feed as pilot


def event(money_line, meta=None):
    period = {"number": 0, "status": "open", "money_line": money_line}
    if meta is not None:
        period["meta"] = meta
    return {"id": 1, "periods": {"num_0": period}}


class LimitFieldSummary(unittest.TestCase):
    def test_names_only_never_values(self):
        board = {"events": [
            event({"home": 1.8, "away": 2.1, "max": 750}, {"max_money_line": 500, "max_total": 250}),
            event({"home": 1.5, "away": 2.6}, {"max_total": 300}),
        ]}
        line = pilot.limit_field_summary(board)
        self.assertEqual(line, "Tennis sharp feed limit fields: money_line max 1/2; meta max_money_line 1, max_total 2.")
        self.assertNotIn("750", line)
        self.assertNotIn("500", line)

    def test_missing_or_odd_shapes(self):
        board = {"events": [{"id": 2}, {"id": 3, "periods": {"num_0": {"money_line": None, "meta": "x"}}}]}
        self.assertEqual(pilot.limit_field_summary(board), "Tennis sharp feed limit fields: money_line max 0/2; meta none.")
        self.assertEqual(pilot.limit_field_summary({}), "Tennis sharp feed limit fields: money_line max 0/0; meta none.")



class UsableLimitCountTest(unittest.TestCase):
    def test_counts_usable_limits_without_printing_values(self):
        board = {"events": [
            {"periods": {"num_0": {"meta": {"max_money_line": 750, "max_spread": None},
                                   "spreads": {"-1.5": {"hdp": -1.5, "home": 1.9, "away": 1.9, "max": 500},
                                               "2.5": {"hdp": 2.5, "home": 1.9, "away": 1.9}},
                                   "totals": {"21.5": {"points": 21.5, "over": 1.9, "under": 1.9, "max": "x"}}}}},
            {"periods": {"num_0": {"meta": {"max_money_line": 0}}}},
        ]}
        line = pilot.limit_value_summary(board)
        self.assertEqual(line, "Tennis sharp feed usable limits: meta max_money_line 1/2, max_spread 0/1; "
                               "spreads lines with max 1/2; totals lines with max 0/1.")
        for value in ("750", "500"):
            self.assertNotIn(value, line)

    def test_odd_shapes(self):
        self.assertEqual(pilot.limit_value_summary({}),
                         "Tennis sharp feed usable limits: meta none; spreads lines with max 0/0; totals lines with max 0/0.")

if __name__ == "__main__":
    unittest.main()


class FeedAddressTest(unittest.TestCase):
    def test_board_is_read_from_the_configured_feed_address_and_key(self):
        from unittest.mock import MagicMock, patch
        reply = MagicMock(status_code=200)
        reply.json.return_value = {"events": []}
        env = {"TENNIS_SHARP_FEED_URL": "https://feed.example/", "TENNIS_SHARP_FEED_KEY": "k"}
        with patch.dict("os.environ", env), patch("tennis_sharp_feed.requests.get", return_value=reply) as get:
            self.assertEqual(pilot.fetch_board(), {"events": []})
        get.assert_called_once_with("https://feed.example/kit/v1/prematch/fixtures", params={"sport_id": 2},
                                    headers={"x-portal-apikey": "k"}, timeout=25, allow_redirects=False)

    def test_the_scanner_source_does_not_name_the_provider(self):
        from pathlib import Path
        text = Path(pilot.__file__).read_text(encoding="utf-8").lower()
        self.assertNotIn("pinn" + "radar", text)
