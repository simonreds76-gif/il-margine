import gzip,json,tempfile,unittest
from pathlib import Path
from football_prop_inputs import paddy_rows
class BadRow(unittest.TestCase):
    def test_bad_fixture_or_label_does_not_abort_neighbors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"prices/odds-api-io/epl/2026-12.json.gz"
            path.parent.mkdir(parents=True)
            f={"id":2,"home":"Ab","away":"Cd","date":"2026-12-01T12:00:00Z",
               "books":{"Paddy Power":[{"name":"Player Shots","odds":[{"label":[]},{"label":"A B","over":"2","hdp":0.5}]}]}}
            path.write_bytes(gzip.compress(json.dumps({"events":{"1":None,"2":f}}).encode()))
            rows=list(paddy_rows(root,lambda scope,n:n))
            self.assertTrue(any(r.get("error")=="invalid-source-fixture" for r,q in rows))
            self.assertTrue(any(r.get("error")=="invalid-name" for r,q in rows))
            self.assertEqual([r["name"] for r,q in rows if q],["A B"])
