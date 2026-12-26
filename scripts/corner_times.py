"""When to use the day's four corners and cards readings: just before the kick-offs that matter most.

The job asks every 15 minutes. It takes the kick-offs known from earlier readings, places the calls still left where
they catch the most matches shortly before they start, and reads now only if now is one of those places. A reading 8 to
30 minutes before kick-off counts in full. One around the line-ups, 45 to 80 minutes before, counts a quarter on top,
so a very full kick-off time gets both. Calls with nothing left to catch stay unused.
"""
import gzip
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

READS = 4
STEP = 15
FIRST, LAST = 8 * 60, 22 * 60  # UK minutes from midnight
QUIET = 12 * 60  # with no known match ahead, one reading at midday finds the next days' odds


def lead(minutes):
    return 1.0 if 8 <= minutes <= 30 else 0.8 if 30 < minutes <= 45 else 0.6 if 5 <= minutes < 8 else 0.0


def value(kickoffs, reads):
    """kickoffs: {time: number of markets}."""
    total = 0.0
    for start, markets in kickoffs.items():
        gaps = [(start - r).total_seconds() / 60 for r in reads]
        total += markets * (max(map(lead, gaps), default=0) + 0.25 * any(45 < g <= 80 for g in gaps))
    return total


def places(now, end, kickoffs, done, left):
    """The best times for the calls left, one after another, each where it adds most."""
    grid = [now + timedelta(minutes=STEP * i) for i in range(int((end - now).total_seconds() // 60 // STEP) + 1)]
    chosen = []
    for _ in range(left):
        held = value(kickoffs, done + chosen)
        gain, when = max(((value(kickoffs, done + chosen + [t]) - held, t) for t in grid), key=lambda x: (x[0], -x[1].timestamp()))
        if gain <= 0:
            break
        chosen.append(when)
    return sorted(chosen)


def known(folder, now):
    """({kick-off: markets} today, times of today's receipts) from the last days' private receipts."""
    starts, done = {}, []
    for back in range(5, -1, -1):
        day = str((now - timedelta(days=back)).date())
        for path in sorted((folder / day).glob("*.json.gz")):
            data = json.loads(gzip.decompress(path.read_bytes()))
            if back == 0:
                done.append(datetime.fromisoformat(data["observed_at"].replace("Z", "+00:00")))
            for row in data.get("lines", []) + data.get("all_corners", []) + data.get("cards", []):
                if row.get("parent_id"):
                    # The latest reading wins, so a moved kick-off is followed.
                    starts[row["parent_id"], row.get("market")] = datetime.fromisoformat(row["kickoff"].replace("Z", "+00:00"))
    counted = {}
    for start in starts.values():
        if start.date() == now.date():
            counted[start] = counted.get(start, 0) + 1
    return counted, done


def due(folder, now):
    local = now.astimezone(ZoneInfo("Europe/London"))
    minute = local.hour * 60 + local.minute
    if not FIRST <= minute < LAST or local.date() != now.astimezone(timezone.utc).date():
        return False
    kickoffs, done = known(folder, now)
    left = READS - len(done)
    if left <= 0:
        return False
    if not kickoffs:
        return not done and minute >= QUIET
    return now in places(now, now + timedelta(minutes=LAST - minute), kickoffs, done, left)
