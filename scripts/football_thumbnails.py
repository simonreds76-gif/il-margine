"""Prepare and publish the two private WebP renditions of each eligible identity."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import tempfile
from xml.etree import ElementTree

from PIL import Image, ImageOps, UnidentifiedImageError
import requests
import resvg_py

from football_image_backup import eligible_players
from football_image_takedowns import archive_blocks, stamp_image, sync
from football_player_map import map_bytes, replace_file
from football_public_export import KINDS
from football_thumbnail_store import Bucket, LIMIT, WARNING, StorageError

SIZES = {"player":(96,256), "team":(64,128), "league":(64,128)}
MAPS = {"player":"players", "team":"clubs", "league":"leagues"}
LOGGER = logging.getLogger(__name__)


def render(raw, suffix, sizes):
    if suffix == "svg":
        # The offline renderer needs no filesystem or remote image references.
        svg = raw.decode("utf-8-sig")
        if re.search(r"<!DOCTYPE|<!ENTITY|@import|url\(\s*['\"]?(?![#'\"])[^)]", svg, re.I):
            raise ValueError("Unsupported SVG resource")
        for node in ElementTree.fromstring(svg).iter():
            if any(k.rsplit("}",1)[-1] in ("href","base") and not v.startswith("#") for k,v in node.attrib.items()):
                raise ValueError("External SVG resource")
        raw = resvg_py.svg_to_bytes(svg_string=svg,width=max(sizes),height=max(sizes),skip_system_fonts=True)
    # A few legacy badge files have GIF bytes under their archived PNG name. Use frame zero.
    with Image.open(io.BytesIO(raw), formats=["JPEG","PNG","WEBP","GIF"]) as original:
        if original.width * original.height > 32_000_000:
            raise ValueError("Original dimensions too large")
        rgba = ImageOps.exif_transpose(original).convert("RGBA")
    result = {}
    for size in sizes:
        image = ImageOps.pad(rgba,(size,size),method=Image.Resampling.LANCZOS,color=(0,0,0,0))
        buf = io.BytesIO()
        image.save(buf,format="WEBP",quality=80)
        result[size] = buf.getvalue()
    return result


def prepare(root, scratch):
    registry = root/"registry"
    state = json.loads((registry/"state.json").read_bytes())
    if not state["leagues"] or not state["teams"]:
        raise ValueError("Incomplete registry for image scope")
    eligible = eligible_players(registry,state)
    index = json.loads((root/"images/index.json").read_bytes())
    maps, manifest, files = {}, {}, {}
    unusable = 0
    blocks = archive_blocks(root)
    for kind, table in MAPS.items():
        rows = json.loads((root/"identity"/f"{table}.json").read_bytes())
        maps[table] = rows
        for key, row in rows.items():
            native = row["ids"].get("feed")
            if not re.fullmatch(KINDS[table],key) or key != row["id"]:
                raise ValueError("Invalid canonical image ID")
            if key in blocks:
                stamp_image(row, blocks[key])
                continue
            if row.get("merged_into") or row.get("status") != "confirmed" or row.get("image",{}).get("blocked"):
                continue
            if type(native) is not int or native <= 0 or (kind=="player" and native not in eligible):
                continue
            entry = index[kind].get(str(native),{})
            name = entry.get("file")
            if not name:
                continue
            ext = name.rsplit(".",1)[-1]
            if ext not in ("png","webp","jpg","svg") or name != f"{native}.{ext}":
                raise ValueError("Invalid original image filename")
            raw = (root/"images"/kind/name).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
                raise ValueError("Original image checksum failed")
            try:
                pair = render(raw,ext,SIZES[kind])
            except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError, ElementTree.ParseError) as exc:
                unusable += 1
                LOGGER.warning("Skipping unreadable image images/%s/%s (%s) %s",
                               kind, name, type(exc).__name__, exc)
                continue
            digest = hashlib.sha256()
            for size, data in pair.items():
                digest.update(hashlib.sha256(data).digest())
            version = digest.hexdigest()[:12]
            manifest[key] = {"version":version,"sizes":{}}
            for size,data in pair.items():
                path = f"{key}-{version}-{size}.webp"
                (scratch/path).write_bytes(data)
                files[path] = (len(data),hashlib.md5(data,usedforsecurity=False).hexdigest())
                manifest[key]["sizes"][str(size)] = len(data)
    return maps, manifest, files, unusable


def save_manifest(root, maps, manifest, partials):
    blocks = archive_blocks(root)
    for table, rows in maps.items():
        changed = False
        for key,row in rows.items():
            before = row.get("image",{})
            blocked = before.get("blocked", False)
            version = blocks.get(key) if blocked else manifest.get(key, {}).get("version")
            after = dict(before, saved=bool(version) and not blocked, version=version, blocked=blocked)
            if after != before:
                row["image"] = after
                changed = True
        if changed or blocks.keys() & rows.keys():
            data = map_bytes(rows) if table=="players" else (json.dumps(rows,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
            path = root / "identity" / f"{table}.json"
            if path.read_bytes() != data:
                replace_file(path, data)
    for name, records in (("thumbnails.json", manifest), ("thumbnail-partials.json", partials)):
        path = root / "images" / name
        data = map_bytes(records)
        if not path.exists() or path.read_bytes() != data:
            replace_file(path, data)


def missing_objects(store, inventory, files, scratch):
    changes = {}
    for key, (size, md5) in files.items():
        prior, etag = inventory.get(key, (0, ""))
        if key in inventory and prior == size:
            if etag.lower() == md5:
                continue
            if not re.fullmatch(r"[0-9a-fA-F]{32}", etag) and store.read(key) == (scratch/key).read_bytes():
                continue
        changes[key] = size - prior
    return changes


def remove_blocked_objects(store, inventory, blocks):
    keys = [
        name for name in inventory
        if (match := re.fullmatch(r"(IMP-[0-9]{6}|IMC-[0-9]{5}|IML-[0-9]{4})-[a-f0-9]{12}-(64|96|128|256)\.webp", name))
        and match[1] in blocks
    ]
    for offset in range(0, len(keys), 100):
        store.remove(keys[offset:offset + 100])
    removed = set(keys)
    return {name: item for name, item in inventory.items() if name not in removed}, len(keys)


def synchronize(root, store, alert, *, dry_run=False, workers=1, reconcile_only=False, refresh=None):
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        maps, manifest, files, unusable = prepare(root,scratch)
        inventory = store.inventory()
        blocks = archive_blocks(root)
        removed = 0
        if blocks and not dry_run and not reconcile_only:
            inventory, removed = remove_blocked_objects(store, inventory, blocks)
        used = sum(size for size,_ in inventory.values())
        changes = missing_objects(store, inventory, files, scratch)
        projected = used + sum(changes.values())
        if not reconcile_only and max(used,projected) >= WARNING:
            blocked = max(used,projected) >= LIMIT
            alert(f"Football thumbnail {'upload blocked' if blocked else 'storage warning'}. "
                  f"Current {used} bytes, projected {projected} bytes, limit {LIMIT} bytes, "
                  f"current headroom {LIMIT-used} bytes, projected headroom {LIMIT-projected} bytes.")
            if blocked:
                raise ValueError("Thumbnail bucket capacity limit")
        uploaded = 0
        if reconcile_only and not dry_run:
            complete, partial = {}, {}
            for key, row in manifest.items():
                version = row["version"]
                sizes = {s: n for s, n in row["sizes"].items() if f"{key}-{version}-{s}.webp" not in changes}
                if len(sizes) == len(row["sizes"]):
                    complete[key] = row
                elif sizes:
                    partial[key] = {"version": version, "sizes": sizes}
            save_manifest(root, maps, complete, partial)
        elif not dry_run:
            def upload(key):
                store.upload(key,(scratch/key).read_bytes())
            # Complete all size reductions before parallel growth can consume the released space.
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for growing in (False,True):
                    list(pool.map(upload,(key for key,delta in changes.items() if (delta>0)==growing)))
            if refresh:
                fresh = refresh(root)
                new_blocks = fresh.keys() - blocks.keys()
                if new_blocks:
                    for key in new_blocks:
                        manifest.pop(key, None)
                        for records in maps.values():
                            if key in records:
                                stamp_image(records[key], fresh[key])
                    files = {name: data for name, data in files.items() if
                             name.rsplit("-", 2)[0] not in new_blocks}
                    _, extra_removed = remove_blocked_objects(store, store.inventory(), new_blocks)
                    removed += extra_removed
            if changes and missing_objects(store, store.inventory(), files, scratch):
                raise StorageError("verify-upload", getattr(store, "last_status", None),
                                   "Expected thumbnails are missing or differ in storage inventory")
            save_manifest(root, maps, manifest, {})
            uploaded = len(changes)
        return {"eligible_with_originals":len(manifest), "sizes":len(files), "unusable":unusable,
                "used_bytes":used, "projected_bytes":projected, "planned":len(changes),
                "verified_objects":len(files)-sum(key in files for key in changes), "uploaded":uploaded, "removed":removed}


def notify(message):
    print(message,flush=True)
    response = requests.post(
        "https://api.telegram.org/bot"+os.environ["OPS_ALERT_TELEGRAM_BOT_TOKEN"]+"/sendMessage",
        json={"chat_id":os.environ["OPS_ALERT_TELEGRAM_CHAT_ID"],"text":message},timeout=20)
    if not response.ok:
        raise RuntimeError("Thumbnail capacity notification failed")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--reconcile-only", action="store_true",
                        help="Read the private inventory and rebuild local availability without uploading")
    args=parser.parse_args()
    try:
        store=Bucket(os.environ["NEXT_PUBLIC_SUPABASE_URL"],os.environ["SUPABASE_SERVICE_ROLE_KEY"])
        if not args.reconcile_only:
            store.ensure_private()
        report=synchronize(args.archive,store,notify,workers=8,reconcile_only=args.reconcile_only, refresh=sync)
    except StorageError as exc:
        parser.exit(1, f"{exc}\n")
    except (ValueError, KeyError, OSError, TypeError, RuntimeError, requests.RequestException):
        parser.exit(1,"Private thumbnail preparation or storage failed. No manifest was committed.\n")
    print(json.dumps(report,sort_keys=True))


if __name__=="__main__":
    main()
