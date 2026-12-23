"""Shared, quota-bounded football evidence for hosted batch jobs."""
import sys
import hashlib
import json
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

import requests

UTC = timezone.utc
LEAGUES = {
    "epl": ("competition_705uv6jm8myn", 47, "Premier League"),
    "serie-a": ("competition_oerg2ei7clgj", 55, "Serie A"),
    "bundesliga": ("competition_897d0j7x1ypu", 54, "Bundesliga"),
    "ligue-1": ("competition_7x8p84ket95z", 53, "Ligue 1"),
    "la-liga": ("competition_ozwhqjc3z9ic", 87, "La Liga"),
}
BUCKET = "statshub-daily-private"
PREFIX = "football-evidence-v1/"
ROOT = "https://api.soccer-data.co/v1/"
DAILY_LIMIT = 50


class Pending(RuntimeError):
    """Coverage unavailable. Retain the prior verified state."""


class StoppageUnread(Pending):
    """The shot map has a penalty at 45 or 90 but the timeline has no event to give its added time.

    `partial` is what the shot map does know: every penalty, with label None where the figure is missing.
    """
    def __init__(self, partial):
        super().__init__("Stoppage-time event missing from the timeline")
        self.partial = partial


def dt(value):
    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("Missing fixture timezone")
    return value.astimezone(UTC)


