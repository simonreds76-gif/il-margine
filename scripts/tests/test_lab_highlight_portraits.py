import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_highlight_portraits import CACHE, enrich


class SavedPortraitTests(unittest.TestCase):
    def test_fixture_identity_absent_and_ambiguous_assets_do_not_trigger_http(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"football-squad-portraits.json").write_text(json.dumps([
                {"clubs":["Lens"],"players":[{"name":"Alex One","aliases":["A. One"],"file":"one.webp"},
                                             {"name":"Sam A","aliases":["Sam"],"file":"a.webp"},
                                             {"name":"Sam B","aliases":["Sam"]}]}]))
            archived = {"old":{"status":"verified"}}
            (root/CACHE).write_text(json.dumps({"schema":1,"players":archived}))
            rows = [dict(id=str(i), team=team, player=name, best_odds=2,
                         player_photo_url="https://images.fotmob.com/unused.png")
                    for i,(team,name) in enumerate([("Lens","A. One"),("Other","Alex One"),("Lens","Sam")])]
            with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected network access")):
                out, info = enrich(rows,root,catalogue=root)
            self.assertEqual([r["player_photo_url"] for r in out],["/players/football/one.webp",None,None])
            self.assertEqual(info["team_requests"] + info["image_requests"],0)
            self.assertTrue(all(r["best_odds"] == 2 for r in out))
            self.assertEqual(json.loads((root/CACHE).read_text())["players"],archived)
