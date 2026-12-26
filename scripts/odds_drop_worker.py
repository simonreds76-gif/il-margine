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
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import odds_drop as d
import odds_drop_steam as steam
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
# The site refuses to unpack more than this.
BOARD_LIMIT = 64 * 1024 * 1024
EARLY = 320
CORE = 3900
# NBA plays late in the UK: a basketball-only window from 23:00 to 03:30,
# paced so its calls fit the rolling 24h cap with the day plan.
NIGHT = 230
NIGHT_HOURS = (23, 4.5)
NIGHT_SPORTS = ("basketball",)


# Statuses and waits for a storage answer worth asking again.
BUSY = (408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524)
CALL_WAITS = (2, 5, 10)
# A save still rejected after those is repeated before the next scan.
SAVE_WAITS = (15, 30, 60, 120)


class Halt(RuntimeError):
    """A stop whose reason is safe to print: fixed words, a status and public names only."""

    def __init__(self, reason, retry=False):
        super().__init__(reason)
        self.reason = reason
        self.retry = retry


def last_reason(exc):
    # Only a Halt carries words written in this file. Anything else shows its kind alone.
    return exc.reason if isinstance(exc, Halt) else type(exc).__name__


def window(t):
    here = datetime.fromtimestamp(t, UK)
    return tuple(
        here.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
        for h in (7, 9, 23)
    )


def night(t):
    """The basketball-only night window holding t, as (begin, end), or None."""
    here = datetime.fromtimestamp(t, UK)
    for back in (0, 1):
        day = (here - timedelta(days=back)).date()
        begin = datetime(day.year, day.month, day.day, NIGHT_HOURS[0], tzinfo=UK).timestamp()
        end = begin + NIGHT_HOURS[1] * 3600
        if begin <= t < end:
            return begin, end
    return None


def sports(t):
    return NIGHT_SPORTS if night(t) else tuple(d.MARKETS)


def deadline(now):
    # Finish the current scan and its checkpoint before handing off.
    late = night(now)
    return min(late[1] if late else window(now)[2], now + 330 * 60)


def allowance(db, t):
    morning, start, stop = window(t)
    late = night(t)
    if not (morning <= t < stop or late):
        return 0
    used = db.execute("select count(*) from calls where at>?", (t - d.DAY,)).fetchone()[
        0
    ]
    if late:
        spent = db.execute("select count(*) from calls where at>=?", (late[0],)).fetchone()[0]
        return max(0, min(NIGHT - spent, d.KEYED_CAP - used))
    if t < start:
        early = db.execute(
            "select count(*) from calls where at>=?", (morning,)
        ).fetchone()[0]
        # Reserve the normal day. Optional early scans back off first.
        return max(0, min(EARLY - early, 4400 - used))
    return max(0, d.KEYED_CAP - used)


def cadence(cost, early, night=False):
    pace = NIGHT_HOURS[1] * 3600 / NIGHT if night else 7200 / EARLY if early else 50400 / CORE
    return max(d.MIN_INTERVAL, math.ceil(cost * pace))


def latest(db):
    return db.execute("select coalesce(max(poll),0) from runs").fetchone()[0]


def guard(db, save, t, limit, clock=time.time):
    parent = latest(db)
    late = night(t)
    stop = late[1] if late else window(t)[2]
    n = 0

    def admit(now):
        nonlocal n
        if now >= stop or n >= limit:
            raise d.Stop("window or allowance exhausted")
        # A killed runner may lose the current SQLite transaction. Persist
        # coverage for the next block before sending anything to the provider.
        if n % 40 == 0:
            try:
                save({"at": t, "parent": parent, "reserved": min(limit, n + 40)})
            except Halt as halt:
                if not halt.retry:
                    raise
                # Nothing was sent, so nothing is owed. Wait for storage, do not stop.
                # The scan runs with its output held back, so say this on the error stream.
                print("Reservation not saved (" + halt.reason + "); scan deferred.", file=sys.stderr, flush=True)
                raise d.Stop("storage busy") from None
        if clock() >= stop:
            raise d.Stop("end of day")
        n += 1

    return admit


