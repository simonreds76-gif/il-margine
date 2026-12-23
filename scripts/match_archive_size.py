"""Measure the private football match archive: how many saved match bodies, how many bytes, how many fixtures.

Read-only. Prints totals only, never a file name or any content.
"""
import json
import time

import requests

from hosted_match_store import PREFIX as ARCHIVE
from soccer_data_feed import BUCKET, PREFIX, PrivateStore

ROOT = PREFIX + ARCHIVE


def rows(listing, prefix, page):
    offset = 0
    while True:
        batch = listing(prefix, page, offset)
        yield from batch
        if len(batch) < page:
            return
        offset += page


def measure(listing, page=1000):
    bodies = [row for row in rows(listing, ROOT + "bodies/", page) if row.get("id")]
    saved = sorted(str(row.get("created_at") or "")[:10] for row in bodies if row.get("created_at"))
    return {"bodies": len(bodies),
            "body_bytes": sum(int((row.get("metadata") or {}).get("size") or 0) for row in bodies),
            "fixtures": sum(1 for _ in rows(listing, ROOT + "fixtures/", page)),
            "first_saved": saved[0] if saved else None, "last_saved": saved[-1] if saved else None}


def patiently(send, waits=(2, 5, 15)):
    """Read-only request: try again when storage is busy or the line drops; any other refusal stops at once."""
    for wait in (*waits, None):
        try:
            reply = send()
            if wait is None or (reply.status_code != 429 and reply.status_code < 500):
                reply.raise_for_status()
                return reply
        except (requests.ConnectionError, requests.Timeout):
            if wait is None:
                raise
        time.sleep(wait)


def storage_listing(store):
    def listing(prefix, limit, offset):
        reply = patiently(lambda: store.http.post(store.base + "/object/list/" + BUCKET, timeout=30, allow_redirects=False, json={
            "prefix": prefix, "limit": limit, "offset": offset, "sortBy": {"column": "name", "order": "asc"}}))
        return reply.json()
    return listing


if __name__ == "__main__":
    report = measure(storage_listing(PrivateStore()))
    report["body_megabytes"] = round(report["body_bytes"] / 1048576, 1)
    print(json.dumps(report))
