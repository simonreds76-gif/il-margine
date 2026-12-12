import json
import logging
import time
from statistics import median
from decimal import Decimal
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


def index(rows):
    out = {}
    for r in rows:
        line = None if r.get("line") is None else Decimal(str(r["line"]))
        key = fb.book(r), r["event_id"], r["market"], line, r["outcome"]
        if r.get("decimal_odds") is None:
            continue
        when = datetime.fromisoformat(r["updated_at"]) if r.get("updated_at") else None
        if key not in out or (when and (not out[key][1] or when >= out[key][1])):
            out[key] = Decimal(str(r["decimal_odds"])), when
    return out


def compare(first, second, delta, current, end, start=None, literal=None):
    start = start or end - timedelta(minutes=15)
    a,b,d,c = map(index, (first, second, delta, current))
    s = index(literal or [])
    output = {}
    for book in sorted(fb.BOOKS | {"others"}):
        def keys(x):
            return {k for k in x if (k[0] if k[0] in fb.BOOKS else "others") == book}
        x,y,z,j,w = map(keys, (a,b,d,c,s))
        if not (x or y or z):
            continue
        both = x & y
        changed = {k for k in both if a[k][0] != b[k][0]}
        missed = changed - z
        ages = [int((end-b[k][1]).total_seconds()//60) for k in y if b[k][1]]
        buckets = [sum(lo <= age < hi for age in ages) for lo,hi in
                   ((0,15),(15,30),(30,60),(60,180),(180,1440),(1440,10**9))]
        output[book] = dict(first=len(x),second=len(y),both=len(both),changed=len(changed),
                            reported=len(z),hit=len(changed & z),miss=len(missed),
                            old_miss=sum(bool(b[k][1] and b[k][1] <= start) for k in missed),
                            same=len(z & (both - changed)),new=len(y-x),gone=len(x-y),
                            current=len(j),current_hit=len(j & changed),global_full=len(w),global_hit=len(w & changed),
                            ages=buckets,age_median=int(median(ages)) if ages else None,
                            age_min=min(ages,default=None),age_max=max(ages,default=None),
                            stamp_changed=sum(a[k][1]!=b[k][1] for k in both),
                            stamp_only=sum(a[k][1]!=b[k][1] for k in both-changed),
                            unstamped=len(y)-len(ages),negative=sum(t<0 for t in ages))
    return output


def full(get, game, since=None):
    params = dict(event_id=game, limit=200, is_live="false")
    if since:
        params["updated_after"] = since
    rows = read(get, ODDS, params)
    if any(r["event_id"] != game for r in rows):
        raise Incomplete()
    return rows


def window(get,start):
    end=start+timedelta(hours=48)
    p=dict(date_from=str(start.date()),date_to=str(end.date()),status="upcoming",limit=200)
    rows=read(get, "/api/v2/events/", p)
    return sorted({r["id"] for r in rows if r["status"]=="upcoming" and start<datetime.fromisoformat(r["event_date"])<=end})


def main():
    get=fb.client()
    start=utc()
    end=start+timedelta(hours=48)
    for params in ({"status":"upcoming"},{"league_id":1},{},{"status":"scheduled"}):
        try:
            rows=read(get,"/api/v2/events/",dict(date_from=str(start.date()),date_to=str(end.date()),limit=200,**params))
        except Incomplete:
            emit("Diagnostic counts",errors=1)
            continue
        upcoming=[r for r in rows if start < datetime.fromisoformat(r["event_date"]) <= end]
        emit("Diagnostic counts",total=len(rows),window=len(upcoming),leagues=len({r.get("league_id") for r in upcoming}),
             **{v:sum(r["status"]==v for r in upcoming) for v in ("upcoming","scheduled","not_started","postponed","cancelled","pending","finished","live")})
        if not params:
            games=[r["id"] for r in upcoming]
    counts=[]
    for game in games[::max(1,len(games)//20)]:
        time.sleep(0.28)
        status,body=get(ODDS,dict(event_id=game,is_live="false",limit=200))
        if status==200:
            counts.append(body["count"])
    emit("Diagnostic counts",sample=len(counts),rows=sum(counts),maximum=max(counts,default=0),pages=sum(max(1,(n+199)//200) for n in counts))


def paired_probe():
    get = fb.client()
    games = discover(get)[:5]
    if len(games) != 5:
        raise Incomplete()
    starts, a, b, d = [], [], [], []
    begin = utc().replace(microsecond=0)
    for game in games:
        starts.append(time.monotonic())
        rows = full(get, game)
        if not rows:
            raise Incomplete()
        a.extend(rows)
        emit("Diagnostic counts", fixtures=len(starts), rows=len(rows), unique=len(index(rows)),
             markets=len({r["market"] for r in rows}))
    emit("Check counts", first=len(a), seconds=int((utc()-begin).total_seconds()))
    for game, stamp in zip(games, starts):
        time.sleep(max(0, stamp+900-time.monotonic()))
        lag = round(time.monotonic()-stamp)
        rows = full(get, game)
        b.extend(rows)
        emit("Diagnostic counts", seconds=lag, rows=len(rows), unique=len(index(rows)))
    end = utc()
    since = begin.strftime("%Y-%m-%dT%H:%M:%SZ")
    for game in games:
        d.extend(full(get, game, since))
    def target(rows):
        return [r for r in rows if r["event_id"] in games and r["market"] in fb.MARKETS]
    def timely(rows):
        return [r for r in rows if not r.get("updated_at") or datetime.fromisoformat(r["updated_at"]) <= end]
    emit("Check counts", first=len(a),second=len(b),reported=len(d),seconds=round((end-begin).total_seconds()),
         late=len(d)-len(timely(d)), events=len({r["event_id"] for r in b}))
    for book, numbers in compare(a,b,timely(d),[],end,begin).items():
        emit("All counts "+book, **numbers)
    current, failures = [], []
    try:
        current, calls = fb.sweep(get, (None,), since=since, failed=failures)
        emit("Check counts", current=len(current), calls=calls, failures=len(failures))
    except fb.SourceError:
        emit("Probe failures", collector=1)
    for book, numbers in compare(target(a),target(b),target(timely(d)),target(timely(current)),end,begin).items():
        emit("Six counts "+book, **numbers)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        main()
    except BaseException as exc:
        import traceback
        emit("Probe failures", failures=1, step=traceback.extract_tb(exc.__traceback__)[-1].lineno)
        raise SystemExit(1) from None