def recover(db, marker, now):
    parent = marker["parent"]
    if latest(db) < parent:
        raise Halt("outdated checkpoint")
    if latest(db) > parent or not marker["reserved"]:
        return False
    poll = marker["at"]
    if poll <= parent:
        raise Halt("invalid reservation")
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
            raise Halt("invalid storage configuration")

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
        # Bucket and object names are public in this file. No address, key or reply text.
        what = method + " " + re.sub(r"^(object/(authenticated/)?|bucket/)", "", path)
        for wait in (*CALL_WAITS, None):
            try:
                response = requests.request(
                    method,
                    self.url + "/storage/v1/" + path,
                    headers=headers,
                    allow_redirects=False,
                    timeout=(10, 60),
                    **kwargs,
                )
            except requests.RequestException as exc:
                reason, again = "storage unreachable (" + type(exc).__name__ + ") on " + what, True
            else:
                if 200 <= response.status_code < 300:
                    return response
                reason = "storage answered " + str(response.status_code) + " on " + what
                again = response.status_code in BUSY
            if wait is None or not again:
                raise Halt(reason, retry=again)
            time.sleep(wait)

    def private(self, bucket):
        info = self.call("GET", "bucket/" + bucket).json()
        if info.get("public") is not False or info.get("id") != bucket:
            raise Halt("private storage required")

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


def betting_day(t):
    """The UK betting day holding t, 05:00 to 05:00, as (date, start, end)."""
    here = datetime.fromtimestamp(t, UK)
    day = (here - timedelta(days=here.hour < 5)).date()
    after = day + timedelta(days=1)
    start = datetime(day.year, day.month, day.day, 5, tzinfo=UK).timestamp()
    end = datetime(after.year, after.month, after.day, 5, tzinfo=UK).timestamp()
    return day.isoformat(), start, end


def save_day(db, store, day, start, end):
    def table(sql, args):
        found = db.execute(sql, args)
        return {
            "columns": [c[0] for c in found.description],
            "rows": [list(r) for r in found],
        }

    raw = json.dumps(
        {
            "version": 1,
            "day": day,
            "moves": table(
                "SELECT * FROM moves WHERE received>=? AND received<? ORDER BY received",
                (start, end),
            ),
            "chart_runs": table(
                "SELECT * FROM chart_runs WHERE end_at>=? AND start<? ORDER BY series,start",
                (start, end),
            ),
            "events": table("SELECT * FROM events WHERE kickoff>=?", (start,)),
        },
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    store.put(STATE, f"archive/{day}.bin", raw)


def archive(db, store, now):
    """Keep every odds change and chart for good, one encrypted file per betting day.

    The working store forgets after a day. The current day is saved again each
    hour, and the finished one once more next morning while all of it is still
    held. A failed save is retried on the next scan and never stops collection.
    """
    db.execute(
        "CREATE TABLE IF NOT EXISTS archive_days(day TEXT PRIMARY KEY,at REAL) WITHOUT ROWID"
    )
    today = betting_day(now)
    before = betting_day(today[1] - 1)
    saved = dict(db.execute("SELECT day,at FROM archive_days").fetchall())
    due = []
    # Nothing is collected from 05:00 until 07:00, so the day is whole until rows
    # from 07:00 start to be trimmed, 24 hours and the lookback later.
    whole = now - d.DAY - 2 * d.CONFIRM < before[1] + 2 * 3600
    if whole and saved.get(before[0], 0) < before[2]:
        due.append(before)
    if now - saved.get(today[0], 0) >= 3600:
        due.append(today)
    for day in due:
        try:
            save_day(db, store, *day)
        except Exception as exc:  # noqa: BLE001 - retried next scan; no response data in public logs
            print("Archive save failed (" + last_reason(exc) + "), will retry.", flush=True)
            return False
        with db:
            db.execute("INSERT OR REPLACE INTO archive_days VALUES(?,?)", (day[0], now))
    return bool(due)


def keep(step, what, waits=SAVE_WAITS, sleep=time.sleep):
    """Run one save. A rejected save is repeated here, before the next scan, never skipped:
    the next scan's reservation must not get ahead of the saved ledger."""
    for wait in (*waits, None):
        try:
            return step()
        except Halt as halt:
            if wait is None or not halt.retry:
                raise Halt(what + " not saved: " + halt.reason) from None
            print(f"{what} not saved ({halt.reason}); trying again in {wait}s.", flush=True)
            sleep(wait)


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
            "unpriced",
            "deferred",
            "skips",
            "baseline_counts",
            "sweeps",
            "runs",
            "observations",
            "open_baselines",
            "line_choices",
            "inferred_shifts",
            "chart_checks",
        ):
            db.execute(f"DELETE FROM {table} WHERE poll<?", (cutoff,))
        db.execute("DELETE FROM chart_runs WHERE end_at<?", (cutoff,))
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
        raise Halt("invalid checkpoint")
    if recover(db, json.loads(store.read(STATE, INTENT)), time.time()):
        checkpoint(db, store)
    return db


