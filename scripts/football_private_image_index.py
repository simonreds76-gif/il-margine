"""Publish the canonical image allowlist inside the existing private connection store."""
import argparse
import json
from pathlib import Path
import re

from football_public_export import KINDS
from football_image_takedowns import archive_blocks

def feed_id(row):
    value = row.get("ids", {}).get("feed")
    return value if type(value) is int and value > 0 else None

def save_index(archive, store):
    blocks = archive_blocks(archive)
    ids = {}
    for kind, pattern in KINDS.items():
        for key, row in json.loads((archive/"identity"/(kind+".json")).read_bytes()).items():
            if key != row.get("id") or not re.fullmatch(pattern, key):
                raise ValueError("Invalid private image identity")
            native = feed_id(row)
            if row.get("merged_into") or row.get("status") != "confirmed":
                continue
            if key in blocks or (row.get("image") or {}).get("blocked"):
                ids[key] = None
            elif native is not None:
                ids[key] = native
    path = "identity/image-ids.json"
    index = {"version":1, "ids":ids}
    if store.get(path) != index:
        store.put(path, index)
    return len(ids)

if __name__ == "__main__":
    from soccer_data_feed import PrivateStore
    p = argparse.ArgumentParser()
    p.add_argument("--archive", type=Path, required=True)
    args = p.parse_args()
    try:
        print("Private image identities:", save_index(args.archive, PrivateStore()))
    except Exception:
        p.exit(1, "Unable to publish the private image index.\n")
