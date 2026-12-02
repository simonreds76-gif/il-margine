import unittest


class CachedPublicationTests(unittest.TestCase):
    def test_cache_only_calendar_miss_cannot_reserve_or_contact_supplier(self):
        from unittest.mock import Mock
        from soccer_data_feed import Feed, Pending
        store=Mock()
        store.get.return_value=None
        http=Mock()
        with self.assertRaises(Pending):
            Feed(store=store,http=http,cache_only=True).calendar("epl")
        store.put.assert_not_called()
        http.get.assert_not_called()

    def test_archive_join_keeps_verified_id_and_uses_oldest_source_time(self):
        from datetime import datetime, timezone
        from unittest.mock import Mock
        from export_aerial_calendar import calendar
        feed=Mock()
        feed.clock.return_value=datetime(2026,12,2,tzinfo=timezone.utc)
        fixture={"id":"match_1","status":"scheduled","utc_date":"2026-12-03T17:00:00Z",
                 "home_team":{"id":"team_1","name":"Arsenal"},"away_team":{"id":"team_2","name":"Chelsea"}}
        feed.calendar.side_effect=lambda league: ([fixture],"2026-12-01T20:00:00Z") if league=="epl" else ([],"2026-12-01T19:00:00Z")
        archived={"id":"42","season":"2026/2027","league_id":"47","home":"Arsenal","away":"Chelsea","home_id":"1","away_id":"2"}
        result=calendar({"fixtures":[archived]},feed)
        self.assertEqual(result["fixtures"][0]["id"],"42")
        self.assertEqual(result["observed_at"],"2026-12-01T19:00:00+00:00")
        ambiguous=calendar({"fixtures":[archived,archived]},feed)
        self.assertTrue(ambiguous["fixtures"][0]["id"].startswith("m-"))
        self.assertEqual(ambiguous["fixtures"][0]["match_url"],"")
