"""Save every played league match of the current season from PitchAPI, once, in a compact form.

One gzip JSON file per league under the given folder. A match already saved with a final score is never
requested again, so a daily run costs three requests per newly played match. A match whose stat lines came
without minutes also keeps its substitutions, and is asked for again while it is less than three days old.
Never prints the key.
"""
import argparse
import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

BASE = "https://api.pitchapi.dev/v1"
LEAGUES = {"epl": "l_4WFCIZ", "serie-a": "l_0ALvwF", "la-liga": "l_0ErfuF", "bundesliga": "l_1Isor4", "ligue-1": "l_3FJFUl"}
KEY_NAMES = ("PITCHAPI_API_KEY", "PITCHAPI_KEY")


class Stop(RuntimeError):
    """The feed refused or the request allowance for this run is spent. Keep what is saved."""


class Feed:
    def __init__(self, key, limit, http=None, pause=time.sleep):
        self.http = http or requests.Session()
        self.http.headers.update({"X-API-KEY": key, "Accept": "application/json", "User-Agent": "il-margine-export/1"})
        self.limit, self.used, self.pause = limit, 0, pause

    def get(self, path, **params):
        for attempt in range(4):
            if self.used >= self.limit:
                raise Stop("request allowance for this run is spent")
            self.used += 1
            r = self.http.get(BASE + path, params=params or None, timeout=30)
            if r.status_code in (429, 500, 502, 503, 504):
                wait = r.headers.get("Retry-After", "")
                self.pause(min(int(wait), 60) if wait.isdigit() else 2 ** attempt)
                continue
            if r.status_code in (401, 403):
                raise Stop(f"feed refused the request (HTTP {r.status_code})")
            if r.status_code == 404:
                return None
            body = r.json() if r.status_code == 200 else None
            if not isinstance(body, dict) or "data" not in body:
                raise Stop(f"unexpected answer for {path} (HTTP {r.status_code})")
            self.pause(0.12)
            return body["data"]
        raise Stop(f"feed kept failing for {path}")


def stat_line(row):
    """A player's grouped stat line as one flat mapping: key -> value, or [value, total] for fractions."""
    flat = {}
    for group in row.get("stats") or []:
        for entry in (group.get("stats") or {}).values():
            name, stat = entry.get("key"), entry.get("stat") or {}
            if not name or stat.get("value") is None:
                continue
            flat[name] = [stat["value"], stat["total"]] if stat.get("total") is not None else stat["value"]
    return flat


def compact(match, players, shots, lineups):
    def squad(side):
        s = (lineups or {}).get(side) or {}
        people = lambda rows: [dict(id=p.get("player_id"), name=p.get("name"), pos=p.get("position_id"), no=p.get("shirt_number")) for p in rows or []]
        return dict(formation=s.get("formation"), confirmed=s.get("confirmed"), type=s.get("lineup_type"),
                    starters=people(s.get("starters")), subs=people(s.get("subs")))
    rows = players if isinstance(players, list) else (players or {}).get("players") or []
    return dict(
        id=match["id"], time_utc=match.get("time_utc"), date=match.get("date"), status=match.get("status"),
        home=dict(id=match["home_team"]["id"], name=match["home_team"]["name"], score=match.get("score_home")),
        away=dict(id=match["away_team"]["id"], name=match["away_team"]["name"], score=match.get("score_away")),
        players=[dict(id=r["player"]["id"], name=r["player"]["name"], team=r["team_id"], s=stat_line(r)) for r in rows],
        shots=[dict(p=s["player"]["id"], team=s["team_id"], xg=s.get("expected_goals"), xgot=s.get("expected_goals_on_target"),
                    sit=s.get("situation"), ev=s.get("event_type"), min=s.get("minute"), own=bool(s.get("is_own_goal")))
               for period in (shots or {}).get("periods") or [] for s in period.get("shots") or []],
        lineups=dict(home=squad("home"), away=squad("away")))


def complete(saved):
    """A saved match is final once it has a score, both squads and a stat line for at least 22 players."""
    return bool(saved and isinstance(saved["home"].get("score"), int) and isinstance(saved["away"].get("score"), int)
                and len(saved.get("players") or []) >= 22 and all(len(saved["lineups"][s]["starters"]) == 11 for s in ("home", "away")))


