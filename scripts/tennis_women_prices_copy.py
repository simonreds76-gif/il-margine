"""Copy the women's odds from the private 15-minute tennis captures into the private archive, one file a day.

For the WTA and WTA 125 research models: match odds, games handicap and total games, with the time each price was seen.
Reads finished UTC days only. A day already copied is skipped, a missed day is caught up on the next run.
Makes no provider call and changes nothing in the captures.

YYYY-MM-DD.csv.gz: one row per unchanged price. first_seen_utc and last_seen_utc are capture times. A row ends when the
price, stake limit or start time changes, when the line is missing from a capture, or when captures are over 40 minutes
apart. player_1 and player_2 are in alphabetical order. line is player_1's handicap, or the total (price_1 = over).
start_in_doubt = 1 means the capture had put the match on hold because its start time was not certain.
YYYY-MM-DD.json: capture times and counts. The logs show counts only.
"""
import csv
import gzip
import io
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

FIRST_DAY = date(2026, 11, 19)
TOURS = ("WTA", "WTA 125")
BUCKET = "tennis-price-moves-private"
MARKETS = {"spreads": "games_handicap", "totals": "total_games"}
MAX_GAP = timedelta(minutes=40)
STATE = ["tour", "league", "event_id", "fixture", "start_utc", "player_1", "player_2", "market", "line",
         "price_1", "price_2", "max_stake", "currency", "start_in_doubt"]
FIELDS = STATE + ["first_seen_utc", "last_seen_utc", "snapshots"]


def quotes(snapshot):
    """Every women's price in one capture, as a tuple in STATE order."""
    held = set(snapshot.get("held_fixtures") or [])
    for row in snapshot["events"].values():
        if row["tour"] not in TOURS:
            continue
        one, two = sorted((row["home"], row["away"]))
        odds = [row["home_price"], row["away_price"]]
        if one != row["home"]:
            odds.reverse()
        base = (row["tour"], row["league"], row["id"], row["fixture"], row["start"], one, two)
        doubt = int(row["fixture"] in held)
        yield (*base, "match_odds", "", *odds, *limit(row), doubt)
        for contract in (row.get("contracts") or {}).values():
            yield (*base, MARKETS[contract["market"]], contract["line"], *contract["prices"], *limit(contract), doubt)


def limit(item):
    cap = item.get("reported_market_max") or {}
    return cap.get("amount", ""), cap.get("currency", "")


def price_rows(snapshots):
    done, live, before = [], {}, None
    for snapshot in sorted(snapshots, key=lambda s: datetime.fromisoformat(s["observed"])):
        seen, now = snapshot["observed"], datetime.fromisoformat(snapshot["observed"])
        joined = before is not None and now - before <= MAX_GAP
        current = {}
        for state in quotes(snapshot):
            row = live.get(state) if joined else None
            if row is None:
                row = dict(zip(STATE, state), first_seen_utc=seen, snapshots=0)
                done.append(row)
            row["last_seen_utc"] = seen
            row["snapshots"] += 1
            current[state] = row
        live, before = current, now
    return sorted(done, key=lambda r: (r["tour"], r["start_utc"], r["event_id"], r["market"], str(r["line"]), r["first_seen_utc"]))


def read_day(store, day):
    folder = f"snapshots/{day:%Y/%m/%d}/"
    response = store.request("POST", "/object/list/" + BUCKET, json={
        "prefix": folder, "limit": 200, "sortBy": {"column": "name", "order": "asc"}})
    store.require(response)
    names = [r["name"] for r in response.json() if re.fullmatch(r"\d{4}\.json", r["name"])]
    with ThreadPoolExecutor(6) as pool:
        snapshots = list(pool.map(lambda name: store.get(folder + name), names))
    if any(s is None for s in snapshots):
        raise ValueError("A listed capture could not be read")
    return snapshots


def save_day(folder, day, snapshots):
    rows = price_rows(snapshots)
    matches = {tour: len({r["fixture"] for r in rows if r["tour"] == tour}) for tour in TOURS}
    if rows:
        text = io.StringIO(newline="")
        writer = csv.DictWriter(text, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        (folder / f"{day}.csv.gz").write_bytes(gzip.compress(text.getvalue().encode("utf-8"), mtime=0))
    markets = {m: sum(r["market"] == m for r in rows) for m in ("match_odds", *MARKETS.values())}
    # The receipt goes last: without it the day is read again.
    (folder / f"{day}.json").write_text(json.dumps({
        "day": str(day), "snapshots": len(snapshots), "matches": matches, "rows": len(rows), "rows_by_market": markets,
        "captured_utc": sorted(s["observed"] for s in snapshots)}, indent=1) + "\n", encoding="utf-8")
    print(f"{day}: {len(snapshots)} captures, WTA {matches['WTA']} and WTA 125 {matches['WTA 125']} matches, rows {markets}")


def run(store, folder, now):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    failed, day = 0, FIRST_DAY
    while day < now.astimezone(timezone.utc).date():
        if not (folder / f"{day}.json").exists():
            try:
                snapshots = read_day(store, day)
                if snapshots:
                    save_day(folder, day, snapshots)
                else:
                    print(f"::warning::{day}: no captures found, will look again next run")
            except Exception as exc:  # one bad day must not lose the others
                failed = 1
                print(f"::error::{day}: not copied ({type(exc).__name__}), will be tried again next run")
        day += timedelta(days=1)
    return failed


if __name__ == "__main__":
    from tennis_sharp_feed import Store
    sys.exit(run(Store(), sys.argv[1], datetime.now(timezone.utc)))
