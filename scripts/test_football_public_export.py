import gzip,json,tempfile,unittest
from pathlib import Path
from football_public_export import export_map

class PublicExportTest(unittest.TestCase):
    def test_private_club_snapshot_uses_writer_date_and_requires_spelling_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"identity").mkdir()
            (root/"registry").mkdir()
            (root/"registry/state.json").write_text('{"teams":{}}')
            (root/"identity/leagues.json").write_text('{}')
            (root/"identity/review-report.json").write_text('{"as_of":"2026-12-10"}')
            club = {"id":"IMC-00001", "name":"North", "status":"confirmed", "ids":{"pitchapi":"t_n"},
                    "links":{"pitchapi":{"status":"confirmed"}}, "spellings":[]}
            path = root/"identity/clubs.json"
            out = root/"clubs.json.gz"
            path.write_text(json.dumps({club["id"]:club}))
            with self.assertRaises(ValueError):
                export_map(root, out, clubs_only=True)
            self.assertFalse(out.exists())
            club["spellings"].append({"text":"North Town","source":"fixture-club-name",
                                      "status":"confirmed","rule":"verified-club-spelling"})
            (root/"identity/leagues.json").write_text(json.dumps({"IML-0001":{
                "id":"IML-0001","name":"Premier League","country":"England","status":"confirmed"}}))
            path.write_text(json.dumps({club["id"]:club}))
            export_map(root, out, clubs_only=True)
            snap = json.loads(gzip.decompress(out.read_bytes()))
            self.assertEqual(snap["as_of"], "2026-12-10")
            self.assertEqual(snap["players"], {})
            self.assertEqual(snap["clubs"][club["id"]]["spellings"][0]["status"], "confirmed")

    def test_allowlist_weakest_evidence_and_determinism(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/"identity"; src.mkdir()
            club="IMC-00001"; pid="IMP-000001"
            player=dict(id=pid,status="confirmed",name="Fábio Vieira",date_of_birth="2001-05-30",price=9.91,
                ids={"feed":8746210,"pitchapi":"p_abc","logs":"777","statshub":123},
                links={"pitchapi":{"status":"probable","rule":"name-club-date"}},
                clubs=[{"club":club,"from":"2026-01-01","to":None,"status":"confirmed","private":8746210}],
                spellings=[{"text":"Fabio","source":"paddy-power","status":"probable","club":club,"support_fixtures":["PRIVATE"]},
                           {"text":"Private spelling","source":"feed","status":"confirmed"}],
                image={"blocked":True,"saved":True,"version":"abcdef123456","url":"https://private.invalid/87"})
            for source in ("bet365", "statshub", "sisal"):
                player["spellings"].append(dict(player["spellings"][0],source=source))
            for k,doc in [("players",{pid:player}),("clubs",{club:dict(id=club,ids={"feed":77},name="Bodø/Glimt",short_name="Bodø\tGlimt",status="confirmed")}),("leagues",{"IML-0001":dict(id="IML-0001",ids={"feed":51},name="League",status="confirmed")})]:
                (src/(k+".json")).write_text(json.dumps(doc),encoding="utf-8")
            (root/"registry").mkdir()
            (root/"registry/state.json").write_text(json.dumps({"teams":{"51":{"clubs":[{"id":77}]}}}))
            out=root/"public/map.json.gz"; export_map(root,out); first=out.read_bytes(); export_map(root,out)
            self.assertEqual(first,out.read_bytes())
            raw=gzip.decompress(first).decode()
            for bad in ("8746210","price","date_of_birth","2001-05-30","private.invalid","Private spelling","PRIVATE","statshub","paddy-power","bet365","sisal","9.91"):
                self.assertNotIn(bad,raw)
            row=json.loads(raw)["players"][pid]
            self.assertEqual(json.loads(raw)["clubs"][club]["short_name"],"Bodø Glimt")
            self.assertEqual(json.loads(raw)["clubs"][club]["leagues_seen"],["IML-0001"])
            self.assertEqual(row["ids"]["pitchapi"],{"value":"p_abc","status":"probable"})
            self.assertEqual(row["ids"]["logs"]["status"],"review")
            self.assertEqual(row["spellings"],[{"club":club,"text":"Fabio","status":"probable"}])
            self.assertEqual(row["image"],{"saved":False,"version":None,"blocked":True})
            with self.assertRaises(ValueError):
                export_map(root,out,private_origin="https://api.vieira.example")
            self.assertEqual(first,out.read_bytes())
            player["links"]["pitchapi"]["status"]="review"
            player["spellings"].append({"source":"pitchapi","status":"confirmed","text":"F. Vieira"})
            (src/"players.json").write_text(json.dumps({pid:player}),encoding="utf-8")
            export_map(root,out)
            first=out.read_bytes()
            public=json.loads(gzip.decompress(first))["players"][pid]["spellings"]
            self.assertEqual(next(s for s in public if s["text"]=="F. Vieira"),{"text":"F. Vieira","status":"review"})
            player["spellings"].reverse()
            (src/"players.json").write_text(json.dumps({pid:player}),encoding="utf-8")
            export_map(root,out)
            self.assertEqual(out.read_bytes(),first)
            player["name"]="https://private.invalid/87"
            (src/"players.json").write_text(json.dumps({pid:player}),encoding="utf-8")
            with self.assertRaises(ValueError):export_map(root,out)
            self.assertEqual(first,out.read_bytes())
