"""Prop-history policy and one-time carry-in for the shared provider ledger."""
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

DAILY_LIMIT = 500
DAILY_STOP = DAILY_LIMIT * 80 // 100
CROSSCHECK_DAY = "2026-12-13"
CROSSCHECK_CAP = 5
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
# The free key drops to 100 a day. History then uses only what is left after the last live read of the day.
SMALL_FROM = datetime(2027, 1, 5, tzinfo=timezone.utc)
SMALL_STOP = 95
SMALL_RESERVE = 5
SMALL_SHARES = {22: 6, 23: 6}


def reservations(now):
    return {job: 0 if job == "tennis_props" and now < TENNIS_RESUMES else sum(slots.values())
            for job, slots in SLOTS.items()}


def history_limit(now):
    if now >= SMALL_FROM:
        return sum(SMALL_SHARES.values())
    return max(0, DAILY_LIMIT - sum(reservations(now).values()))


def hour_floor(now):
    # Retain the previous floor even when the three priority jobs require less.
    return max(45, 5 + 15 + (27 if now >= TENNIS_RESUMES else 0))


def hour_share(now, hour):
    """Release just this hour's share. Missed hours never accumulate."""
    if now >= SMALL_FROM:
        return SMALL_SHARES.get(hour, 0)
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


def daily_stop(now):
    return SMALL_STOP if now >= SMALL_FROM else DAILY_STOP


def reserve_for(now, configured):
    if now >= SMALL_FROM:
        return SMALL_RESERVE
    return max(hour_floor(now), configured, scheduled(now, now.hour))


def crosscheck_starts(now):
    path = os.environ.get("HISTORY_RESERVATIONS")
    if now.date().isoformat() == CROSSCHECK_DAY and path:
        return json.loads(Path(path).read_text(encoding="utf-8"))["earlier"]
    return []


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
    if snapshot.get("used", 0) >= daily_stop(now):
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

def scheduled_through(now):
    return sum(scheduled(now, hour) for hour in range(now.hour + 1))


def apply_crosscheck_reservations(budget, starts):
    """Book each earlier manual dispatch at its full cap without modifying the archive ledger."""
    for value in starts:
        at = moment(value)
        if not at:
            raise ValueError("Invalid reservation time")
        if at.date() == budget.now.date() and budget.day == CROSSCHECK_DAY:
            budget.crosscheck += CROSSCHECK_CAP
            budget.own[at.hour] += CROSSCHECK_CAP
            if at.hour == budget.hour:
                # There is no new balance in the archive after a read-only check.
                budget.hold = "cross-check window"


class Budget:
    def __init__(self, now, ledger, daily_budget, reserve):
        self.now = now.astimezone(timezone.utc)
        self.day = self.now.date().isoformat()
        self.hour = self.now.hour
        self.cap = min(history_limit(self.now), daily_budget)
        self.reserve = reserve_for(self.now, reserve)
        self.spent = int(ledger["days"].get(self.day, 0))
        self.own = Counter()
        self.observed = Counter()
        self.crosscheck = 0
        self.hold = None
        apply_crosscheck_reservations(self, crosscheck_starts(self.now))
        self.last = balance({})
        for run in ledger["runs"]:
            at = moment(run["at"])
            if not at:
                continue
            until = moment(run.get("reset_at"))
            if until and until > self.now and run.get("allowance_left") is not None:
                if run["allowance_left"] <= self.reserve:
                    self.hold = "allowance"
            if at.date() != self.now.date():
                continue
            self.own[at.hour] += run["requests"]
            observed = run.get("observed_other", 0)
            if run.get("hourly_limit") is not None and run.get("allowance_left") is not None:
                observed = max(observed, run["hourly_limit"] - run["allowance_left"] - self.own[at.hour])
            self.observed[at.hour] = max(self.observed[at.hour], observed)
            if run.get("stopped") == "refused (HTTP 429)":
                self.hold = "refused earlier today"
            if at.hour == self.hour:
                self.last = {key: run.get(key) for key in self.last}
                if self.low():
                    self.hold = "allowance"

    def low(self):
        left = self.last["allowance_left"]
        return left is None or left <= self.reserve

    def record(self, fields):
        self.last = fields
        self.spent += 1
        self.own[self.hour] += 1
        limit, left = fields["hourly_limit"], fields["allowance_left"]
        if limit is not None and left is not None:
            # Compare the observed non-history spend with the schedule, never add both.
            used = limit - left - self.own[self.hour]
            self.observed[self.hour] = max(self.observed[self.hour], used)

    def estimated(self):
        # Headers describe an hourly window, not a shared daily balance.
        excess = sum(max(0, used - scheduled(self.now, hour)) for hour, used in self.observed.items())
        return self.spent + self.crosscheck + scheduled_through(self.now) + excess

    def stop(self):
        if self.spent + self.crosscheck >= self.cap:
            return "daily budget"
        if self.estimated() >= daily_stop(self.now):
            return "daily cutoff"
        if self.hold:
            return self.hold
        if self.own[self.hour] >= hour_share(self.now, self.hour):
            return "hourly pacing"
        return None
