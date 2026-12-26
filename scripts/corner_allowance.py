"""Conservative upper bound using private receipts and all 96 Desk slots."""
from datetime import timedelta
import gzip
import json

DAILY_CAP = 5000
RESERVE = 500
# The free plan allows 100 calls a day in all: the Desk's 96 slots and these four.
DESK = 96
CORNER_CAP = 4
STOP = {"http_401", "http_403", "http_429"}


def spare(root, at, reservation=None, *, review=False):
    from private_corner_prices import parse, verified

    day = str(at.date())
    health = root / "analysis/sharp-feed-health" / (day + ".jsonl")
    latest = None
    probes = reported = 0
    # The monitor uses another account. Count both its possible reads anyway.
    with health.open(encoding="utf-8") as source:
        for raw in source:
            row = json.loads(raw)
            checked = parse(row["checked_at"])
            if not checked or str(checked.date()) != day or checked > at:
                raise ValueError("Invalid health time")
            latest = max(checked, latest or checked)
            probes += 2
            if "daily_used" in row:
                used = row["daily_used"]
                if type(used) is not int or used < 0:
                    raise ValueError("Invalid daily usage")
                reported = max(reported, used)
    if not latest or at-latest > timedelta(minutes=30):
        raise ValueError("No fresh health records")
    # Readings only happen while the UTC and UK dates agree (corner_times.py).
    folder = root / "prices/football-corners" / day
    pending = {p.stem for p in (folder/"attempts").glob("*.json")}
    corners, left = 0, None
    blocked = False
    refused = []
    reviewed = False
    for receipt in sorted(folder.glob("*.json.gz")):
        if not verified(receipt):
            raise ValueError("Invalid receipt")
        info = json.loads(gzip.decompress(receipt.read_bytes()))
        pending.discard(info.get("window"))
        reviewed |= "review_of" in info
        sharp = info["sharp"]
        if sharp["attempted"]:
            corners += 1
            if sharp.get("status") in STOP:
                blocked = True
                if (sharp["status"] == "http_403" and info.get("lines") == []
                        and info.get("private_status") in ("no_recent_pair", "invalid_archive")
                        and any(r.get("status") == "no_pairs" for r in info.get("direct", []))
                        and str(info.get("window", "")).startswith(day + "-")):
                    refused.append(info["window"])
                else:
                    reviewed = True  # no manual exception for a different stop
            if left is not None:
                left -= 1
            if sharp.get("remaining") is not None:
                left = sharp["remaining"] if left is None else min(left, sharp["remaining"])
    # A crashed run might already have consumed a call or received a stop code.
    if reservation is not None:
        if reservation not in pending:
            raise ValueError("Missing reservation")
        pending.remove(reservation)
    capacity = DAILY_CAP - max(reported, probes) - corners
    if left is not None:
        capacity = min(capacity, left)
    # Protect every Desk slot and charge all health reads against a previously
    # reported remaining figure as well. Never finish exactly on the reserve.
    if left is not None:
        capacity = min(capacity, left - probes)
    spare_calls = max(0, min(CORNER_CAP-corners, capacity-RESERVE-DESK-1))
    if review:
        # Only the separately confirmed manual request can use the prior
        # refusal. Ordinary windows still see the original stop all day.
        blocked = reviewed or len(refused) != 1
        spare_calls = min(1, spare_calls)
    reason = ("blocked_today" if blocked else "unfinished_attempt" if pending
              else "limit" if not spare_calls else "allowed")
    return dict(health_upper=probes, reported=reported, desk=DESK, corners=corners,
                remaining_bound=left, reserve=RESERVE, cap=DAILY_CAP, reason=reason,
                review_of=refused[0] if review and not blocked else None,
                spare=spare_calls if reason=="allowed" else 0)
