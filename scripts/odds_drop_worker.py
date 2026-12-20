"""Private daytime worker. GitHub concurrency serializes all hosted writers."""

import contextlib
import gzip
import io
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import odds_drop as d
import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

UK = ZoneInfo("Europe/London")
STATE = "odds-drop-state"
DESK = "odds-drop-private"
DB = "checkpoint-v1.bin"
INTENT = "attempt-v1.bin"
BOARD = "desk-v1.bin"
EARLY = 320
CORE = 3900


def window(t):
    here = datetime.fromtimestamp(t, UK)
    return tuple(
        here.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
        for h in (7, 9, 23)
    )


def allowance(db, t):
    morning, start, stop = window(t)
    if not morning <= t < stop:
        return 0
    used = db.execute("select count(*) from calls where at>?", (t - d.DAY,)).fetchone()[
        0
    ]
    if t < start:
        early = db.execute(
            "select count(*) from calls where at>=?", (morning,)
        ).fetchone()[0]
        # Reserve the normal day. Optional early scans back off first.
        return max(0, min(EARLY - early, 4400 - used))
    return max(0, d.KEYED_CAP - used)


def cadence(cost, early):
    return max(90, math.ceil(cost * (7200 / EARLY if early else 50400 / CORE)))


def latest(db):
    return db.execute("select coalesce(max(poll),0) from runs").fetchone()[0]


def guard(db, save, t, limit, clock=time.time):
    parent = latest(db)
    stop = window(t)[2]
    n = 0

    def admit(now):
        nonlocal n
        if now >= stop or n >= limit:
            raise d.Stop("window or allowance exhausted")
        # A killed runner may lose the current SQLite transaction. Persist
        # coverage for the next block before sending anything to the provider.
        if n % 40 == 0:
            save({"at": t, "parent": parent, "reserved": min(limit, n + 40)})
        if clock() >= stop:
            raise d.Stop("end of day")
        n += 1

    return admit


def recover(db, marker, now):
    parent = marker["parent"]
    if latest(db) < parent:
        raise RuntimeError("outdated checkpoint")
    if latest(db) > parent or not marker["reserved"]:
        return False
    poll = marker["at"]
    if poll <= parent:
        raise RuntimeError("invalid reservation")
    with db:
        db.executemany(
            "insert into calls values(?,?,0)",
            [(now, "interrupted")] * marker["reserved"],
        )
        db.executemany("insert into sweeps values(?,?)", [(poll, s) for s in d.MARKETS])
        db.execute(
            "insert into runs values(?,?,?,?)",
            (poll, "failed", marker["reserved"], now + 90),
        )
        d.gate(db, "poll", now + 90)
    return True


class Storage:
    def __init__(self):
        self.url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].strip().rstrip("/")
        self.secret = os.environ["SUPABASE_SERVICE_ROLE_KEY"].strip()
        if not self.secret or not re.fullmatch(
            r"https://[a-z0-9]+\.supabase\.co", self.url
        ):
            raise RuntimeError("invalid storage configuration")

    def call(self, method, path, **kwargs):
        headers = {
            "apikey": self.secret,
            "Authorization": "Bearer " + self.secret,
            "Cache-Control": "no-cache",
        }
        if "data" in kwargs:
            headers.update(
                {
                    "content-type": "application/octet-stream",
                    "x-upsert": "true",
                    "cache-control": "max-age=0",
                }
            )
        response = requests.request(
            method,
            self.url + "/storage/v1/" + path,
            headers=headers,
            allow_redirects=False,
            timeout=(10, 60),
            **kwargs,
        )
        if not 200 <= response.status_code < 300:
            raise RuntimeError("storage request rejected")
        return response

    def private(self, bucket):
        info = self.call("GET", "bucket/" + bucket).json()
        if info.get("public") is not False or info.get("id") != bucket:
            raise RuntimeError("private storage required")

    def cipher(self, bucket, name):
        return AESGCM(
            HKDF(
                algorithm=hashes.SHA256(),
                length=32,
                salt=bucket.encode(),
                info=name.encode(),
            ).derive(self.secret.encode())
        )

    def put(self, bucket, name, raw):
        self.private(bucket)
        iv = os.urandom(12)
        blob = self.cipher(bucket, name).encrypt(
            iv, gzip.compress(raw, compresslevel=3), None
        )
        # Same versioned envelope as the site reader: IV, authentication tag, ciphertext.
        self.call(
            "POST", "object/" + bucket + "/" + name, data=iv + blob[-16:] + blob[:-16]
        )

    def read(self, bucket, name):
        self.private(bucket)
        path = "object/authenticated/" + bucket + "/" + name
        blob = self.call("GET", path, params={"v": time.time_ns()}).content
        return gzip.decompress(
            self.cipher(bucket, name).decrypt(blob[:12], blob[28:] + blob[12:28], None)
        )

    def remember(self, marker):
        self.put(STATE, INTENT, json.dumps(marker).encode())


