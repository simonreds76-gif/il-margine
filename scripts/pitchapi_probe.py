"""Read-only look at the PitchAPI feed: what it returns for our five leagues. Prints shapes and counts only.

Never prints the key. Uses at most about 40 requests.
"""
import collections
import json
import os
import sys

import requests

BASE = "https://api.pitchapi.dev/v1"
NAMES = ("PITCHAPI_KEY", "PITCH_API_KEY", "PITCHAPI_API_KEY", "PITCHAPI_TOKEN", "PITCHAPI")
WANTED = ("premier league", "serie a", "la liga", "laliga", "bundesliga", "ligue 1")


def key():
    for name in NAMES:
        if os.environ.get(name, "").strip():
            print(f"key found under the secret name {name}")
            return os.environ[name].strip()
    sys.exit("No PitchAPI key in any of: " + ", ".join(NAMES))


SESSION = requests.Session()
USED = 0


def get(path, **params):
    global USED
    USED += 1
    r = SESSION.get(BASE + path, params={k: v for k, v in params.items() if v is not None}, timeout=25)
    limits = {k: v for k, v in r.headers.items() if "ratelimit" in k.lower() or k.lower() == "retry-after"}
    body = None
    try:
        body = r.json()
    except ValueError:
        pass
    if r.status_code != 200 or not isinstance(body, dict) or "data" not in body:
        print(f"  {path} {params} -> HTTP {r.status_code} {json.dumps(body)[:300] if body else r.text[:200]}")
        return None, limits
    return body["data"], limits


def shape(value, depth=0):
    if isinstance(value, dict):
        return {k: shape(v, depth + 1) for k, v in list(value.items())[:40]} if depth < 3 else "{...}"
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] + ([f"... {len(value)} items"] if len(value) > 1 else []) if value else []
    return type(value).__name__ if not isinstance(value, str) else (value if len(value) < 40 else value[:37] + "...")


def show(label, value):
    print(f"--- {label}")
    print(json.dumps(shape(value), ensure_ascii=False)[:2600])


def main():
    SESSION.headers.update({"X-API-KEY": key(), "Accept": "application/json", "User-Agent": "il-margine-probe/1"})
    leagues, limits = get("/leagues")
    print("rate limit headers:", limits)
    rows = leagues.get("leagues") if isinstance(leagues, dict) else leagues
    print("leagues returned:", len(rows or []))
    show("league entry", (rows or [None])[0])
    ours = [l for l in rows or [] if any(w == str(l.get("name", "")).strip().lower() for w in WANTED)]
    for l in ours:
        print("  ", json.dumps({k: l.get(k) for k in l if k != "logo_url"}, ensure_ascii=False)[:400])
    for league in ours:
        lid = league["id"]
        played, _ = get(f"/leagues/{lid}/matches", status="played")
        matches = (played or {}).get("matches") if isinstance(played, dict) else played
        if not matches:
            continue
        dates = sorted(str(m.get("time_utc") or m.get("date") or "") for m in matches)
        print(f"== {league.get('name')} ({lid}): {len(matches)} played matches, {dates[0][:10]} to {dates[-1][:10]}")
        upcoming, _ = get(f"/leagues/{lid}/matches", status="upcoming")
        up = (upcoming or {}).get("matches") if isinstance(upcoming, dict) else upcoming
        print(f"   upcoming: {len(up or [])}")
        if league is ours[0]:
            show("match summary", matches[-1])
        last = max(matches, key=lambda m: str(m.get("time_utc") or m.get("date") or ""))
        mid = last["id"]
        shots, _ = get(f"/matches/{mid}/shots")
        flat = [s for p in (shots or {}).get("periods", []) for s in p.get("shots", [])]
        by_team = collections.defaultdict(float)
        for s in flat:
            by_team[s.get("team_id")] += s.get("expected_goals") or 0
        print(f"   latest match {mid} {last.get('home_team', {}).get('name')} v {last.get('away_team', {}).get('name')} "
              f"{last.get('score_home')}-{last.get('score_away')}: {len(flat)} shots, xG by team {dict((k, round(v, 2)) for k, v in by_team.items())}")
        print("   situations:", dict(collections.Counter(s.get("situation") for s in flat)),
              "| event types:", dict(collections.Counter(s.get("event_type") for s in flat)),
              "| shot types:", dict(collections.Counter(s.get("shot_type") for s in flat)))
        pens = [s for s in flat if "pen" in str(s.get("situation", "")).lower()]
        if pens:
            show("a penalty shot", pens[0])
        if league is ours[0]:
            show("a shot", flat[0] if flat else None)
            players, _ = get(f"/matches/{mid}/players")
            show("player stat line", (players or [None])[0] if isinstance(players, list) else players)
            keys = collections.Counter(e.get("key") for row in (players if isinstance(players, list) else (players or {}).get("players", []))
                                       for g in row.get("stats", []) for e in (g.get("stats") or {}).values())
            print("   player stat keys:", sorted(keys))
            lineups, _ = get(f"/matches/{mid}/lineups")
            show("line-ups of a played match", lineups)
            events, _ = get(f"/matches/{mid}/events")
            show("events", events)
        if up:
            nxt = min(up, key=lambda m: str(m.get("time_utc") or ""))
            lu, _ = get(f"/matches/{nxt['id']}/lineups")
            for side in ("home", "away"):
                s = (lu or {}).get(side) or {}
                print(f"   next fixture {nxt.get('time_utc')} {nxt.get(side + '_team', {}).get('name')}: confirmed={s.get('confirmed')} "
                      f"type={s.get('lineup_type')} formation={s.get('formation')} starters={len(s.get('starters') or [])} subs={len(s.get('subs') or [])}")
    _, limits = get("/leagues")
    print("requests used by this probe:", USED, "| rate limit headers now:", limits)


if __name__ == "__main__":
    main()
