"""Offline tests only. Never contact OddsPapi during discovery."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddspapi_restart_audit as audit

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


class TestAudit(unittest.TestCase):
    def test_only_finished_correct_league_recent_unique(self):
        rows = [dict(fixtureId=str(i), tournamentId=17, sportId=10, statusId=2,
                     startTime="2026-12-05T15:00:00Z") for i in range(6)]
        extra = [dict(rows[0], fixtureId="fake", **d) for d in [
            dict(statusId=1), dict(tournamentId=18), dict(sportId=11),
            dict(startTime="2026-11-01T15:00:00Z")]]
        picked = audit.choose(rows + rows + extra, 17, NOW)
        self.assertEqual(len(set(r["fixtureId"] for r in picked)), 5)
        self.assertNotIn("fake", [r["fixtureId"] for r in picked])

    def test_quota_attempts_no_redirect_or_retry(self):
        client = audit.Client("dummy")
        with patch.object(audit.time, "sleep"), patch.object(audit.requests, "get") as req:
            req.return_value.status_code = 500
            for route in ["fixtures", "fixtures", "fixtures", "odds", "markets"]:
                with self.assertRaises(audit.Stop):
                    client.read(route)
            self.assertEqual(req.call_count, 2)
            self.assertFalse(req.call_args.kwargs["allow_redirects"])

    def test_change_count_duplicates_and_pre_kickoff_only(self):
        def pt(t, p, active=True):
            return dict(createdAt=t, price=p, active=active)
        q = [pt("2026-12-12T00:00:00Z", 1.4), pt("2026-12-11T23:00:00Z", 1.8),
             pt("2026-12-11T23:30:00Z", 1.8, False), pt("2026-12-11T21:00:00Z", 2),
             pt("2026-12-11T22:00:00Z", 2), pt("2026-12-11T20:00:00Z", 1.6, False)]
        a = audit.series(q + q, audit.instant("2026-12-12T00:00:00Z"))
        self.assertEqual((a["hours_before"], a["open_price"], a["last_price"], a["changes"]), (3, 2, 1.8, 1))
        self.assertTrue(a["withdrawn"])
        self.assertFalse(audit.series(q[:1], audit.instant("2026-12-12T00:00:00Z")))

    def test_lines_and_three_way_are_distinct(self):
        rows = [dict(marketId=i, marketType=t, period="fulltime", handicap=i+0.5, sportId=10,
                     outcomes=[dict(outcomeId=j, outcomeName=s) for j,s in enumerate(names)])
                for i,(t,names) in enumerate([("totals-shots", ["Over","Under"]),
                    ("1x2-shotsongoal", ["1","X","2"]), ("teamtotals-corners-team2", ["Over","Under"])])]
        rows += [dict(rows[0], period="1sthalf", marketId=4),dict(rows[0], playerProp=True, marketId=5)]
        idx = audit.catalogue(rows)
        self.assertEqual(set(idx), {"0","1","2"})
        self.assertEqual(idx["2"][1], 2.5)
        self.assertEqual(len(idx["1"][2]), 3)
        self.assertEqual(len(audit.MARKETS), 8)

    def test_failed_requests_do_not_leak_or_retry(self):
        with patch.object(audit.requests, "get", side_effect=audit.requests.Timeout("private")) as mock:
            with self.assertRaises(audit.Stop) as err:
                audit.Client("dummy").read("fixtures")
            self.assertNotIn("private", str(err.exception))
            mock.assert_called_once()

    def test_two_attempts_plenty_of_free_history(self):
        client = audit.Client("dummy")
        with patch.object(audit.time, "sleep"), patch.object(audit.requests, "get") as req:
            req.return_value.status_code = 200
            req.return_value.json.return_value = {}
            client.read("account")
            client.read("fixtures")
            client.read("markets")
            for i in range(11):
                client.read("historical-odds", fixtureId=str(i))
            self.assertEqual(client.billed, 2)
            self.assertEqual(req.call_count, 14)
            with self.assertRaises(audit.Stop):
                client.read("fixtures")
