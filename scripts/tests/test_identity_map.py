import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from identity_map import IdentityMap

class LookupTest(unittest.TestCase):
    def test_shared_cases(self):
        fixture=json.loads(Path(__file__).with_name("identity-map-cases.json").read_text(encoding="utf-8"))
        lookup=IdentityMap(fixture["pack"])
        self.assertIsNone(lookup.lookup_public(fixture["cases"][0][0]))
        for query,expected,*status in fixture["cases"]:
            with self.subTest(query=query):
                result=lookup.lookup(query)
                self.assertEqual(result,{"id":expected,"status":status[0],"mode":query.get("mode","confirmed-only")} if expected else None)
