import gzip,json,tempfile,unittest
from pathlib import Path
from football_public_export import export_map

class PublicExportTest(unittest.TestCase):
    def test_verified_fixture_spelling_is_independent_of_a_probable_source_id(self):
        from football_public_export import exported

        pid, cid = "IMP-000001", "IMC-00001"
        maps = {"players": {pid: {}}, "clubs": {cid: {}}, "leagues": {}}
        proof = {"text": "Oli McBurnie", "club": cid, "source": "pitchapi", "status": "confirmed",
                 "rule": "verified-fixture-decision", "managed_by": "identity-decisions", "automatic": False}
        player = {"id": pid, "name": "Oliver McBurnie", "status": "confirmed", "ids": {"pitchapi": "p_test"},
                  "links": {"pitchapi": {"status": "probable"}}, "spellings": [proof]}
        public = exported(maps, "players", pid, player)
        self.assertEqual(public["ids"]["pitchapi"]["status"], "probable")
        self.assertEqual(public["spellings"], [{"text": "Oli McBurnie", "club": cid, "status": "confirmed",
                                               "rule": "verified-fixture-decision"}])

        player["links"]["pitchapi"]["status"] = "review"
        self.assertEqual(exported(maps, "players", pid, player)["spellings"][0]["status"], "review")
        player["links"]["pitchapi"]["status"] = "probable"
        player["spellings"] = [{**proof, "automatic": True}]
        self.assertEqual(exported(maps, "players", pid, player)["spellings"][0]["status"], "probable")

    def test_verified_club_fixture_decision_survives_public_export(self):
        from football_public_export import exported

        cid = "IMC-00001"
        club = {"id": cid, "name": "Hamburger SV", "status": "confirmed", "spellings": [
            {"text": "Hamburg SV", "source": "form", "status": "probable"},
            {"text": "Hamburg SV", "source": "fixture-club-name", "status": "confirmed",
             "rule": "verified-fixture-decision", "managed_by": "identity-decisions", "automatic": False},
        ]}
        public = exported({"players": {}, "clubs": {cid: {}}, "leagues": {}}, "clubs", cid, club)
        self.assertEqual(public["spellings"], [{"text": "Hamburg SV", "status": "confirmed",
                                               "rule": "verified-fixture-decision"}])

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

    def test_priced_export_filters_entities_and_references_without_changing_private_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            identity = root / "identity"
            identity.mkdir()
            (root / "registry").mkdir()
            leagues = {
                f"IML-{i:04d}": dict(id=f"IML-{i:04d}", ids={"feed": i}, country=country, name=name, status="confirmed")
                for i, (country, name) in enumerate([
                    ("England", "Premier League"), ("Italy", "Serie A"), ("Spain", "LaLiga"),
                    ("Germany", "Bundesliga"), ("France", "Ligue 1"), ("England", "FA Cup"),
                ], 1)
            }
            home, cup, national = ("IMC-00001", "IMC-00002", "IMC-00003")
            clubs = {
                home: dict(id=home, name="North", ids={"feed": 9}, current_league="IML-0006", status="confirmed",
                           spellings=[dict(text="North Town", source="fixture-club-name", status="confirmed",
                                           rule="verified-club-spelling")]),
                cup: dict(id=cup, name="South", ids={"feed": 10}, current_league="IML-0006", status="confirmed"),
                national: dict(id=national, name="England", ids={"feed": 11}, national=True, status="confirmed"),
            }
            def spell(club, start, end=None):
                return {"club": club, "from": start, "to": end, "status": "confirmed"}
            selected, outside = "IMP-000001", "IMP-000002"
            players = {
                selected: dict(id=selected, name="A Player", status="confirmed",
                               clubs=[spell(cup, "2026-01-01", "2026-06-30"), spell(home, "2026-07-01")],
                               spellings=[dict(club=cup, source="paddy-power", text="Private alias", status="probable")]),
                outside: dict(id=outside, name="Other Player", status="confirmed", clubs=[spell(cup, "2026-01-01")]),
            }
            for name, rows in (("leagues", leagues), ("clubs", clubs), ("players", players)):
                (identity / (name + ".json")).write_text(json.dumps(rows))
            (root / "registry/state.json").write_text(json.dumps({"teams": {
                "1": {"clubs": [{"id": 9}]}, "6": {"clubs": [{"id": 9}, {"id": 10}]},
            }}))
            (identity / "review-report.json").write_text('{"as_of":"2026-12-11"}')
            (identity / "takedowns.json").write_text(json.dumps({selected: "abcdef123456", outside: "fedcba654321"}))
            out = root / "map.json.gz"
            export_map(root, out, priced_leagues_only=True)
            doc = json.loads(gzip.decompress(out.read_bytes()))
            self.assertEqual(set(doc["leagues"]), set(leagues) - {"IML-0006"})
            self.assertEqual(set(doc["clubs"]), {home})
            self.assertEqual(doc["clubs"][home]["leagues_seen"], ["IML-0001"])
            self.assertIsNone(doc["clubs"][home]["current_league"])
            self.assertEqual(set(doc["players"]), {selected})
            self.assertEqual(doc["players"][selected]["clubs"], [spell(home, "2026-07-01")])
            self.assertEqual(doc["players"][selected]["spellings"], [])
            self.assertEqual(doc["players"][selected]["image"], {"blocked": True, "saved": False, "version": "abcdef123456"})
            export_map(root, out, clubs_only=True)
            private = json.loads(gzip.decompress(out.read_bytes()))
            self.assertEqual(set(private["clubs"]), set(clubs))
            self.assertEqual(set(private["leagues"]), set(leagues))

    def test_live_publication_explicitly_requires_priced_leagues(self):
        workflow = Path(__file__).resolve().parent.parent / ".github/workflows/football-identity-map.yml"
        line, = [line for line in workflow.read_text().splitlines()
                 if "football_public_export.py --archive snapshot --output" in line]
        self.assertIn("--priced-leagues-only", line)

    def test_verified_club_proof_survives_older_spellings_and_apostrophe_variants(self):
        from football_public_export import exported

        club = "IMC-00001"
        base = dict(id=club, name="Example FC", ids={"pitchapi": "t_example"}, status="confirmed")
        rows = [
            dict(text="Example City", source="pitchapi", status="confirmed", rule="verified-club-fixtures"),
            dict(text="Example City", source="bet365", status="probable"),
            dict(text="Nott’m Forest", source="fixture-club-name", status="confirmed", rule="verified-club-spelling"),
            dict(text="Nottm Forest", source="bet365", status="probable"),
            dict(text="Nottm Forest", source="form", status="probable"),
            dict(text="Example", source="bet365", status="probable"),
        ]
        base.update(spellings=rows, links={"pitchapi": {"status": "confirmed"}})
        maps = {"clubs": {club: base}, "leagues": {}}
        result = exported(maps, "clubs", club, base)["spellings"]
        self.assertEqual({(s["text"], s["status"]) for s in result}, {
            ("Example City", "confirmed"), ("Nott’m Forest", "confirmed"),
            ("Nottm Forest", "confirmed"), ("Example", "probable"),
        })
        self.assertEqual(sum(s["text"] == "Nottm Forest" and s["status"] == "confirmed" for s in result), 1)
        base["links"]["pitchapi"]["status"] = "review"
        result = exported(maps, "clubs", club, base)["spellings"]
        self.assertEqual({s["status"] for s in result if s["text"] == "Example City"}, {"review", "probable"})

    def test_reviewed_fixture_spellings_and_non_fixture_proof_do_not_upgrade_aliases(self):
        from football_public_export import exported

        club = "IMC-00001"
        rows = [
            dict(text="Ex’ample", source="fixture-club-name", status="confirmed", rule="verified-club-spelling"),
            dict(text="Example", source="settlement", status="review"),
            dict(text="Example", source="bet365", status="probable"),
            dict(text="Ano’ther", source="admin", status="confirmed", rule="manual"),
            dict(text="Another", source="bet365", status="probable"),
        ]
        base = dict(id=club, name="Example FC", status="confirmed", spellings=rows)
        result = exported({"clubs": {club: base}, "leagues": {}}, "clubs", club, base)["spellings"]
        self.assertEqual({s["text"] for s in result if s["status"] == "probable"}, {"Another", "Example"})
