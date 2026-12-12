import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_highlight_portraits import CACHE, enrich


class SavedPortraitTests(unittest.TestCase):
    def test_only_identity_urls_survive_without_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archived = {"old":{"status":"verified"}}
            (root/CACHE).write_text(json.dumps({"schema":1,"players":archived}))
            current = "/api/img/player/IMP-000123/96?v=1"
            inputs = [current, "/players/football/one.webp", "https://example.com/unused.png",
                      "/api/img/player/IMP-000123/96?v=1&bad=2", "/api/img/club/IMC-00001/64?v=1"]
            rows = [dict(id=str(i), team="Lens", player="A. One", best_odds=2, player_photo_url=url)
                    for i, url in enumerate(inputs)]
            with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected network access")):
                out, info = enrich(rows, root)
            self.assertEqual([r["player_photo_url"] for r in out], [current, None, None, None, None])
            self.assertEqual(info["team_requests"] + info["image_requests"],0)
            self.assertTrue(all(r["best_odds"] == 2 for r in out))
            self.assertEqual(json.loads((root/CACHE).read_text())["players"],archived)
