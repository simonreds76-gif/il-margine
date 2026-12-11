import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from football_image_takedowns import archive_blocks, collect_blocks, stamp_image
from football_thumbnails import remove_blocked_objects
from football_public_export import export_map
from football_private_image_index import save_index


class TestThumbnailTakedowns(TestCase):
    id = "IMP-000010"
    version = "abcdef001234"

    def test_replay_keeps_existing_blocks_and_rejects_changed_versions(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            collect_blocks(root, [{"id": self.id, "version": self.version}])
            self.assertEqual(collect_blocks(root, []), {self.id: self.version})
            self.assertEqual(archive_blocks(root), {self.id: self.version})
            with self.assertRaises(ValueError):
                collect_blocks(root, [{"id": self.id, "version": "123456789012"}])

    def test_block_clears_image_availability_and_keeps_its_new_version(self):
        row = {"image": {"saved": True, "version": "000000000011", "other": "keep"}}
        stamp_image(row, self.version)
        self.assertEqual(row["image"], {"saved": False, "blocked": True,
                                       "version": self.version, "other": "keep"})

    def test_private_and_public_projection_block_a_previous_saved_image(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            collect_blocks(root, [{"id": self.id, "version": self.version}])
            src = root / "identity"
            (root / "registry").mkdir()
            (root / "registry/state.json").write_text('{"teams": {}}')
            item = {"id": self.id, "name": "Sample Player", "status": "confirmed", "ids": {"feed": 4},
                    "image": {"saved": True, "version": "000000000011"}}
            (src / "players.json").write_text(json.dumps({self.id: item}))
            for name in ("clubs.json", "leagues.json"):
                (src / name).write_text("{}")
            output = root / "map.json.gz"
            export_map(root, output)
            image = json.loads(gzip.decompress(output.read_bytes()))["players"][self.id]["image"]
            self.assertEqual(image, {"blocked": True, "saved": False, "version": self.version})
            private = Mock()
            save_index(root, private)
            private.put.assert_called_once_with("identity/image-ids.json", {"version": 1, "ids": {self.id: None}})

    def test_cleanup_removes_every_version_and_keeps_unrelated_objects(self):
        other = "IMP-000011-abcdef001234-96.webp"
        stale = [self.id + "-" + version + "-" + size + ".webp"
                 for version in (self.version, "123456789012") for size in ("96", "256")]
        inventory = {key: (10, "hash") for key in (*stale, other)}
        bucket = Mock()
        left, removed = remove_blocked_objects(bucket, inventory, {self.id: self.version})
        self.assertEqual(left, {other: inventory[other]})
        self.assertEqual(removed, 4)
        bucket.remove.assert_called_once_with(stale)
