"""Download closing prices for past matches from Odds-API.io, a few requests at a time, into monthly files.

One file per league and month. A match is asked for once per bookmaker; a finished month is listed once. The run
stops when its own request cap is reached, when the provider's shared allowance runs low (so the live jobs keep
theirs), or when the provider refuses. Everything saved so far is kept. Prints totals only, never the key.
"""
import argparse
import gzip
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from prop_history_budget import Budget, DAILY_STOP, balance, hour_share, reservations

BASE = "https://api.odds-api.io/v3"
LEAGUES = {"epl": ["england-premier-league"], "serie-a": ["italy-serie-a"],
           "la-liga": ["spain-la-liga", "spain-laliga", "spain-la-liga-ea-sports", "spain-primera-division"],
           "bundesliga": ["germany-bundesliga"], "ligue-1": ["france-ligue-1"]}


SETTLE = timedelta(hours=36)


def parse(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return moment if moment.tzinfo else None
    except (TypeError, ValueError):
        return None


class Stop(Exception):
    """The run has to end now; the reason is the message."""


def months(start, now):
    """Month labels from the current month back to the start month."""
    year, month = now.year, now.month
    first = tuple(int(part) for part in start.split("-"))
    while (year, month) >= first:
        yield f"{year:04d}-{month:02d}"
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)


def window(label, now):
    year, month = (int(part) for part in label.split("-"))
    begin = datetime(year, month, 1, tzinfo=timezone.utc)
    end = (datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=timezone.utc) - timedelta(seconds=1))
    return begin, min(end, now), end <= now


def read(path):
    if not path.exists():
        return {"events": {}}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
        handle.write(data)


def download(get, out, leagues, books, start, now, max_requests=6, reserve=45, daily_budget=135):
    """Share one persistent UTC allowance between automatic and manual history reads."""
    now = now.astimezone(timezone.utc)
    # Leave room for the provider's pacing delay before the UTC hour changes.
    deadline = time.monotonic() + 3600 - now.minute * 60 - now.second - now.microsecond / 1e6 - 2
    wanted = [name.strip() for name in books.split(",") if name.strip()]
    report = {"requests": 0, "matches_saved": 0, "matches_unavailable": 0, "matches_listed": 0, "listings_missing": 0, "stopped": "finished", "allowance_left": None}
    stamp = lambda moment: moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    ledger_path = out / "_usage.json"
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {"days": {}, "runs": []}
    budget = Budget(now, ledger, daily_budget, reserve)
    day = budget.day
    report.update(reserved=reservations(now), history_cap=budget.cap, crosscheck_reserved=budget.crosscheck,
                  hourly_share=hour_share(now, now.hour),
                  hourly_reserve=budget.reserve, shared_cutoff=DAILY_STOP)

    def ask(path, missing_ok=False, **params):
        if time.monotonic() >= deadline:
            raise Stop("hour changed")
        reason = budget.stop()
        if reason:
            raise Stop(reason)
        if report["requests"] >= max_requests:
            raise Stop("cap")
        report["requests"] += 1
        try:
            status, body, headers = get(path, **params)
        except requests.RequestException:
            budget.record(balance({}))
            raise Stop("transport error") from None
        budget.record(balance(headers))
        if status == 404 and missing_ok:
            # The provider has nothing filed for this one match or league name; it must never block the rest.
            return None, budget.low()
        if status != 200:
            raise Stop(f"refused (HTTP {status})")
        return body, budget.low()

    try:
        for league in leagues:
            slugs = LEAGUES[league]
            for label in months(start, now):
                path = out / league / f"{label}.json.gz"
                saved = read(path)
                begin, end, closed = window(label, now)
                low = False
                # Repeatedly listing the open month could use up every hour's share.
                if not saved.get("listed") and saved.get("listed_on") != day:
                    rows, answered = [], saved.get("had_reply", False)
                    for index in range(saved.get("next_slug", 0), len(slugs)):
                        slug = slugs[index]
                        # A league name the provider does not know answers 404: try the next name, never stop the run.
                        body, low = ask("/historical/events", missing_ok=True, sport="football", league=slug,
                                        **{"from": stamp(begin), "to": stamp(end)})
                        answered = answered or body is not None
                        rows = body if isinstance(body, list) else (body or {}).get("data") or (body or {}).get("events") or []
                        if rows:
                            break
                        if index + 1 < len(slugs):
                            saved.update(next_slug=index + 1, had_reply=answered)
                            write(path, saved)
                            if low:
                                raise Stop("allowance")
                    saved.pop("next_slug", None)
                    saved.pop("had_reply", None)
                    for row in rows:
                        saved["events"].setdefault(str(row["id"]), {"id": row["id"], "date": row.get("date"), "home": row.get("home"),
                                                                    "away": row.get("away"), "books": {}, "asked": []})
                    if answered:
                        saved["listed"] = closed
                        if not closed:
                            saved["listed_on"] = day
                    else:
                        report["listings_missing"] += 1
                        saved["listed_on"] = day  # No list this time. Try again tomorrow.
                    report["matches_listed"] += len(rows)
                    write(path, saved)
                    if low:
                        raise Stop("allowance")
                changed = 0
                try:
                    for key in sorted(saved["events"], key=int):
                        event = saved["events"][key]
                        missing = [name for name in wanted if name not in event["asked"]]
                        if not missing:
                            continue
                        played = parse(event.get("date"))
                        if played and now - played < SETTLE:
                            continue   # too recent: the provider may not have filed its history yet
                        body, low = ask("/historical/odds", missing_ok=True, eventId=event["id"], bookmakers=",".join(missing))
                        if body is None:
                            event["unavailable"] = sorted(set(event.get("unavailable", [])) | set(missing))
                            report["matches_unavailable"] += 1
                        else:
                            for name, markets in ((body or {}).get("bookmakers") or {}).items():
                                event["books"][name] = markets
                            report["matches_saved"] += 1
                        event["asked"] = event["asked"] + missing
                        changed += 1
                        if low:
                            raise Stop("allowance")
                finally:
                    if changed:
                        write(path, saved)
    except Stop as reason:
        report["stopped"] = str(reason)
    finally:
        report.update(budget.last, spent_today=budget.spent, shared_used_estimate=budget.estimated(),
                      observed_other=budget.observed[now.hour])
        if report["requests"]:
            ledger["days"][day] = budget.spent
            ledger["runs"] = (ledger["runs"] + [{"at": stamp(now), "requests": report["requests"], **budget.last,
                                                 "observed_other": report["observed_other"],
                                                 "stopped": report["stopped"]}])[-400:]
            out.mkdir(parents=True, exist_ok=True)
            ledger_path.write_text(json.dumps(ledger, sort_keys=True, indent=1) + "\n")
    return report


