"""No network. Exercise discovery, isolation, timing and the shared ledger."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddsdirect_capture as c


DAY = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
START = DAY + timedelta(days=2)
ROW = dict(market_key="total_throw_ins", team="away", period="ft", name="Under", odds=1.75, line=18.5)


class RestartTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.asked = []
        self.refuse = False

    def feed(self, path, **p):
        self.asked.append((path, p))
        if path.endswith("/competitions"):
            rows = [{"id": i, "name": n, "fixtures": 1} for i,n in enumerate([
                "Test / League", "UEFA Champions League", "England Championship", "England Premier League"], 1)]
        elif path.endswith("/fixtures"):
            rows = [dict(fixture_id=500+p["competition_id"], name="Home v Away", kickoff=c.stamp(START))]
        else:
            if self.refuse and '501' in path:
                return 429, {}, {"retry_after": 90}
            rows = [ROW, dict(ROW, team=None, market_key="total_goal_kicks"),
                    dict(ROW, market_key="total_free_kicks", suspended=True),
                    dict(ROW, market_key="total_shots")]
        return 200, {"data":rows}, {}

    def collect(self, when=DAY, **limits):
        return c.run(self.feed, self.out, lambda: when, widen=True, **limits)

    def test_three_priority_leagues_first_then_discovery_and_follow_up(self):
        self.collect()
        calls = [p for p,k in self.asked if p.endswith("/odds")]
        self.assertEqual(calls, [f"/football/fixtures/{i}/odds" for i in (504,503,502,501)])
        self.assertEqual(len(list(self.out.glob("captures/*/*/*/*.json.gz"))),4)
        self.assertTrue(list(self.out.glob("captures/championship/*/*/*.json.gz")))
        public = json.loads((self.out/"state/counts.json").read_text())
        self.assertEqual({f["fixture_id"] for f in public["fixtures"]},{"504","502"})
        self.assertEqual(self.collect()["saved"],0)
        self.collect(START-timedelta(minutes=55))
        self.assertEqual(len(list(self.out.glob("captures/*/*/*/*.json.gz"))),8)
        self.assertEqual(self.collect(START-timedelta(minutes=20))["saved"],0)

    def test_caps_and_refusal_apply_to_extra_reads(self):
        self.collect(max_requests=3)
        self.assertEqual(len(self.asked),3)
        self.assertEqual(self.collect(daily_budget=3)["requests"],0)
        self.assertEqual(self.collect(monthly_budget=3)["requests"],0)
        self.refuse=True
        self.collect()
        self.assertEqual(self.collect(DAY+timedelta(seconds=60))["requests"],0)

    def test_report_first_real_price_and_preceding_absence(self):
        fx = dict(fixture_id="1", competition="England Championship", kickoff=c.stamp(START))
        data = {}
        for hours,rows in [(6,[ROW]),(26,[ROW]),(40,[dict(ROW,suspended=True)]),
                           (1,[dict(ROW,period="h1")]),(-1,[dict(ROW,market_key="total_free_kicks")])]:
            c.observe_restarts(data, fx, c.stamp(START-timedelta(hours=hours)), rows)
        entry = c.restart_report(data)["England Championship"]
        s = entry["throw_ins"]
        self.assertEqual((s["fixtures"],s["median_hours"],s["bounded"]), (1,26,1))
        self.assertEqual(entry["free_kicks"]["fixtures"],0)
        self.assertEqual(entry["goal_kicks"]["fixtures"],0)
        self.assertEqual(entry["fixtures_read"],1)

    def test_unseen_leagues_rotate_without_exceeding_discovery_limit(self):
        def many(path, **p):
            if path.endswith("/competitions"):
                return 200, {"data":[dict(id=i,name=f"Other {i}") for i in range(1,151)]}, {}
            return self.feed(path, **p)
        r = c.run(many,self.out,lambda:DAY,widen=True,max_requests=40)
        self.assertLessEqual(r["requests"], 1+c.DISCOVERY_PER_RUN)
        ids = {k["competition_id"] for p,k in self.asked if p.endswith("/fixtures")}
        self.asked.clear()
        c.run(many,self.out,lambda:DAY+timedelta(minutes=15),widen=True,max_requests=40)
        self.assertTrue({k["competition_id"] for p,k in self.asked if p.endswith("/fixtures")}-ids)

    def test_delayed_offer_is_promoted_and_saved_again(self):
        def late(path, **params):
            status, data, head = self.feed(path, **params)
            if "501" in path:
                data = {"data":[]}
            return status, data, head
        c.run(late,self.out,lambda:DAY,widen=True)
        self.collect(DAY+timedelta(days=1))
        self.collect(START-timedelta(minutes=55))
        live = json.loads((self.out/"state/restart-coverage.json").read_text())
        self.assertEqual(c.replay_restarts(self.out),live)
        x = live["Test / League"]["throw_ins"]
        self.assertEqual((x["bounded"],x["with_later"],x["median_hours"]),(1,1,24))

    def test_non_priority_discovery_cannot_drain_reserved_allowance(self):
        c.write_json(self.out/"state/usage.json", {"days":{}, "months":{},
                     "runs":[], "discovery":{"2026-12-10":c.DISCOVERY_PER_DAY}})
        self.collect()
        self.assertFalse(any("501" in p or k.get("competition_id")==1 for p,k in self.asked))
        self.assertTrue(any("503" in p for p,k in self.asked))

    def test_private_report_distinguishes_unread_fixtures_from_absent(self):
        self.collect(max_requests=5)
        status = json.loads((self.out/"state/restart-pending.json").read_text())
        self.assertEqual(status["England Championship"]["unread"], 1)
        self.collect()
        status = json.loads((self.out/"state/restart-pending.json").read_text())
        self.assertEqual(status["England Championship"]["unread"], 0)

    def test_priority_leagues_are_not_blocked_by_sparse_secondary_leagues(self):
        def many(path, **p):
            if path.endswith("/competitions"):
                return 200, {"data":[dict(id=3,name="England Championship"),dict(id=1,name="Unusual / Cup")]}, {}
            return self.feed(path, **p)
        run = c.run(many,self.out,lambda:DAY,widen=True,max_requests=3)
        self.assertEqual(self.asked[-1][0], "/football/fixtures/503/odds")
        self.assertEqual(run['requests'],3)
