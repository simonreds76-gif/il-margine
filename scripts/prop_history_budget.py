"""Prop-history policy and one-time carry-in for the shared provider ledger."""
import json
from collections import Counter
from datetime import datetime, timezone

DAILY_LIMIT = 500
DAILY_STOP = DAILY_LIMIT * 80 // 100
# One extra request per goalkeeper capture. Prices run on :10, not the lineup-only :40.
# Tennis includes the fallback and two batches of up to 13 multi-event calls per slot.
CAPTURES = (8, *range(9, 22, 2))
SLOTS = {
    "gk_saves": {hour: 4 + 1 for hour in CAPTURES},
    "goalscorer_hot": {hour: 5 * 3 for hour in range(10, 23)},
    "tennis_props": {hour: 1 + 2 * 13 for hour in (8, 11, 15)},
    # Morning refresh, foul probe, daily Team Shots discovery and seven close scans.
    "other_scheduled": {6: 15, 7: 2, 8: 50, **{hour: 9 for hour in CAPTURES[1:]}},
}
TENNIS_RESUMES = datetime(2027, 1, 1, tzinfo=timezone.utc)


def reservations(now):
    return {job: 0 if job == "tennis_props" and now < TENNIS_RESUMES else sum(slots.values())
            for job, slots in SLOTS.items()}


def history_limit(now):
    return max(0, DAILY_LIMIT - sum(reservations(now).values()))


def hour_floor(now):
    # Retain the previous floor even when the three priority jobs require less.
    return max(45, 5 + 15 + (27 if now >= TENNIS_RESUMES else 0))


def hour_share(now, hour):
    """Release just this hour's share. Missed hours never accumulate."""
    cap = history_limit(now)
    return cap * (hour + 1) // 24 - cap * hour // 24


def scheduled(now, hour):
    return sum(slots.get(hour, 0) for job, slots in SLOTS.items()
               if job != "tennis_props" or now >= TENNIS_RESUMES)


def moment(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, OverflowError):
        return None


def balance(headers):
    """Whitelist only validated numeric counters and an ISO timestamp."""
    fields = {key.lower(): value for key, value in headers.items() if key.lower().startswith("x-ratelimit-")}

    def number(name):
        value = str(fields.get("x-ratelimit-" + name, "")).strip()
        return int(value) if value.isascii() and value.isdigit() and len(value) < 10 else None

    reset = moment(fields.get("x-ratelimit-reset"))
    return {"hourly_limit": number("limit"), "allowance_left": number("remaining"),
            "reset_at": reset.strftime("%Y-%m-%dT%H:%M:%SZ") if reset else None}


def reserve_for(now, configured):
    return max(hour_floor(now), configured, scheduled(now, now.hour))


def legacy_usage(out, now):
    """Read the retired archive ledger for this UTC day without updating it."""
    path = out / "_usage.json"
    if not path.exists():
        return None
    ledger = json.loads(path.read_text(encoding="utf-8"))
    day = now.date().isoformat()
    used = ledger["days"].get(day, 0)
    if not used:
        return None
    hours, recent, latest, rate_limited = Counter(), [], None, False
    for run in ledger["runs"]:
        at = moment(run.get("at"))
        if not at or at.date() != now.date():
            continue
        count = run["requests"]
        hours[at.strftime("%H")] += count
        recent.extend([[int(at.timestamp()), "research"]] * count)
        fields = {key: run.get(key) for key in balance({})}
        latest = {"at": at.isoformat(), **fields}
        rate_limited |= run.get("stopped") == "refused (HTTP 429)"
    return dict(used=used, hours=dict(hours), recent=recent, balance=latest, rate_limited=rate_limited)


def history_stop(now, snapshot, daily_budget, reserve, previous_day=None):
    """Apply history pacing and provider headroom to the shared UTC ledger."""
    history = snapshot.get("history", {})
    if history.get("used", 0) >= min(history_limit(now), daily_budget):
        return "prop history daily budget"
    if snapshot.get("used", 0) >= DAILY_STOP:
        return "prop history daily cutoff"
    if history.get("rate_limited"):
        return "prop history refused earlier today"
    last = history.get("balance") or (previous_day or {}).get("balance") or {}
    at = moment(last.get("at"))
    until = moment(last.get("reset_at"))
    applies = until > now if until else at and at.strftime("%Y-%m-%dT%H") == now.strftime("%Y-%m-%dT%H")
    left = last.get("allowance_left")
    if applies and (left is None or left <= reserve_for(now, reserve)):
        return "prop history allowance"
    if history.get("hours", {}).get(now.strftime("%H"), 0) >= hour_share(now, now.hour):
        return "prop history hourly pacing"
    return None
