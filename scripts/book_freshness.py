import json
import logging
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
import football_book_prices as fb

LEAGUES = (1, 3, 4, 5, 6)
DAY = "2026-12-12"
ODDS = "/api/v2/odds/"


class Incomplete(Exception):
    pass


def utc():
    return datetime.now(timezone.utc)


def emit(label, **counts):
    print(label, json.dumps(counts), flush=True)


def continuation(nxt):
    if not nxt:
        return {}
    if isinstance(nxt, int) or str(nxt).isdigit():
        return {"page": str(nxt)}
    query = parse_qs(urlsplit(str(nxt)).query)
    values = {k: query[k][0] for k in ("page", "offset", "cursor") if query.get(k)}
    if not values:
        raise Incomplete()
    return values


def read(get, path, params):
    seen, extra, rows = set(), {}, []
    for _ in range(100):
        key = tuple(sorted(extra.items()))
        if key in seen:
            raise Incomplete()
        seen.add(key)
        status, body = get(path, {**params, **extra})
        if status != 200:
            raise Incomplete()
        rows.extend(body["results"])
        extra = continuation(body.get("next"))
        if not extra:
            return rows
    raise Incomplete()


def pick(games):
    first, rest = {}, []
    for _, league, event in sorted(set(games)):
        if league not in first:
            first[league] = event
        else:
            rest.append(event)
    return list(dict.fromkeys([*first.values(), *rest]))


def discover(get):
    games = []
    for league in LEAGUES:
        fixtures = read(get, "/api/v2/events/", dict(league_id=league, date_from=DAY, date_to=DAY, limit=200))
        for r in fixtures:
            kick = datetime.fromisoformat(r["event_date"])
            if kick.date().isoformat() == DAY and kick > utc() + timedelta(minutes=45):
                games.append((kick, league, r["id"]))
    emit("Diagnostic counts", games=len(games), leagues=len({g[1] for g in games}))
    return pick(games)


def main():
    get = fb.client()
    games = discover(get)
    for params in (dict(event_id=games[0]), dict(event_id=games[0], market="1x2"),
                   dict(market="1x2", updated_after="2026-12-12T14:08:44Z")):
        status, data = get(ODDS, dict(is_live="false", limit=200, **params))
        rows = data.get("results", [])
        nxt = data.get("next")
        keys = parse_qs(urlsplit(str(nxt)).query)
        emit("Page counts", success=int(status==200), rows=len(rows), matching=sum(r["event_id"]==games[0] for r in rows),
             markets=len(set(r["market"] for r in rows)), total=data.get("count") if type(data.get("count"))==int else 0,
             next_pages=int(bool(nxt)), page=int("page" in keys), offset=int("offset" in keys), cursor=int("cursor" in keys))


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        main()
    except BaseException:
        print("Probe failures 1")
        raise SystemExit(1) from None
