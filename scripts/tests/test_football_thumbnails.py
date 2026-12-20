import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from football_thumbnails import render, synchronize
from football_thumbnail_store import Bucket, LIMIT, WARNING


def put(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value),encoding="utf8")


def png():
    buf=io.BytesIO()
    Image.new("RGBA",(20,10),(0,128,0,255)).save(buf,"PNG")
    return buf.getvalue()


class Store:
    def __init__(self):
        self.objects={}
        self.writes=[]
        self.fail_at=None
    def inventory(self):
        return {k:(len(v),hashlib.md5(v).hexdigest()) if isinstance(v,bytes) else v for k,v in self.objects.items()}
    def upload(self,key,data):
        if len(self.writes)==self.fail_at:
            raise RuntimeError("interrupted")
        self.writes.append(key)
        self.objects[key]=data
    def read(self,key):
        return self.objects[key]


class Thumbnails(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.store=Store()
        self.alerts=[]
        put(self.root/"registry/state.json",{"leagues":[{"id":1,"name":"Serie A","country":"italy"}],"teams":{"1":{"clubs":[{"id":10}]}},"worldcup":{"ids":[91]}})
        put(self.root/"registry/teams.json",{"10":{"league_id":99,"name":"Club"}})
        put(self.root/"registry/squads/10.json",[{"id":3},{"id":5}])
        put(self.root/"registry/worldcup/91.json",[{"id":6,"team_id":91,"player_id":4,"status":"official"}])
        self.index={}
        for kind,prefix,ids in (("league","IML",[1]),("team","IMC",[10]),("player","IMP",[3,4,5,6])):
            rows={}
            self.index[kind]={}
            for i in ids:
                key=f"{prefix}-{i:0{ {'IML':4,'IMC':5,'IMP':6}[prefix]}d}"
                rows[key]={"id":key,"ids":{"feed":i},"status":"confirmed","image":{"blocked":i==5,"saved":False,"version":None}}
                data=png()
                folder=self.root/"images"/kind
                folder.mkdir(parents=True,exist_ok=True)
                (folder/f"{i}.png").write_bytes(data)
                self.index[kind][str(i)]={"file":f"{i}.png","sha256":hashlib.sha256(data).hexdigest()}
            put(self.root/"identity"/({"league":"leagues","team":"clubs","player":"players"}[kind]+".json"),rows)
        put(self.root/"images/index.json",self.index)

    def sync(self):
        return synchronize(self.root,self.store,self.alerts.append)

    def test_real_writers_preserve_each_others_player_fields(self):
        from football_player_map import build

        def read(name):
            return json.loads((self.root / name).read_bytes())

        def writer_fields(rows):
            return {key: {k: v for k, v in row.items() if k != "image"} for key, row in rows.items()}

        path = "identity/players.json"
        club_path = "identity/clubs.json"
        clubs = read(club_path)
        clubs["IMC-00010"]["national"] = False
        put(self.root / club_path, clubs)
        state = read("registry/state.json")
        state["squads"] = {"10": "2026-12-01T08:00:00Z"}
        put(self.root / "registry/state.json", state)
        registry = {"3": {"name": "Alex Jones", "date_of_birth": "2000-01-01", "position": "FW"},
                    "5": {"name": "Sam West", "position": "MF"}}
        put(self.root / "registry/players.json", registry)
        saved, blocked = "IMP-000003", "IMP-000005"
        players = read(path)
        players[saved]["ids"]["logs"] = "101"
        players[saved]["links"] = {"logs": {"status": "confirmed", "rule": "admin"}}
        players[saved]["spellings"] = [{"text": "A. Jones", "source": "logs", "status": "confirmed"}]
        put(self.root / path, players)

        build(self.root, "2026-12-09")
        before = read(path)
        self.assertEqual(before[saved]["clubs"][0]["club"], "IMC-00010")
        self.assertEqual(before[saved]["image"]["saved"], False)
        self.sync()
        after = read(path)
        self.assertEqual(writer_fields(after), writer_fields(before))
        version = read("images/thumbnails.json")[saved]["version"]
        self.assertRegex(version, r"^[0-9a-f]{12}$")
        self.assertEqual(after[saved]["image"], {"saved": True, "version": version, "blocked": False})
        self.assertEqual(after[blocked]["image"], {"saved": False, "version": None, "blocked": True})

        registry["3"]["position"] = "MF"
        put(self.root / "registry/players.json", registry)
        build(self.root, "2026-12-10")
        refreshed = read(path)
        self.assertEqual((refreshed[saved]["position"], refreshed[saved]["updated"]), ("MF", "2026-12-10"))
        self.assertEqual({k: r["image"] for k, r in refreshed.items()}, {k: r["image"] for k, r in after.items()})
        self.sync()
        self.assertEqual(read(path), refreshed)


    def test_complete_pairs_and_scope_retry(self):
        self.store.fail_at=1
        with self.assertRaises(RuntimeError): self.sync()
        self.assertFalse((self.root/"images/thumbnails.json").exists())
        self.store.fail_at=None
        self.sync()
        manifest=json.loads((self.root/"images/thumbnails.json").read_bytes())
        self.assertEqual(set(manifest),{"IML-0001","IMC-00010","IMP-000003","IMP-000004"})
        self.assertEqual(len(self.store.writes),8)
        for key,row in manifest.items():
            sizes=(96,256) if key.startswith("IMP") else (64,128)
            for size in sizes:
                data=self.store.objects[f"{key}-{row['version']}-{size}.webp"]
                with Image.open(io.BytesIO(data)) as image:
                    self.assertEqual((image.format,image.size),("WEBP",(size,size)))
                    self.assertEqual(image.convert("RGBA").getpixel((0,0))[3],0)
        players=json.loads((self.root/"identity/players.json").read_bytes())
        self.assertTrue(players["IMP-000003"]["image"]["saved"])
        self.assertFalse(players["IMP-000005"]["image"]["saved"])
        self.assertTrue(players["IMP-000005"]["image"]["blocked"])
        self.sync()
        self.assertEqual(len(self.store.writes),8)
        put(self.root/"registry/worldcup/91.json",[])
        self.sync()
        self.assertNotIn("IMP-000004",json.loads((self.root/"images/thumbnails.json").read_bytes()))
        self.assertFalse(json.loads((self.root/"identity/players.json").read_bytes())["IMP-000004"]["image"]["saved"])

    def test_whole_batch_warn_block_and_retry_counting_old_versions(self):
        initial=self.sync()
        incoming=initial["projected_bytes"]
        self.store=Store()
        self.store.objects["obsolete/previous.webp"]=(LIMIT-incoming,"different")
        with self.assertRaisesRegex(ValueError,"capacity"):self.sync()
        self.assertEqual(self.store.writes,[])
        self.assertIn(str(LIMIT),self.alerts[-1])
        self.store.objects["obsolete/previous.webp"]=(WARNING-incoming,"different")
        self.sync()
        self.assertIn(str(WARNING),self.alerts[-1])
        key=self.store.writes[0]
        self.store.objects[key]=b"x"*len(self.store.objects[key])
        self.assertEqual(self.sync()["uploaded"],1)

    def test_corrupt_original_cannot_be_uploaded(self):
        (self.root/"images/player/3.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"checksum"):self.sync()
        self.assertFalse(self.store.writes)

    def test_unreadable_originals_are_logged_and_other_images_are_uploaded(self):
        malformed = io.BytesIO()
        Image.new("RGB", (12, 12), "green").save(
            malformed, "PNG", exif=b"Exif\x00\x00\x00\x08\x00\x05\x01\x12\x00\x03"
        )
        for player, filename, data in ((3, "3.png", malformed.getvalue()), (4, "4.png", b"invalid image")):
            (self.root / "images/player" / filename).write_bytes(data)
            self.index["player"][str(player)] = {"file": filename, "sha256": hashlib.sha256(data).hexdigest()}
        put(self.root / "images/index.json", self.index)

        with self.assertLogs("football_thumbnails", level="WARNING") as logged:
            report = self.sync()

        self.assertEqual(report["unusable"], 2)
        self.assertEqual(len(logged.output), 2)
        self.assertIn("images/player/3.png", logged.output[0])
        self.assertIn("not a TIFF file", logged.output[0])
        self.assertIn("images/player/4.png", logged.output[1])
        self.assertIn("cannot identify image", logged.output[1])
        manifest = json.loads((self.root / "images/thumbnails.json").read_bytes())
        self.assertEqual(set(manifest), {"IML-0001", "IMC-00010"})
        self.assertEqual(len(self.store.writes), 4)

    def test_archived_badge_with_gif_bytes_uses_first_frame(self):
        data=io.BytesIO()
        first=Image.new("RGB",(24,12),"green")
        first.save(data,format="GIF",save_all=True,append_images=[Image.new("RGB",(24,12),"red")])
        pair=render(data.getvalue(),"png",(64,128))
        im=Image.open(io.BytesIO(pair[64])).convert("RGBA")
        red,green,blue,alpha=im.getpixel((32,32))
        self.assertGreater(green,red)
        self.assertEqual(im.getpixel((0,0))[3],0)
    def test_svg_badges_and_external_references(self):
        svg=b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><circle cx="10" cy="10" r="5"/></svg>'
        pair=render(svg,"svg",(64,128))
        self.assertEqual(set(pair),{64,128})
        with self.assertRaises(ValueError):
            render(svg.replace(b'<circle',b'<image href="file:///private" /><circle'),"svg",(64,128))


class Inventory(unittest.TestCase):
    def test_provision_only_private_bucket_and_refuse_public(self):
        bucket=Bucket("https://example.invalid","test")
        calls=[]
        def request(method,path,**kw):
            calls.append((method,path,kw.get("json")))
            if path=="bucket" and method=="GET":return []
            if method=="POST":return {}
            return {"id":bucket.name,"public":False}
        bucket.request=request
        bucket.ensure_private()
        self.assertIs(calls[1][2]["public"],False)
        bucket.request=lambda *a,**k: [{"id":bucket.name,"public":True}]
        with self.assertRaisesRegex(ValueError,"private"):bucket.ensure_private()

    def test_private_bucket_and_paged_recursive_inventory(self):
        bucket=Bucket("https://example.invalid","test")
        calls=[]
        def request(method,path,**kw):
            calls.append(path)
            if path.startswith("bucket/"):return {"id":bucket.name,"public":False}
            prefix=kw["json"]["prefix"]
            if prefix=="other":return [{"id":"c","name":"old","metadata":{"size":123}}]
            return ([{"id":"a","name":"map","metadata":{"size":11}},{"id":None,"name":"other","metadata":None}]
                    if kw["json"]["offset"]==0 else [{"id":"b","name":"z","metadata":{"size":9}}])
        bucket.request=request
        self.assertEqual(sum(v[0] for v in bucket.inventory(page_size=2).values()),143)
        bucket.request=lambda *a,**k: {"id":bucket.name,"public":True}
        with self.assertRaisesRegex(ValueError,"private"):bucket.inventory()
