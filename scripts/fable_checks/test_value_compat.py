"""Both StatsHub Value Bets formats, independent of network and fixtures on disk."""
import unittest
from fable_forward_inputs import value_observations

class ValueCompatibility(unittest.TestCase):
    def setUp(self):
        self.fixture = dict(id="91", tournamentId=42, home="A", away="B", start=1797017400)
        self.model = dict(modelName="demo", lambdaNumber=.9, fairOverOdds=2.1, fairUnderOdds=1.8,
                          longExpected=.8, longFairOverOdds=2.4, longFairUnderOdds=1.65)
        self.row = dict(matchId=91, matchDate='1797017400', playerId=7, playerName="Example", teamName="A", marketType="shots",
                        line=1.5, models=[self.model], scannerHorizon="long", scannerFellBack=False,
                        scannerFairOdds=2.4, scannerModelName="demo",
                        bookmakers=[dict(source="Bet365", overOdds=2.5, underOdds=None)])

    def read(self, **fields):
        doc = dict(fixture=self.fixture, offsetMinutes=-50, at="2026-12-11T18:41:57.397Z",
                   rows=[dict(self.row, **fields)])
        return list(value_observations(doc, "value-fixture"))

    def test_old_fields_match_compact(self):
        rows = self.read()
        self.assertEqual([r["decimal_odds"] for r in rows if r["kind"]=="price"], [2.5])
        selected, = [r for r in rows if r.get("theo_selected")]
        self.assertEqual((selected["side"], selected["theo_horizon"], selected["theo_rate"]), ("over","long",.8))
        self.row = dict(mid=91, pid=7, player="Example", team="A", market="shots", line=1.5,
                        models=[dict(name="demo",fo=2.1,fu=1.8,lam=.9,w={"L":[.8,2.4]})],
                        books=[["Bet365",2.5,None]],scan=dict(model="demo",h="long",fair=2.4))
        other, = [r for r in self.read() if r.get("theo_selected")]
        self.assertEqual(other,selected)

    def test_fail_closed_and_base(self):
        with self.assertRaises(ValueError):
            self.read(matchId="99")
        self.assertFalse(any(r.get("theo_selected") for r in self.read(scannerFairOdds=2.8)))
        item, = [r for r in self.read(scannerFellBack=True,scannerFairOdds=2.1) if r.get("theo_selected")]
        self.assertEqual(item["theo_horizon"],"base")
        under, = [r for r in self.read(scannerFairOdds=1.65,isLay=True) if r.get("theo_selected")]
        self.assertEqual(under["side"],"under")
        self.model["longFairUnderOdds"]=2.4
        self.assertFalse(any(r.get("theo_selected") for r in self.read()))
