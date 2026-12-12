"""One-off counts only. No archive access."""
import json
import logging
from datetime import datetime, timedelta, timezone
import football_book_prices as fb

FIVE = {1: "epl", 3: "laliga", 4: "serie_a", 5: "bundesliga", 6: "ligue_1"}


def event(r):
    e = r.get("event")
    return r.get("event_id") or (e.get("id") if isinstance(e, dict) else e)


def events(rows):
    return {event(r) for r in rows if event(r) is not None}


def counts(rows):
    return dict(rows=len(rows), events=len(events(rows)))


def selections(rows):
    return {(event(r), fb.book(r), str(r.get("market")), str(r.get("line")),
             str(r.get("outcome"))) for r in rows}


def compare(get, since, end):
    out, five, base = {}, [], []
    raw_base, raw_five = [], []
    for league, label in [(None, "unfiltered"), *FIVE.items()]:
        failed, raw, stats = [], [], dict(full_pages=0, next_pages=0, next_cursor=0, more=0)

        def read(path, params):
            status, body = get(path, params)
            rows = body.get("results") or []
            raw.extend(rows)
            stats["full_pages"] += len(rows) == 200
            stats["next_pages"] += bool(body.get("next"))
            stats["next_cursor"] += bool(body.get("next_cursor"))
            stats["more"] += bool(body.get("has_more"))
            if isinstance(body.get("count"), int):
                stats["count_sum"] = stats.get("count_sum", 0) + body["count"]
            return status, body

        rows, calls = fb.sweep(read, (league,), since=since, failed=failed)
        kept = [r for r in rows if not r.get("updated_at") or
                datetime.fromisoformat(since) < datetime.fromisoformat(r["updated_at"]) <= datetime.fromisoformat(end)]
        out[label] = dict(**counts(kept), calls=calls, failed=len(failed), raw=counts(raw),
                          excluded_books=len(raw)-len(rows), excluded_late=len(rows)-len(kept),
                          missing_time=sum(not r.get("updated_at") for r in rows), **stats)
        (raw_base if league is None else raw_five).extend(raw)
        (base if league is None else five).extend(kept)
    out["five"] = counts(five)
    out["missing_events"] = len(events(five) - events(base))
    seen = events(base)
    out["missing_rows"] = sum(event(r) not in seen for r in five)
    out["missing_selections"] = len(selections(five) - selections(base))
    out["missing_raw_events"] = len(events(raw_five) - events(raw_base))
    return out


def main():
    logging.disable(logging.CRITICAL)
    get = fb.client()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    result = compare(get, "2026-12-12T14:08:44Z", now.isoformat())
    print("Coverage counts", json.dumps(result), flush=True)
    status, body = get("/api/v2/leagues/", {"limit": 200})
    items = body.get("results") or [] if isinstance(body, dict) else body
    ids = {r.get("id") for r in items}
    print("League counts", json.dumps(dict(ok=int(status == 200), rows=len(items),
          ids=len(ids - {None}), five=len(set(FIVE) & ids), total=body.get("count") if
          isinstance(body, dict) and isinstance(body.get("count"), int) else 0,
          next_pages=int(isinstance(body, dict) and bool(body.get("next"))),
          cursors=int(isinstance(body, dict) and bool(fb.cursor_of(body.get("next")))))))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print("Probe failures 1")
        raise SystemExit(1) from None
