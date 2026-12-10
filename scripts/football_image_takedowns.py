"""Copy permanent image takedowns from private operations storage into a local archive checkout."""
import argparse
import json
import os
from pathlib import Path
import re

import requests

from football_player_map import map_bytes, replace_file
from football_thumbnail_store import StorageError, safe_message

PATH = "identity/takedowns.json"
KEY = re.compile(r"IMP-[0-9]{6}|IMC-[0-9]{5}|IML-[0-9]{4}")
VERSION = re.compile(r"[a-f0-9]{12}")


def checked_block(key, version):
    if not (isinstance(key, str) and KEY.fullmatch(key) and
            isinstance(version, str) and VERSION.fullmatch(version)):
        raise ValueError("Invalid football image takedown")


def archive_blocks(archive):
    path = archive / PATH
    if not path.is_file():
        return {}
    document = json.loads(path.read_bytes())
    if not isinstance(document, dict):
        raise ValueError("Invalid football image takedown archive")
    for key, version in document.items():
        checked_block(key, version)
    return document


def collect_blocks(archive, rows):
    blocks = archive_blocks(archive)
    for row in rows:
        key, version = row["id"], row["version"]
        checked_block(key, version)
        if blocks.setdefault(key, version) != version:
            raise ValueError("Football image takedown version changed")
    path = archive / PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    content = map_bytes(blocks)
    if not path.exists() or path.read_bytes() != content:
        replace_file(path, content)
    return blocks


def live_blocks(url, key):
    page_size = 250
    rows, after = [], ""
    endpoint = url.rstrip("/") + "/rest/v1/football_image_takedowns"
    headers = {"apikey": key, "Authorization": "Bearer " + key}
    with requests.Session() as http:
        while True:
            params = {"select": "id,version", "order": "id.asc", "limit": page_size}
            if after:
                params["id"] = "gt." + after
            response = http.get(endpoint, params=params, headers=headers, timeout=20, allow_redirects=False)
            if not 200 <= response.status_code < 300:
                raise StorageError("takedown-list", response.status_code, safe_message(response, key))
            batch = response.json()
            if not isinstance(batch, list) or len(batch) > page_size:
                raise ValueError("Invalid football image takedown list")
            for row in batch:
                checked_block(row["id"], row["version"])
                if row["id"] <= after:
                    raise ValueError("Repeated or unordered football image takedown")
                after = row["id"]
            rows.extend(batch)
            if len(batch) < page_size:
                return rows


def sync(archive):
    return collect_blocks(archive, live_blocks(
        os.environ["NEXT_PUBLIC_SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"]))


def stamp_image(row, version):
    row["image"] = dict(row.get("image") or {}, saved=False, blocked=True, version=version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        print("Private football image takedowns:", len(sync(args.archive)))
    except StorageError as exc:
        parser.exit(1, f"{exc}\n")
    except (OSError, TypeError, ValueError, KeyError, requests.RequestException):
        parser.exit(1, "Private football image takedowns could not be read.\n")


if __name__ == "__main__":
    main()
