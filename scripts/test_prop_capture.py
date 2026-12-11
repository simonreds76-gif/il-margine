import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from football_prop_inputs import paddy_rows, remap
from football_prop_projection import current_names

class CaptureTest(unittest.TestCase):
    def test_nightly_reads_new_archive_names_and_keeps_older_snapshot_evidence(self):
        club=lambda scope,name: {"Home":"h","Away":"a"}.get(name)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"prices/odds-api-io/epl/2026-12.json.gz"
            path.parent.mkdir(parents=True)
            doc={"events":{"1":{"id":1,"home":"Home","away":"Away","date":"2026-12-01T19:00:00Z",
                "books":{"Paddy Power":[{"name":"Player Shots","odds":[{"label":"A B","hdp":1.5,"over":"2","under":"N/A"}]}]}}}}
            path.write_bytes(gzip.compress(json.dumps(doc).encode()))
            old=dict(source="statshub",name="C D",kickoff="2026-12-02T18:00:00Z",home="old",away="a",
                     home_text="Home",away_text="Away",club_text="Home",club="old",scope="epl",event="x",source_id="8")
            names=current_names(root,[old],club)
            self.assertEqual({n["name"] for n in names},{"C D","A B"})
            self.assertTrue(all(n["home"]=="h" for n in names))
            self.assertEqual([q["direction"] for _,q in paddy_rows(root,club) if q],["over"])
            self.assertTrue(all("price" not in n and "book" not in n for n in names))

    def test_current_bookmaker_rows_keep_independent_evidence_for_the_same_quote_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"prices/odds-api-io/epl/2026-12.json.gz"
            path.parent.mkdir(parents=True)
            kickoff = "2026-12-01T19:00:00Z"
            market = {"name": "Player Shots", "updatedAt": "2026-12-01T18:00:00Z",
                      "odds": [{"label": "A B", "hdp": 1.5, "over": "2"}]}
            doc = {"events": {"1": {"id": 1, "home": "Home", "away": "Away",
                                     "date": kickoff, "books": {"Paddy Power": [market]}}}}
            path.write_bytes(gzip.compress(json.dumps(doc).encode()))
            club = lambda scope, name: {"Home": "h", "Away": "a"}.get(name)
            saved = dict(source="paddy-power", name="A B", kickoff=kickoff, event="1", scope="epl",
                         home="h", away="a", home_text="Home", away_text="Away", club=None,
                         source_id=None, shirt=22, position="DF", priced_markets=["shots_on_target"])
            row, = current_names(root, [saved], club)
            self.assertEqual((row.get("shirt"), row.get("position"), row["priced_markets"]), (22, "DF", ["shots"]))
            doc["events"]["1"]["date"] = "2026-12-01T20:00:00Z"
            path.write_bytes(gzip.compress(json.dumps(doc).encode()))
            rows = current_names(root, [saved], club)
            fresh = next(r for r in rows if r["kickoff"] != kickoff)
            self.assertNotIn("shirt", fresh)
            self.assertNotIn("position", fresh)
