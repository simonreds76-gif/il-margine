"""Backup clock for jobs that GitHub's own timer drops.

A job hung off the 15-minute tennis clock asks: has one of my UK slots passed, within
the grace window, with nothing done since? If so it runs; otherwise it stops at once,
with no provider calls. Slots are UK wall-clock times, so summer time is handled.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo('Europe/London')


def _slot_times(day, slots):
    out = []
    for slot in slots:
        hour, minute = (int(x) for x in str(slot).split(':'))
        if not (0 <= hour < 24 and 0 <= minute < 60):
            raise ValueError(f'Bad slot {slot!r}')
        out.append(datetime(day.year, day.month, day.day, hour, minute, tzinfo=UK).astimezone(timezone.utc))
    return out


def due_slot(now, slots, done, *, grace_hours):
    """Return the latest passed slot (UTC) within grace that nothing in `done` covers, else None."""
    now = now.astimezone(timezone.utc)
    today = now.astimezone(UK).date()
    candidates = []
    for day in (today - timedelta(days=1), today):
        candidates += [t for t in _slot_times(day, slots) if t <= now]
    if not candidates:
        return None
    slot = max(candidates)
    if now - slot > timedelta(hours=grace_hours):
        return None
    if any(d is not None and d.astimezone(timezone.utc) >= slot for d in done):
        return None
    return slot