def chart_history(db, moves, since):
    """One timeline per exact moving selection. A series belongs to its first move index."""
    groups = {}
    for i, m in enumerate(moves):
        if m["kind"] != "price":
            continue
        line = tuple(
            m[k]
            for k in ("sport", "event", "kickoff", "book", "market", "period", "line")
        )
        groups.setdefault(line, {}).setdefault(m["side"], i)
    result = {}
    if not groups:
        return result
    # Pre-upgrade prices are immutable ticks. Only draw connections where
    # there is evidence (a detector move or consecutive valid observations).
    preceding = {}
    prev = {}
    for sport, poll in db.execute("select sport,poll from sweeps order by poll"):
        preceding[sport, poll] = prev.get(sport)
        prev[sport] = poll
    before = {}
    for m in moves:
        if m["kind"] == "price":
            before[
                m["event"],
                m["poll"],
                m["book"],
                m["market"],
                m["period"],
                m["line"],
                m["side"],
            ] = m["old"]
    receipts = {
        (r[0], r[1], r[2]): r[3]
        for r in db.execute(
            "select sport,event,poll,received from health where received>=? and state='ok'",
            (since,),
        )
    }

    def ms(t):
        return round(t * 1000)

    for line, sides in groups.items():
        series = json.dumps(
            (*line[:2], float(line[2]), *line[3:]), separators=(",", ":")
        )
        runs = db.execute(
            "select start,end_at,prices,joined from chart_runs where series=? and end_at>=? order by start",
            (series, since),
        ).fetchall()
        earliest = runs[0][0] if runs else float("inf")
        history = {side: [] for side in sides}
        prior = {}
        sport, event, _, book, market, period, handicap = line
        for row in db.execute(
            """SELECT side,received,price,poll FROM observations
           WHERE sport=? AND event=? AND kickoff=? AND book=? AND market=? AND period=? AND line=?
           AND received>=? AND received<? ORDER BY received""",
            (*line, since, earliest),
        ):
            side, t, price, poll = row
            if side not in sides:
                continue
            points = history[side]
            prev_poll = preceding.get((sport, poll))
            old = before.get((event, poll, book, market, period, handicap, side))
            pre = receipts.get((sport, event, prev_poll))
            if old and pre and (not points or ms(pre) > points[-1][2]):
                points.append([ms(pre), float(old), ms(pre), 0])
            joined = bool(
                points
                and (
                    (
                        old
                        and pre
                        and points[-1][2] == ms(pre)
                        and points[-1][1] == float(old)
                    )
                    or (
                        prior.get(side) == prev_poll
                        and prev_poll
                        and 0 < t - prev_poll <= 300
                    )
                )
            )
            points.append([ms(t), float(price), ms(t), int(joined)])
            prior[side] = poll
        for start, end, raw, joined in runs:
            prices = json.loads(raw)
            for side, points in history.items():
                if side in prices:
                    # A run may have started before the rolling window.
                    if start < since:
                        start = end
                    link = bool(
                        points
                        and joined
                        and start > earliest
                        and ms(start) > points[-1][2]
                    )
                    points.append([ms(start), float(prices[side]), ms(end), int(link)])
        for side, i in sides.items():
            if history[side]:
                result[str(i)] = history[side]
    return result


