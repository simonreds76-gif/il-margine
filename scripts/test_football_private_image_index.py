import unittest
from unittest.mock import Mock
from football_public_export import exported
from football_private_image_index import save_index

class PrivateImageIndex(unittest.TestCase):
    def test_private_ids_and_blocked_flags_never_escape_their_projection(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        players = {}
        for n, native, blocked in [(1,928374,False),(2,472001,True),(3,None,False)]:
            key=f"IMP-{n:06}"
            players[key]=dict(id=key, status="confirmed", ids={"feed":native}, image={"blocked":blocked})
        maps=dict(players=players, clubs={}, leagues={})
        with TemporaryDirectory() as temp:
            folder=Path(temp)/"identity"
            folder.mkdir()
            for name,data in maps.items(): (folder/(name+".json")).write_text(json.dumps(data))
            store=Mock()
            store.get.return_value=None
            save_index(folder.parent, store)
            path, index=store.put.call_args.args
            self.assertEqual(path,"identity/image-ids.json")
            self.assertEqual(index,{"version":1,"ids":{"IMP-000001":928374,"IMP-000002":None}})
            store.get.return_value=index
            save_index(folder.parent, store)
            self.assertEqual(store.put.call_count,1)
            for key, row in players.items():
                public=exported(maps,"players",key,row)
                self.assertEqual(public["image"].get("on_demand",False), key=="IMP-000001")
                self.assertNotIn("928374",json.dumps(public))
