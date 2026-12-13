import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddspapi_depth as d


def fixture(n, month, league=17):
    return dict(fixtureId="id"+str(n), startTime=f"2026-{month:02d}-10T15:00:00Z",
                statusId=2, sportId=10, tournamentId=league, participant1Name="Home", participant2Name="Away")


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_missing_month_and_saved_preference(self):
        data = [fixture(1,5), fixture(2,8), fixture(3,8), fixture(4,9,18), dict(fixture(5,7),statusId=3)]
        rows = d.pick(data, 17, {"id3"})
        self.assertEqual([f and f["fixtureId"] for f in rows],["id1",None,None,"id3",None,None])

    @patch("oddspapi_depth.time.sleep")
    @patch("oddspapi_depth.requests.get")
    def test_limits_survive_errors_and_restart(self, get, sleep):
        get.return_value.status_code = 500
        for stage, count in [("depth",4), ("bulk",20)]:
            for _ in range(count):
                with self.assertRaises(d.Stop):
                    d.Feed(self.root,stage,"dummy").get("fixtures")
            self.assertEqual(get.call_count, 3 if stage=="depth" else 20)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_early_start_wins(self):
        self.assertEqual(d.cutoff(dict(fixture(1,5),trueStartTime="2026-05-10T14:59:50Z")).second,50)

    def test_stale_wrong_response(self):
        with self.assertRaises(d.Stop):
            d.inspect(fixture(1,5), {"fixtureId":"id2"}, {})

    def test_exclude_post_kickoff_and_missing_books(self):
        idx = {"a":("totals-shots",1.5,{"1":"Over","2":"Under"})}
        q = dict(active=True,price=1.9,createdAt="2026-05-10T14:59:00Z")
        book = {"markets":{"a":{"outcomes":{"1":{"players":{"0":[q]}},
                                          "2":{"players":{"0":[dict(q,createdAt="2026-05-10T15:00:00Z")]}}}}}}
        rows = d.inspect(fixture(1,5), {"fixtureId":"id1","bookmakers":{"bet365":book}},idx)
        self.assertEqual(rows[0]["lines"],1)
        self.assertEqual(rows[0]["complete"],0)
        self.assertEqual(len(rows),24)

    def test_bulk_requires_positive_depth(self):
        with self.assertRaises(d.Stop):
            d.start_month([])
        self.assertEqual(d.start_month([dict(book="bet365",lines=1,month="2026-08"),
                                        dict(book="ladbrokes",lines=2,month="2026-05")]), "2026-08")

    def test_only_verified_depth_allows_bulk(self):
        with self.assertRaises(d.Stop):
            d.bulk_set(self.root, "2026-12-13T00:00:00Z")
        d.dump_csv(self.root/"depth.csv",[dict(month="2026-08",book="bet365",lines=1,league=n) for n in d.LEAGUES.values()])
        for league in (17,18):
            d.save(self.root/f"fixtures-{league}-2026-05.gz",[fixture(1,5,league),
                   fixture(league,8,league),fixture(league,8,league),dict(fixture(55,9,league),statusId=3)])
        picked=d.bulk_set(self.root,"2026-12-13T00:00:00Z")
        self.assertEqual({f["fixtureId"] for f in picked},{"id17","id18"})

    def test_saved_history_avoids_second_call(self):
        f=fixture(4,8)
        with patch.object(d.Feed,"get",return_value={"fixtureId":"id4","bookmakers":{}}) as get:
            for _ in range(2):
                d.get_history(self.root,d.Feed(self.root,"bulk","dummy"),f,{})
            get.assert_called_once()

    @patch("oddspapi_depth.time.sleep")
    @patch("oddspapi_depth.requests.get")
    def test_rate_limit_charged_conservatively(self, get, sleep):
        from unittest.mock import Mock
        fail = Mock(status_code=429)
        fail.json.return_value = {"code":"RATE_LIMITED","retryMs":9000}
        ok = Mock(status_code=200)
        ok.json.return_value = {"fixtureId":"ok"}
        get.side_effect = [fail, ok]
        feed = d.Feed(self.root,"bulk","dummy")
        self.assertEqual(feed.get("historical-odds")["fixtureId"],"ok")
        self.assertGreater(max(call.args[0] for call in sleep.call_args_list),8)
        self.assertEqual(d.Feed(self.root,"bulk","dummy").charged,1)

    def test_foreign_leagues_require_country_match(self):
        rows = [dict(categorySlug="germany", tournamentName="2. Bundesliga", tournamentId=44),
                dict(categorySlug="italy", tournamentName="Serie B", tournamentId=53),
                dict(categorySlug="spain", tournamentName="LaLiga 2", tournamentId=54),
                dict(categorySlug="netherlands", tournamentName="Eredivisie", tournamentId=37),
                dict(categorySlug="brazil", tournamentName="Serie B", tournamentId=999)]
        self.assertEqual(set(d.extra_ids(rows)), {44,53,54,37})
        with self.assertRaises(d.Stop):
            d.extra_ids(rows[1:])

    def test_extra_leagues_store_counts_only_and_resume(self):
        f=dict(fixture(4,8,44),categorySlug="germany",tournamentName="2. Bundesliga")
        with patch.object(d.Feed,"get",return_value={"fixtureId":"id4","bookmakers":{}}) as get:
            for _ in range(2):
                d.screen(self.root,d.Feed(self.root,"coverage","dummy"),f,{})
            get.assert_called_once()
        self.assertFalse((self.root/"history").exists())
        self.assertEqual(len(list((self.root/"counts").glob("*.csv"))),1)

    def test_prior_429_counts_against_depth(self):
        feed = d.Feed(self.root,"depth","dummy")
        for _ in range(3):
            feed.note(dict(stage="depth",time=0,route="rejected-free"))
        self.assertEqual(feed.depth,3)