def opaque(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()[:24]


def norm(name):
    letters = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub("[^a-z0-9]", "", letters.lower())


def steady(send, waits=(2, 5, 15)):
    """Send again when storage is busy or the line drops. Only for requests that are safe to repeat."""
    for wait in waits:
        try:
            reply = send()
            if reply.status_code != 429 and reply.status_code < 500:
                return reply
        except (requests.ConnectionError, requests.Timeout):
            pass
        time.sleep(wait)
    return send()


class PrivateStore:
    def __init__(self):
        base = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
        if urlsplit(base).hostname != "nuqcgzbagxtbxlqrhtvc.supabase.co" or not base.startswith("https://"):
            raise ValueError("Unexpected private storage host")
        self.base = base + "/storage/v1"
        self.http = requests.Session()
        key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        self.http.headers.update({"apikey": key, "Authorization": "Bearer " + key})
        r = steady(lambda: self.http.get(self.base + "/bucket/" + BUCKET, timeout=15, allow_redirects=False))
        r.raise_for_status()
        meta = r.json()
        if meta.get("public") is not False or meta.get("id") != BUCKET:
            raise ValueError("Unverified private bucket")

    def get(self, path):
        r = steady(lambda: self.http.get(self.base + "/object/authenticated/" + BUCKET + "/" + PREFIX + path,
                                         timeout=20, allow_redirects=False))
        if r.status_code in (400, 404) and str(r.json().get("statusCode")) == "404":
            return None
        r.raise_for_status()
        return r.json()

    def put(self, path, body, replace=True):
        def send():
            return self.http.post(self.base + "/object/" + BUCKET + "/" + PREFIX + path,
                                  json=body, headers={"x-upsert": str(replace).lower(), "Cache-Control": "no-store"},
                                  timeout=20, allow_redirects=False)
        # A create-only save is a claim: a repeat could meet its own first copy and report it as already taken.
        r = steady(send) if replace else send()
        if not replace and r.status_code in (400, 409) and (
                "already exists" in r.text.lower() or "duplicate" in r.text.lower()):
            return False
        r.raise_for_status()
        return True


class Feed:
    def __init__(self, store=None, clock=None, http=None, *, cache_only=False):
        self.cache_only = cache_only
        self.store = store or PrivateStore()
        self.clock = clock or (lambda: datetime.now(UTC))
        self.http = http or requests.Session()
        self.memo = {}
        self.cursor = {}
        self.used = 0

    def reserve(self, path):
        day = self.clock().date().isoformat()
        # The verified private test used 43 calls before the shared ledger existed.
        first = 44 if day == "2026-12-02" else 1
        # Keep five calendar calls available when high-volume match details run first.
        kind = "calendar" if path == "matches" else ("lineup" if path.endswith("/lineups") else "detail")
        slots = range(first, 51) if kind == "calendar" else range(max(first, 6), 12 if kind == "lineup" else 51)
        start = self.cursor.get((day, kind), slots.start)
        for n in range(start, slots.stop):
            if self.store.put(f"budget/{day}/{n:02}.json", {"reservedAt": self.clock().isoformat()}, False):
                self.cursor[(day, kind)] = n + 1
                self.used += 1
                return day
        raise Pending("Daily free allowance reserved; retained for next UTC day")

    def read(self, path, params=None, ttl=timedelta(days=3), refresh=False):
        params = params or {}
        name = path + "?" + urlencode(sorted(params.items()))
        digest = opaque(name)
        key = "cache/" + digest + ".json"
        cached = self.memo.get(key) or self.store.get(key)
        now = self.clock()
        if cached and timedelta(0) <= now - dt(cached["at"]) < ttl and (self.cache_only or not refresh):
            self.memo[key] = cached
            return cached
        if self.cache_only:
            raise Pending("Fresh saved football evidence unavailable")
        if not re.fullmatch(r"matches(?:/match_[a-zA-Z0-9]+/(?:shotmap|timeline|lineups|player-stats))?", path):
            raise ValueError("Unexpected resource")
        # Deduplicate concurrent cache misses. Failed attempts become retryable next minute.
        lease = f"locks/{now:%Y%m%d%H%M}/{digest}.json"
        if not self.store.put(lease, {"at": now.isoformat()}, False):
            for pause in (1, 2, 4):
                time.sleep(pause)
                saved = self.store.get(key)
                if saved and (not cached or dt(saved["at"]) > dt(cached["at"])):
                    self.memo[key] = saved
                    return saved
            raise Pending("Another job is refreshing this resource")
        charged_day = self.reserve(path)
        # Separate processes share seven-second slots, including retries.
        # A rolling minute contains at most ten slot starts.
        for _ in range(16):
            instant = self.clock().timestamp()
            tick = int(instant // 7)
            if self.store.put(f"pace/{now:%Y%m%d}/{tick}.json", {"at": now.isoformat()}, False):
                break
            time.sleep(max(0.2, (tick + 1) * 7 - instant + 0.1))
        else:
            raise Pending("Concurrent feed requests deferred")
        sent_at = self.clock()
        if sent_at.date().isoformat() != charged_day or (sent_at.hour, sent_at.minute, sent_at.second) >= (23, 59, 30):
            raise Pending("UTC allowance rollover; retry after midnight")
        r = self.http.get(ROOT + path, params=params, headers={"X-Api-Key": os.environ["SOCCER_DATA_API_KEY"]},
                          timeout=25, allow_redirects=False)
        if r.status_code != 200 or r.headers.get("X-Cache", "").upper() == "STALE":
            raise Pending(f"Feed unavailable (HTTP {r.status_code}); retained for retry")
        obj = r.json()
        if "data" not in obj or obj.get("error"):
            raise Pending("Missing data in response")
        entry = {"at": self.clock().isoformat(), "body": obj}
        self.store.put(key, entry)
        self.memo[key] = entry
        return entry

    def calendar(self, league, *, match_day=None):
        now = self.clock()
        day = now.date()
        comp = LEAGUES[league][0]
        params = dict(competition_id=comp, date_from=str(day - timedelta(days=8)),
                      date_to=str(day + timedelta(days=21)), per_page=100)
        if match_day is not None:
            params.update(date_from=match_day.isoformat(), date_to=match_day.isoformat())
        # Overnight scan plus refresh when a previously scheduled game should have finished.
        page = self.read("matches", params, ttl=timedelta(hours=24))
        def overdue(f):
            return (f.get("status") in {"scheduled", "live", "in_play", "halftime"} and
                    dt(f["utc_date"]) + timedelta(minutes=115) <= now)
        if now - dt(page["at"]) >= timedelta(hours=2) and any(overdue(f) for f in page["body"]["data"]):
            try:
                page = self.read("matches", params, refresh=True)
            except Pending as held:
                # The saved list above is still inside its day. A refresh that cannot be had now is
                # asked for again on the next run; it must not stop the league's other fixtures.
                # stderr: the schedule planner's stdout is read as JSON.
                print(f"Calendar refresh held for {league} ({held}); using the list saved at {page['at']}", file=sys.stderr)
        body = page["body"]
        rows = list(body["data"])
        pages = body["meta"]["total_pages"]
        if not 0 <= pages <= 5:
            raise Pending("Unverified calendar page count")
        for number in range(2, pages + 1):
            extra = self.read("matches", dict(params, page=number), ttl=timedelta(hours=2))
            rows.extend(extra["body"]["data"])
        if (len(rows) != body["meta"]["total"] or len({f["id"] for f in rows}) != len(rows)
                or any(f["competition_id"] != comp or not params["date_from"] <= dt(f["utc_date"]).date().isoformat() <= params["date_to"]
                       or not all(f[k].get("id") and f[k].get("name") for k in ("home_team", "away_team"))
                       or f["home_team"]["id"] == f["away_team"]["id"] for f in rows)):
            raise Pending("Incomplete or inconsistent league calendar")
        return rows, page["at"]
