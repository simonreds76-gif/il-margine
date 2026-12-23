"""Copy the private football match archive into a second private place, file for file.

Saved match bodies are named by their checksum and never change, so each is copied once and checked against its
name. A fixture's pointer file and history are read again until two weeks after kick-off, then left alone.
Read-only on the archive. Prints totals only, never a file name or any content.
"""
import argparse
import base64
import gzip
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hosted_match_store import PREFIX as ARCHIVE
from match_archive_size import rows, storage_listing
from soccer_data_feed import BUCKET, PREFIX, PrivateStore, steady

ROOT = PREFIX + ARCHIVE
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}")


def safe(name):
    if not SAFE.fullmatch(str(name)):
        raise ValueError("Unexpected name in the archive listing")
    return name


def verified_body(name, data):
    """A saved body must decode to content whose checksum is its own file name."""
    doc = json.loads(data)
    raw = gzip.decompress(base64.b64decode(doc["body"], validate=True))
    sha = hashlib.sha256(raw).hexdigest()
    if doc.get("sha256") != sha or name != sha + ".json":
        raise ValueError("Saved match body failed its checksum")
    return data


def keep(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def copy_tree(listing, fetch, prefix, target, page, replace):
    """Copy every file under a folder; returns how many were written."""
    written = 0
    for row in rows(listing, prefix, page):
        name = safe(row["name"])
        if row.get("id") is None:
            written += copy_tree(listing, fetch, prefix + name + "/", target / name, page, replace)
        elif replace or not (target / name).exists():
            keep(target / name, fetch(prefix + name))
            written += 1
    return written


def settled(pointer, now, days):
    """True when the saved pointer says the match kicked off more than `days` ago."""
    try:
        kickoff = datetime.fromisoformat(str(json.loads(pointer.read_bytes())["fixture"]["event_date"]).replace("Z", "+00:00"))
        if kickoff.tzinfo is None:
            kickoff = kickoff.replace(tzinfo=timezone.utc)
        return now - kickoff > timedelta(days=days)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def backup(listing, fetch, out, now, page=1000, settle_days=14):
    base = out / ARCHIVE.strip("/")
    report = dict(bodies=0, bodies_new=0, fixtures=0, fixtures_refreshed=0, history_new=0, other_files=0)
    for row in rows(listing, ROOT + "bodies/", page):
        if row.get("id") is None:
            continue
        name = safe(row["name"])
        report["bodies"] += 1
        target = base / "bodies" / name[:2] / name
        if not target.exists():
            keep(target, verified_body(name, fetch(ROOT + "bodies/" + name)))
            report["bodies_new"] += 1
    for row in rows(listing, ROOT + "fixtures/", page):
        fixture = safe(row["name"])
        report["fixtures"] += 1
        folder = base / "fixtures" / fixture
        if settled(folder / "current.json", now, settle_days):
            continue
        keep(folder / "current.json", fetch(ROOT + f"fixtures/{fixture}/current.json"))
        report["fixtures_refreshed"] += 1
        report["history_new"] += copy_tree(listing, fetch, ROOT + f"fixtures/{fixture}/history/", folder / "history", page, False)
    for row in rows(listing, ROOT, page):
        name = safe(row["name"])
        if name in ("bodies", "fixtures"):
            continue
        if row.get("id") is None:
            report["other_files"] += copy_tree(listing, fetch, ROOT + name + "/", base / name, page, True)
        else:
            keep(base / name, fetch(ROOT + name))
            report["other_files"] += 1
    return report


def storage_fetch(store):
    def fetch(path):
        url = store.base + "/object/authenticated/" + BUCKET + "/" + path
        reply = steady(lambda: store.http.get(url, timeout=30, allow_redirects=False))
        reply.raise_for_status()
        return reply.content
    return fetch


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    store = PrivateStore()
    report = backup(storage_listing(store), storage_fetch(store), args.out, datetime.now(timezone.utc))
    kept = sum(1 for _ in (args.out / ARCHIVE.strip("/") / "bodies").glob("*/*.json"))
    report["bodies_in_copy"] = kept
    print(json.dumps(report))
    if kept < report["bodies"]:
        raise SystemExit("The copy holds fewer match bodies than the archive")
