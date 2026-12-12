import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import football_feed_fixtures as fixtures


class PrematchRefresh(unittest.TestCase):
    def test_reads_only_scoped_fixtures_in_the_window_and_preserves_the_rest(self):
        kickoff = datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc)
        now = kickoff - timedelta(minutes=75)
        rows = [
            dict(fixture_id="due", match_date="2026-12-12", kickoff_utc=kickoff.isoformat(),
                 home_team="Home", away_team="Away", lineup_type="standard", home_players=["captured"]),
            dict(fixture_id="other", match_date="2026-12-12", kickoff_utc=kickoff.isoformat(),
                 home_team="Other", away_team="Opponent", lineup_type="predicted"),
            dict(fixture_id="far", match_date="2026-12-12", kickoff_utc=(kickoff + timedelta(minutes=1)).isoformat(),
                 home_team="Far", away_team="Opponent", lineup_type="predicted"),
        ]
        calendar = [{"id": row["fixture_id"], "utc_date": row["kickoff_utc"]} for row in rows]
        feed = Mock()
        feed.clock.return_value = now
        feed.calendar.return_value = calendar, None
        legacy = Mock()
        legacy._fixture_key.side_effect = lambda row: (row["match_date"], row["home_team"], row["away_team"])
        legacy._read_existing_fixtures.return_value = rows
        args = SimpleNamespace(league_id=54, out="lineups.json", date="20261212", days_ahead=0)

        scope = json.dumps(["due", "far"])
        with patch.dict(os.environ, {"GOALSCORER_PREMATCH_FIXTURES": scope}), \
                patch.object(fixtures, "shared", return_value=feed), \
                patch.object(fixtures, "scheduled", return_value=list(rows)), \
                patch.object(fixtures, "game_id", side_effect=lambda _, item: item["id"]), \
                patch.object(fixtures, "fixture_lineup", return_value={"confirmed": False}) as get:
            fixtures.fixture_output(legacy, args, {}, str)

        get.assert_called_once_with(feed, "bundesliga", calendar[0], ttl=timedelta(minutes=9))
        written = legacy.write_output.call_args.args[1]
        self.assertCountEqual(written, rows)
        self.assertEqual(next(row for row in written if row["fixture_id"] == "due")["home_players"], ["captured"])


if __name__ == "__main__":
    unittest.main()