SERIES = ("sport", "event", "kickoff", "book", "market", "period", "line", "side")
ALERTED = set()


def chart_check(moves, history, poll):
    """Replay this scan's price moves against the chart record.

    A move is right when its series holds a point at the move's receipt with
    the new odds and, where the record is continuous, the old odds before it.
    Returns (checked, failed).
    """
    first = {}
    for i, m in enumerate(moves):
        if m["kind"] == "price":
            first.setdefault(tuple(m[k] for k in SERIES), i)
    checked = failed = 0
    for m in moves:
        if m["kind"] != "price" or m["poll"] != poll:
            continue
        checked += 1
        points = history.get(str(first[tuple(m[k] for k in SERIES)]), [])
        at = round(m["received"] * 1000)
        index = next((n for n, p in enumerate(points) if p[0] == at), None)
        ok = index is not None and points[index][1] == float(m["new"])
        if ok and points[index][3]:
            ok = index > 0 and points[index - 1][1] == float(m["old"])
        failed += not ok
    return checked, failed


def save_check(db, sport, poll, checked, failed):
    with db:
        db.execute(
            "INSERT OR REPLACE INTO chart_checks VALUES(?,?,?,?)",
            (poll, sport, checked, failed),
        )


def day_check(db, sport, since):
    row = db.execute(
        "SELECT coalesce(sum(checked),0),coalesce(sum(failed),0) FROM chart_checks WHERE sport=? AND poll>=?",
        (sport, since),
    ).fetchone()
    return row[0], row[1]


def telegram(text):
    token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID")
    if token and chat:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": text},
            timeout=15,
            allow_redirects=False,
        )


def warn(failed, checked, post=telegram):
    # One alert per worker. A failed alert must never stop collection.
    if ALERTED:
        return
    ALERTED.add(True)
    try:
        post(
            f"Odds Drop Desk: {failed} of {checked} moves in the last scan do not "
            "match their chart record. Charts may be wrong. Check the collector."
        )
    except Exception:  # noqa: BLE001 - the alert is best effort
        pass


def slim(move):
    """A move without the fields the desk never reads."""
    kept = {k: v for k, v in move.items() if k not in ("leaders", "books", "lag", "local_id")}
    if kept.get("uk") is None:
        kept.pop("uk", None)
    if kept.get("drop") is not None:
        kept["drop"] = round(kept["drop"], 3)
    return kept


def fitted(db, pair, now):
    """The desk file, with the moves cut to fewer hours if a busy day is too big to send.

    Collection and the archive still hold everything. Only the desk view shortens.
    """
    for item in pair.values():
        item["moves"] = [slim(m) for m in item["moves"]]
    for hours in (24, 18, 12, 8, 4):
        if hours < 24:
            for item in pair.values():
                item["moves"] = [m for m in item["moves"] if m["received"] >= now - hours * 3600]
                item["history"] = chart_history(db, item["moves"], now - hours * 3600)
        for item in pair.values():
            item["health"]["board_hours"] = hours
        raw = json.dumps(pair, separators=(",", ":"), allow_nan=False).encode()
        if len(raw) <= BOARD_LIMIT:
            if hours < 24:
                print("Busy day: desk shows the last", hours, "hours.", flush=True)
            return raw
    raise Halt("snapshot too large")