def minutes_missing(saved):
    """True when a saved match has stat lines that arrived without minutes played."""
    return any(p.get("s") and p["s"].get("minutes_played") is None for p in (saved or {}).get("players") or [])


def recent(saved, now, hours=72):
    """The feed can post minutes some time after full time, so a match this young is worth asking for again."""
    try:
        kickoff = datetime.fromisoformat(str(saved.get("time_utc")).replace("Z", "+00:00"))
        return datetime.fromisoformat(now) - kickoff < timedelta(hours=hours)
    except (TypeError, ValueError):
        return False


def match_events(data):
    """Substitutions, cards and goals in a compact form, kept so minutes can be worked out when the feed has none."""
    rows = data if isinstance(data, list) else (data or {}).get("events") or []
    return [dict(t=e.get("event_type"), min=e.get("minute"), add=e.get("minute_added"), per=e.get("period"), team=e.get("team_id"),
                 p=(e.get("player") or {}).get("id"), on=(e.get("sub_in_player") or {}).get("id")) for e in rows]


def read(path):
    if not path.exists():
        return {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
        handle.write(data)


def export_league(feed, league, folder, now, season=None):
    """Save one league. With a season such as 2025/2026, that season is saved in its own file."""
    asked = dict(status="played", season=season) if season else dict(status="played")
    listing = feed.get(f"/leagues/{LEAGUES[league]}/matches", **asked)
    matches = listing if isinstance(listing, list) else (listing or {}).get("matches") or []
    path = folder / (f"{league}-{season.replace('/', '-')}.json.gz" if season else f"{league}.json.gz")
    season = ((listing or {}).get("season") if isinstance(listing, dict) else None) or season
    saved = read(path)
    store = saved.get("matches", {})
    added = 0
    try:
        for match in sorted(matches, key=lambda m: str(m.get("time_utc") or "")):
            before = store.get(match["id"])
            if match.get("status") != "finished":
                continue
            settled = complete(before)
            if settled and (not minutes_missing(before) or ("events" in before and not recent(before, now))):
                continue
            entry = before
            if not settled or recent(before, now):
                entry = compact(match, feed.get(f"/matches/{match['id']}/players"), feed.get(f"/matches/{match['id']}/shots"),
                                feed.get(f"/matches/{match['id']}/lineups"))
                if before and "events" in before:
                    entry["events"] = before["events"]
            if minutes_missing(entry) and "events" not in entry:
                entry = dict(entry, events=match_events(feed.get(f"/matches/{match['id']}/events")))
            if entry != before:
                store[match["id"]] = entry
                added += 1
    finally:
        if added or not path.exists():
            write(path, dict(league=league, league_id=LEAGUES[league], season=season, exported_at=now, matches=store))
    done = sum(complete(m) for m in store.values())
    last = max((str(m.get("time_utc") or "") for m in store.values()), default="")
    waiting = sum(minutes_missing(m) for m in store.values())
    print(f"{league}: {len(matches)} played in the feed, {len(store)} saved ({done} complete, {waiting} without minutes), "
          f"{added} new or updated, latest {last[:10]}")
    return added


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-requests", type=int, default=2500)
    parser.add_argument("--league", nargs="+", default=list(LEAGUES))
    parser.add_argument("--season", default="", help="an earlier season, for example 2025/2026; empty for the current one")
    args = parser.parse_args()
    key = next((os.environ[n].strip() for n in KEY_NAMES if os.environ.get(n, "").strip()), "")
    if not key:
        sys.exit("No PitchAPI key in the environment")
    season = args.season.strip() or None
    if season and not re.fullmatch(r"20[0-9]{2}/20[0-9]{2}", season):
        sys.exit("Season must look like 2025/2026")
    feed = Feed(key, args.max_requests)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    stopped = None
    for league in args.league:
        try:
            export_league(feed, league, args.out, now, season=season)
        except Stop as exc:
            stopped = str(exc)
            break
    print(f"requests used: {feed.used} of {args.max_requests}" + (f"; stopped early: {stopped}" if stopped else ""))


if __name__ == "__main__":
    main()