def checkpoint(db, store):
    # Only trim the worker's rotating copy, retaining the whole board, the
    # confirmation lookback and all rolling reservations. Originals stay private.
    cutoff = time.time() - d.DAY - 2 * d.CONFIRM
    with db:
        for table in (
            "moves",
            "health",
            "freshness",
            "coverage",
            "slate",
            "baseline_counts",
            "sweeps",
            "runs",
            "observations",
            "open_baselines",
        ):
            db.execute(f"DELETE FROM {table} WHERE poll<?", (cutoff,))
        db.execute("DELETE FROM calls WHERE at<?", (cutoff,))
        db.execute("DELETE FROM events WHERE kickoff<?", (cutoff,))
        db.execute(
            "DELETE FROM closed WHERE NOT EXISTS (SELECT 1 FROM events WHERE events.sport=closed.sport AND events.event=closed.event)"
        )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "state.sqlite3"
        db.execute("VACUUM INTO ?", (str(path),))
        store.put(STATE, DB, path.read_bytes())


def restore(store, path):
    path.write_bytes(store.read(STATE, DB))
    db = d.connect(path)
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or not latest(db):
        raise RuntimeError("invalid checkpoint")
    if recover(db, json.loads(store.read(STATE, INTENT)), time.time()):
        checkpoint(db, store)
    return db


def publish(db, store, directory, verify=False):
    d.export(db, directory, 5)
    pair = {
        s: json.loads((directory / (s + ".json")).read_text(encoding="utf8"))
        for s in d.MARKETS
    }
    if any((item["run"] or {}).get("poll") != latest(db) for item in pair.values()):
        raise RuntimeError("mixed export")
    raw = json.dumps(pair, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > 64 * 1024 * 1024:
        raise RuntimeError("snapshot too large")
    store.put(DESK, BOARD, raw)
    if verify and store.read(DESK, BOARD) != raw:
        raise RuntimeError("readback failed")


def cycle(db, store, directory, check=False):
    now = time.time()
    _, start, stop = window(now)
    limit = allowance(db, now)
    early = now < start
    previous = db.execute(
        "SELECT calls FROM runs WHERE state='complete' ORDER BY poll DESC LIMIT 1"
    ).fetchone()
    estimate = max(8, previous[0] if previous else 30)
    if (
        now >= stop - max(90, estimate * 2)
        or limit < estimate
        or (early and now >= start - cadence(estimate, True))
    ):
        return False
    db.scan_limit = limit
    db.before_request = guard(db, store.remember, now, limit)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            d.sweep(db, None, lambda cost, keyed: cadence(cost, early))
    except d.Stop:
        print("Collector deferred by a guard or unavailable discovery.", flush=True)
    finally:
        db.before_request = None
        db.scan_limit = None
        checkpoint(db, store)
    publish(db, store, directory, verify=check)
    if db.execute(
        "SELECT 1 FROM calls WHERE at>=? AND code in (401,403)", (now,)
    ).fetchone():
        raise RuntimeError("provider access rejected")
    print("Private two-sport scan saved", d.iso(latest(db)), flush=True)
    return True


def main():
    if not os.getenv("INFERSPORTS_API_KEY", "").strip():
        raise RuntimeError("key required")
    now = time.time()
    morning, start, stop = window(now)
    if now >= stop or now < morning - 1200:
        print("Outside UK schedule.")
        return
    os.umask(0o077)
    end = min(stop, now + 165 * 60)
    store = Storage()
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        path = directory / "pilot.sqlite3"
        with d.exclusive(path), contextlib.closing(restore(store, path)) as db:
            first = True
            while True:
                now = time.time()
                target = max(morning, d.next_start(db))
                if max(target, now) >= end:
                    return
                if target > now:
                    time.sleep(target - now + 0.1)
                    continue
                if not cycle(db, store, directory, first):
                    if now < start < end:
                        time.sleep(start - now + 0.1)
                        continue
                    return
                first = False


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - keep secrets and all response data out of public logs
        sys.exit(
            "Collector stopped safely ("
            + type(exc).__name__
            + "). Check storage, ledger and configuration."
        )
