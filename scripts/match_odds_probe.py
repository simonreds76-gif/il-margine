"""Counts only: which reads and filters the odds feed supports. No prices or addresses in the log."""
import collections, json, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, "scripts")
import football_book_prices as fb
get = fb.client(); now = datetime.now(timezone.utc)
ev = []
for lg in (1, 3, 4, 5, 6, 7, 8, 2, 9, 10, 83):
    s, b = get("/api/v2/events/", dict(date_from=str(now.date()), date_to=str((now + timedelta(days=9)).date()), league_id=lg, limit=200))
    r = b.get("results") or []
    print("league", lg, s, len(r), collections.Counter((e.get("league_id"), str((e.get("league") or {}).get("name") if isinstance(e.get("league"), dict) else e.get("league_name"))) for e in r).most_common(2), [(e.get("home_team"), e.get("away_team"), e["event_date"][:16]) for e in r[:2]])
    ev += [e for e in r if lg != 83]
print("event keys", sorted(ev[0]) if ev else None)
big = [e for e in ev if e["league_id"] in (1, 3, 4, 5)][:3] or ev[:3]
for e in big:
    i = e["id"]; print("==", e["home_team"], e["away_team"], e["event_date"])
    for name, path, p in (("plain", "/api/v2/odds/", dict(event_id=i, is_live="false")), ("market", "/api/v2/odds/", dict(event_id=i, is_live="false", market="1x2")),
                          ("market+after", "/api/v2/odds/", dict(event_id=i, is_live="false", market="1x2", updated_after=fb.stamp(now - timedelta(days=12)))),
                          ("best", "/api/v2/odds/best/", dict(event_id=i)), ("best+market", "/api/v2/odds/best/", dict(event_id=i, market="1x2")), ("sub", f"/api/v2/events/{i}/odds/", {}), ("compare", "/api/v2/odds/compare/", dict(event_id=i))):
        s, b = get(path, dict(p, limit=200)); r = b.get("results") if isinstance(b, dict) else None
        out = dict(status=s, keys=sorted(b)[:20] if isinstance(b, dict) else type(b).__name__)
        if isinstance(r, list):
            out.update(rows=len(r), count=b.get("count"), next=bool(b.get("next")), markets=collections.Counter(str(x.get("market")) for x in r).most_common(4), books=len({fb.book(x) for x in r}), row=sorted(r[0]) if r else None)
            t = [datetime.fromisoformat(x["updated_at"].replace("Z", "+00:00")) for x in r if x.get("updated_at") and x.get("market") == "1x2"]
            if t: out["age_h"] = [round((now - q).total_seconds() / 3600, 1) for q in (max(t), sorted(t)[len(t) // 2], min(t))]
            for k in ("checked_at", "last_seen", "observed_at", "last_checked_at", "is_active", "suspended"):
                if r and k in r[0]: out[k] = str(r[0][k])
        else:
            for k, v in (b.items() if isinstance(b, dict) else []):
                if isinstance(v, (dict, list)) and v: x = v[0] if isinstance(v, list) else v; out["in " + k] = (len(v), sorted(x)[:25] if isinstance(x, dict) else str(type(x)))
        print(name, json.dumps(out, default=str)[:1100])
