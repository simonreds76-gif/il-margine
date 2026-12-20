"""One sharp event-list probe per tick. Persist transitions before notifying ops."""
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

import requests

from sharp_quotes_logger import BASE, iso, quotes_by_event, stamp, upcoming

UK = ZoneInfo("Europe/London")
TEST_DAY = date(2026, 12, 13)
TEST_WARNING = "Simone, the sharp feed is unavailable. Skip the 11:55 UK test on 13 Dec if still down."
SUMMARY_CRON = "55 23 * * *"


def utcnow():
    return datetime.now(timezone.utc)


def timestamps(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == "as_of":
                when = stamp(value)
                if when and when.tzinfo:
                    yield when
            elif isinstance(value, (list, dict)):
                yield from timestamps(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from timestamps(item)


def price_age(key, events, now):
    """Age of the newest Crown or SBObet price across the next five matches in eight hours, or why there is none."""
    nxt = upcoming(events, now)[:5]
    if not nxt:
        return None, "no_match"
    try:
        response = requests.post(BASE + "/v1/odds/batch", headers={"Authorization": "Bearer " + key},
                                 json={"event_ids": [e["id"] for e in nxt], "bookmakers": "crown,sbobet"},
                                 timeout=20, allow_redirects=False)
        if response.status_code != 200:
            return None, f"{response.status_code // 100}xx"
        by_event = quotes_by_event(response.json())
        quotes = [q for e in nxt for q in by_event.get(e["id"]) or []]
        newest = max(timestamps(quotes), default=None)
    except requests.Timeout:
        return None, "timeout"
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        return None, "invalid_response"
    if not quotes:
        return None, "no_quotes"
    if newest is None:
        return None, "no_as_of"
    return round((now - newest).total_seconds()), None


def probe(key):
    # Same request as the logger's discovery, but never follow a cursor or redirect.
    status = error = count = newest = None
    params = {"sport": "football", "date": str(utcnow().date()), "limit": 100}
    start = time.monotonic()
    try:
        response = requests.get(BASE + "/v1/events", params=params,
                                headers={"Authorization": "Bearer " + key},
                                timeout=20, allow_redirects=False)
        status = response.status_code
        if status != 200:
            error = f"{status // 100}xx"
        else:
            body = response.json()
            events = body.get("data") if isinstance(body, dict) else None
            if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
                raise ValueError
            newest = max(timestamps(body), default=None)
            count = len(events)
    except requests.Timeout:
        error = "timeout"
    except ValueError:
        error = "invalid_response"
    except requests.RequestException:
        error = "connect"
    elapsed = round((time.monotonic() - start) * 1000)
    now = utcnow()
    # The event list has no price times: one extra request reads the next match's Pinnacle prices.
    age, why = price_age(key, events, now) if count is not None else (None, None)
    return {"checked_at": iso(now), "http_status": status, "error": error,
            "response_ms": elapsed, "event_count": count,
            "newest_as_of_age_s": round((now - newest).total_seconds()) if newest else None,
            "price_age_s": age, "price_error": why}


def duration(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m {seconds}s"


def warning_window(now):
    local = now.astimezone(UK)
    return local.date() == TEST_DAY and local.hour == 11 and 30 <= local.minute < 55


def transition(state, row):
    now = stamp(row["checked_at"])
    failed = bool(row["error"])
    streak = state.get("streak", 0)
    since = state.get("outage_since")
    notices = []
    if failed:
        since = since or row["checked_at"]
        if streak == 2:
            notices.append(f"Sharp feed DOWN. Three consecutive failures since {since} ({row['error']}).")
        if warning_window(now) and not state.get("warned"):
            notices.append(TEST_WARNING)
            state["warned"] = True
            state["advised"] = True
    elif streak >= 3 or state.get("advised"):
        elapsed = (now - stamp(since)).total_seconds()
        notices.append(f"Sharp feed RECOVERED at {iso(now)}. Observed downtime {duration(elapsed)}.")
        state["advised"] = False

    # The recovery sample also carries the start for outages crossing UK midnight.
    row["outage_since"] = since
    state["outage_since"] = since if failed else None
    state["streak"] = streak + 1 if failed else 0
    if notices:
        state["pending"].append(" ".join(notices))


def summary(root, day):
    start = datetime(day.year, day.month, day.day, tzinfo=UK)
    end = start.replace(hour=23, minute=55).astimezone(timezone.utc)
    start = start.astimezone(timezone.utc)
    rows = []
    for utc_day in sorted({start.date(), end.date()}):
        path = root / f"{utc_day}.jsonl"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if start <= stamp(row["checked_at"]) < end:
                    rows.append(row)

    # Each failure sequence counts once, even if shorter than the alert threshold.
    outages = {}
    for row in rows:
        if row.get("outage_since"):
            since = max(start, stamp(row["outage_since"]))
            until = end if row["error"] else stamp(row["checked_at"])
            outages[since] = (until - since).total_seconds()

    def typical(field, unit):
        values = [r[field] for r in rows if r.get(field) is not None]
        return f"{median(values):g} {unit}" if values else "n/a"

    good = sum(not r["error"] for r in rows)
    uptime = f"{good / len(rows):.1%}" if rows else "n/a"
    longest = duration(max(outages.values(), default=0))
    return (f"Sharp feed {day} to 23:55 UK. Uptime {uptime} ({good}/{len(rows)} checks), "
            f"{len(outages)} outages, longest {longest}. Median response {typical('response_ms', 'ms')}, "
            f"median as_of age {typical('newest_as_of_age_s', 's')}, "
            f"median Crown/SBO price age {typical('price_age_s', 's')} "
            f"({sum(r.get('price_age_s') is not None for r in rows)}/{len(rows)} checks).")


def save(root, state):
    (root / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def prepare(root, key, run_id, summary_only):
    root.mkdir(parents=True, exist_ok=True)
    path = root / "state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"pending": []}
    if state.get("run_id") == run_id:
        return
    local = utcnow().astimezone(UK)
    day = local.date()
    if (local.hour, local.minute) < (23, 55):
        day -= timedelta(days=1)
    # Catch a delayed or missed summary on the next tick, including after midnight.
    if (path.exists() or summary_only) and state.get("last_summary") != str(day):
        state["pending"].append(summary(root, day))
    state["last_summary"] = str(day)
    if not summary_only:
        if not key:
            raise SystemExit("Missing sharp feed credential.")
        row = probe(key)
        transition(state, row)
        with (root / (row["checked_at"][:10] + ".jsonl")).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    state["run_id"] = run_id
    save(root, state)


def notify(root, bot, chat):
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    while state["pending"]:
        message = state["pending"][0]
        if not warning_window(utcnow()) or not state.get("advised"):
            message = message.removesuffix(TEST_WARNING).rstrip()
        if not message:
            state["pending"].pop(0)
            save(root, state)
            continue
        if not bot or not chat:
            return False
        try:
            response = requests.post(f"https://api.telegram.org/bot{bot}/sendMessage",
                                     data={"chat_id": chat, "text": message,
                                           "disable_web_page_preview": "true"},
                                     timeout=15, allow_redirects=False)
            if response.status_code != 200 or response.json().get("ok") is not True:
                return False
        except (requests.RequestException, ValueError, AttributeError):
            return False  # Never log exceptions containing the bot URL.
        state["pending"].pop(0)
        save(root, state)
    return True


if __name__ == "__main__":
    command, folder = sys.argv[1:]
    if command == "prepare":
        prepare(Path(folder), os.getenv("INFERSPORTS_API_KEY", "").strip(),
                os.environ["GITHUB_RUN_ID"], os.environ["SCHEDULE"] == SUMMARY_CRON)
    elif command == "notify":
        if not notify(Path(folder), os.getenv("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip(),
                      os.getenv("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()):
            sys.exit("Ops notification undelivered. Kept in the private queue.")
    else:
        sys.exit("Unknown monitor command.")