def publish(db, store, directory, verify=False):
    d.export(db, directory, 5)
    pair = {
        s: json.loads((directory / (s + ".json")).read_text(encoding="utf8"))
        for s in d.MARKETS
    }
    poll = latest(db)
    if night(poll) and pair["basketball"]["run"]:
        # The desk requires one publication run across both sports. Football
        # keeps its last real receipt in health.at while only basketball polls.
        pair["football"]["run"] = dict(pair["basketball"]["run"], scanned=False)
    if any((item["run"] or {}).get("poll") != poll for item in pair.values()):
        raise Halt("mixed export")
    wrong = seen = 0
    for sport, item in pair.items():
        item["history"] = chart_history(db, item["moves"], time.time() - d.DAY)
        checked, failed = chart_check(item["moves"], item["history"], poll)
        save_check(db, sport, poll, checked, failed)
        day = day_check(db, sport, time.time() - d.DAY)
        item["health"].update(
            chart_checked=checked,
            chart_failed=failed,
            chart_checked_day=day[0],
            chart_failed_day=day[1],
        )
        wrong += failed
        seen += checked
        # Which book moves first in consensus moves, kept for good across days.
        item["leaders"] = steam.update(db, sport, time.time())
    if wrong:
        warn(wrong, seen)
    raw = fitted(db, pair, time.time())
    store.put(DESK, BOARD, raw)
    if verify and store.read(DESK, BOARD) != raw:
        raise Halt("readback failed")


GREETED = set()


def announce(db, now):
    """Paper Bet alerts to the private ops chat, after the scan is saved.
    Nothing in here may disturb a scan: any failure is swallowed, and the log names no match."""
    try:
        import odds_drop_lab as lab  # here, not at the top: the lab reads this file

        if not GREETED:
            # Once per worker, after its first saved scan: proof that the chat can be reached before any Bet.
            GREETED.add(True)
            at = datetime.fromtimestamp(now, UK).strftime("%H:%M")
            went = lab.send_ops(
                f"Odds Drop Desk: paper alerts are on (worker scanning from {at} UK). Football: money moves in the last 100 minutes, one per match. Paper only."
            )
            print("Paper Bet alerts: start message " + ("sent." if went else "not delivered."), flush=True)
        sent = missed = 0
        for sport in d.MARKETS:
            # Football follows the money (rule v4). Basketball has not been studied and stays on rule v3.
            for text in lab.money_alerts(db, now) if sport == "football" else lab.bet_alerts(db, sport, now):
                if lab.send_ops(text):
                    sent += 1
                else:
                    missed += 1
        if sent:
            print(f"Paper Bet alerts sent: {sent}.", flush=True)
        if missed:
            print(f"Paper Bet alerts not delivered: {missed}.", flush=True)
    except Exception as exc:  # noqa: BLE001
        print("Paper Bet alert skipped (" + type(exc).__name__ + ").", flush=True)


def cycle(db, store, directory, check=False):
    now = time.time()
    _, start, stop = window(now)
    late = night(now)
    if late:
        stop = late[1]
    limit = allowance(db, now)
    early = now < start and not late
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
            d.sweep(
                db,
                None,
                lambda cost, keyed: cadence(cost, early, bool(late)),
                sports=sports(now),
            )
            # A few final scores for matches that had a consensus move, inside the same budget guard.
            steam.fetch_results(db, time.time())
    except d.Stop:
        print("Collector deferred by a guard or unavailable discovery.", flush=True)
    finally:
        db.before_request = None
        db.scan_limit = None
        archive(db, store, time.time())
        keep(lambda: checkpoint(db, store), "Checkpoint")
    keep(lambda: publish(db, store, directory, verify=check), "Desk file")
    announce(db, time.time())
    if db.execute(
        "SELECT 1 FROM calls WHERE at>=? AND code in (401,403)", (now,)
    ).fetchone():
        raise Halt("provider access rejected")
    print("Private two-sport scan saved", d.iso(latest(db)), flush=True)
    return True


def main():
    if not os.getenv("INFERSPORTS_API_KEY", "").strip():
        raise Halt("key required")
    now = time.time()
    morning, start, stop = window(now)
    late = night(now)
    if late:
        morning, start = late[0], late[0]
    elif now >= stop or now < morning - 1200:
        print("Outside UK schedule.")
        return
    os.umask(0o077)
    end = deadline(now)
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


def last_word(exc):
    return "Collector stopped safely (" + last_reason(exc) + "). Check storage, ledger and configuration."


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - keep secrets and all response data out of public logs
        sys.exit(last_word(exc))