def provider(key, pause=time.sleep):
    def get(path, **params):
        pause(1.2)
        reply = requests.get(BASE + path, params={**params, "apiKey": key}, timeout=40, allow_redirects=False)
        try:
            body = reply.json()
        except ValueError:
            body = None
        return reply.status_code, body, reply.headers
    return get


def warning_for(report):
    """A GitHub warning line when a refusal stopped the run (the ops alerts send it to Telegram), else None."""
    stopped = str(report.get("stopped") or "")
    return f"::warning::Prop price history stopped: {stopped}. Saved matches are safe." if stopped.startswith("refused") else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--books", required=True)
    parser.add_argument("--start", default="2025-12")
    parser.add_argument("--max-requests", type=int, default=6)
    parser.add_argument("--reserve", type=int, default=45)
    parser.add_argument("--daily-budget", type=int, default=135)
    parser.add_argument("--league", nargs="+", default=list(LEAGUES))
    args = parser.parse_args()
    key = (os.environ.get("ODDS_API_KEY") or os.environ.get("ODDS_API_IO_KEY") or "").strip()
    if not key:
        sys.exit("No Odds-API.io key in the environment")
    try:
        report = download(provider(key), args.out, args.league, args.books, args.start, datetime.now(timezone.utc),
                          args.max_requests, args.reserve, args.daily_budget)
    except requests.RequestException as problem:
        sys.exit(f"The download failed: {type(problem).__name__}")
    held = sum(len(read(path)["events"]) for path in args.out.glob("*/*.json.gz"))
    priced = sum(1 for path in args.out.glob("*/*.json.gz") for event in read(path)["events"].values() if event["books"])
    print(json.dumps({**report, "matches_held": held, "matches_with_prices": priced}))
    if warning_for(report):
        print(warning_for(report))


if __name__ == "__main__":
    main()
