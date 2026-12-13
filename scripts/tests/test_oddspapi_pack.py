import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import oddspapi_pack as p
from oddspapi_depth import cutoff, save, Stop


class PackTest(unittest.TestCase):
    def setUp(self):
        self.f = dict(fixtureId="x", tournamentId=17, sportId=10, statusId=2,
                      startTime="2026-08-01T14:00:00Z",participant1Name="A",participant2Name="B")
        self.idx = {"3":("totals-shots", 15.5, {"4":"Over","5":"Under"})}
        self.items = [dict(active=a,price=b,createdAt=f"2026-08-01T{t}:00Z") for t,a,b in
                      [("14:00",True,5),("13:58",False,2),("13:57",True,2),
                       ("13:55",True,2),("13:50",False,1.9),("13:10",True,1.9)]]
        market={"outcomes":{"4":{"players":{"0":self.items}}}}
        self.body={"fixtureId":"x","bookmakers":{"bet365":{"markets":{"3":market,"9":market}}}}

    def test_all_changes_and_last_active(self):
        rows=list(p.contracts(self.f,self.body,self.idx))
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual((row["side"],row["line"]),("Over",15.5))
        self.assertAlmostEqual(row["hours_before"],50/60,places=4)
        self.assertEqual([pt[1] for pt in row["moves"]],[2])
        self.assertEqual(row["close"],["2026-08-01T13:57:00Z",2])
        self.assertTrue(row["withdrawn"])
        self.assertEqual(row["active_quotes"],3)
        self.assertEqual(len(row["off"]),2)

    def test_collision_fails(self):
        self.items.append(dict(self.items[-1], price=2.1))
        with self.assertRaises(Stop):
            list(p.contracts(self.f,self.body,self.idx))

    def test_audit_agrees_per_market(self):
        with tempfile.TemporaryDirectory() as td:
            import oddspapi_depth as d
            root=Path(td)
            save(root/"history/x.json.gz",self.body)
            other=dict(self.f,fixtureId="y")
            other_body=dict(self.body,fixtureId="y")
            save(root/"history/y.json.gz",other_body)
            rows=d.inspect(self.f,self.body,self.idx)+d.inspect(other,other_body,self.idx)
            rows[0]["changes"]+=1
            rows[24]["changes"]-=1
            d.dump_csv(root/"bulk.csv",rows)
            with self.assertRaises(Stop):
                p.pack(root,root/"review",[self.f,other],self.idx)

    def test_raw_preserved_private_and_verified(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            file=root/"history/x.json.gz"
            save(file,self.body)
            out=root/"review"
            p.pack(root,out,[self.f],self.idx)
            saved=next((out/"raw").rglob("*.gz"))
            self.assertEqual(file.read_bytes(),saved.read_bytes())
            self.assertTrue((out/"SHA256SUMS").exists())
            with gzip.open(next((out/"prematch").rglob("*.gz"))) as stream:
                self.assertEqual(json.loads(next(stream))["fixture"],"x")
            saved.write_bytes(b"bad")
            with self.assertRaises(Stop):
                p.verify(out)

    def test_other_leagues_and_extra_books_blocked(self):
        with self.assertRaises(Stop):
            list(p.contracts(dict(self.f,tournamentId=44),self.body,self.idx))
        self.body["bookmakers"]["other"]={}
        with self.assertRaises(Stop):
            list(p.contracts(self.f,self.body,self.idx))
