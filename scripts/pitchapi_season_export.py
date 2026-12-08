"""Save every played league match of the current season from PitchAPI, once, in a compact form.

One folder per league season under the given folder, with one gzip JSON file per calendar month
(pitchapi_store.py), so a newly played match rewrites only its own month. A season still held in one file is
split by month on the first run and the single file is removed. A match already saved with a final score is
never requested again, so a daily run costs three requests per newly played match. A match whose stat lines
came without minutes also keeps its substitutions, and is asked for again while it is less than three days old.

Penalty shots keep their added minutes (90+4 is min 90, add 4); matches saved before that are looked up once.

The run fails loudly when the saved matches fall behind the played ones: a finished match that kicked off more
than 36 hours ago with no saved data, or the feed refusing or failing. Never prints the key.
"""
import argparse
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import pitchapi_store as STORE

BASE = "https://api.pitchapi.dev/v1"
LEAGUES = {"epl": "l_4WFCIZ", "serie-a": "l_0ALvwF", "la-liga": "l_0ErfuF", "bundesliga": "l_1Isor4", "ligue-1": "l_3FJFUl"}
KEY_NAMES = ("PITCHAPI_API_KEY", "PITCHAPI_KEY")
BEHIND_HOURS = 36
OWN_CAP = "request allowance for this run is spent"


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
                raise Stop(OWN_CAP)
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


def shot_row(s):
    """One shot in compact form. A shot in added time also keeps its added minutes (90+4: min 90, add 4)."""
    row = dict(p=s["player"]["id"], team=s["team_id"], xg=s.get("expected_goals"), xgot=s.get("expected_goals_on_target"),
               sit=s.get("situation"), ev=s.get("event_type"), min=s.get("minute"), own=bool(s.get("is_own_goal")))
    if s.get("minute_added"):
        row["add"] = s["minute_added"]
    return row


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
        shots=[shot_row(s) for period in (shots or {}).get("periods") or [] for s in period.get("shots") or []],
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


def behind(match, saved, now, hours=BEHIND_HOURS):
    """True for a finished match that kicked off more than this many hours ago and has no saved data."""
    if match.get("status") != "finished" or (saved and (saved.get("shots") or saved.get("players"))):
        return False
    try:
        kickoff = datetime.fromisoformat(str(match.get("time_utc")).replace("Z", "+00:00"))
        return datetime.fromisoformat(now) - kickoff > timedelta(hours=hours)
    except (TypeError, ValueError):
        return False


def export_league(feed, league, folder, now, season=None):
    """Save one league and return how many finished matches are behind. With a season such as 2025/2026,
    that season is saved in its own folder."""
    asked = dict(status="played", season=season) if season else dict(status="played")
    listing = feed.get(f"/leagues/{LEAGUES[league]}/matches", **asked)
    matches = listing if isinstance(listing, list) else (listing or {}).get("matches") or []
    path = folder / (f"{league}-{season.replace('/', '-')}.json.gz" if season else f"{league}.json.gz")
    season = ((listing or {}).get("season") if isinstance(listing, dict) else None) or season
    saved = STORE.read(path)            # the month files, and a season still in one file
    store = saved.get("matches", {})
    added, months = 0, set()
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
                months.update({STORE.month_of(entry)} | ({STORE.month_of(before)} if before else set()))
                store[match["id"]] = entry
                added += 1
    finally:
        header = dict(league=league, league_id=LEAGUES[league], season=season, exported_at=now)
        if path.is_file():              # a season still in one file: split it by month once, then the single file goes
            STORE.write(path, header, store)
            path.unlink()
        elif months:
            STORE.write(path, header, store, months)
    done = sum(complete(m) for m in store.values())
    last = max((str(m.get("time_utc") or "") for m in store.values()), default="")
    waiting = sum(minutes_missing(m) for m in store.values())
    late = sum(behind(match, store.get(match["id"]), now) for match in matches)
    print(f"{league}: {len(matches)} played in the feed, {len(store)} saved ({done} complete, {waiting} without minutes), "
          f"{added} new or updated, latest {last[:10]}, {late} older than {BEHIND_HOURS} hours with no saved data")
    return late


def backfill_added_time(feed, league, folder, now, season=None):
    """Matches saved before added minutes were kept: ask once for the shots of each match with a penalty at
    minute 45 or 90 and copy the added minutes onto its penalties (0 when there were none). Returns matches fixed."""
    path = folder / (f"{league}-{season.replace('/', '-')}.json.gz" if season else f"{league}.json.gz")
    saved = STORE.read(path)
    store = saved.get("matches", {})
    owed = lambda m: any(s.get("sit") == "Penalty" and s.get("min") in (45, 90) and "add" not in s for s in m.get("shots") or [])
    fixed, months = 0, set()
    try:
        for identity, match in sorted(store.items()):
            if not owed(match):
                continue
            fresh = [shot_row(s) for period in (feed.get(f"/matches/{identity}/shots") or {}).get("periods") or []
                     for s in period.get("shots") or []]
            for shot in match["shots"]:
                if shot.get("sit") != "Penalty" or "add" in shot:
                    continue
                same = [f for f in fresh if f["sit"] == "Penalty" and (f["p"], f["team"], f["min"], f["ev"]) ==
                        (shot["p"], shot["team"], shot["min"], shot["ev"])]
                shot["add"] = same[0].get("add", 0) if len(same) == 1 else 0
            months.add(STORE.month_of(match))
            fixed += 1
    finally:
        if months:
            header = {key: value for key, value in saved.items() if key != "matches"}
            if path.is_file():
                STORE.write(path, header, store)
                path.unlink()
            else:
                STORE.write(path, header, store, months)
    print(f"{league}: added minutes looked up for {fixed} saved matches with a penalty at 45 or 90")
    return fixed


def run_export(feed, leagues, folder, now, season=None):
    """Save every league. Returns None, or the one-line reason the job must fail (totals only)."""
    late, stopped = {}, None
    for league in leagues:
        try:
            late[league] = export_league(feed, league, folder, now, season=season)
            backfill_added_time(feed, league, folder, now, season=season)      # free once every old match is done
        except Stop as exc:
            stopped = str(exc)
            break
    print(f"requests used: {feed.used} of {feed.limit}" + (f"; stopped early: {stopped}" if stopped else ""))
    total = sum(late.values())
    if total:
        detail = ", ".join(f"{league} {number}" for league, number in late.items() if number)
        return (f"PitchAPI season export: {total} finished match{'es' if total != 1 else ''} older than {BEHIND_HOURS} hours "
                f"{'have' if total != 1 else 'has'} no saved data ({detail}).")
    if stopped and stopped != OWN_CAP:
        return f"PitchAPI season export stopped early: {stopped}."
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-requests", type=int, default=2500)
    parser.add_argument("--league", nargs="+", default=list(LEAGUES))
    parser.add_argument("--season", default="", help="an earlier season, for example 2025/2026; empty for the current one")
    parser.add_argument("--problem-file", type=Path, help="where to write the reason when the job fails, for the alert")
    args = parser.parse_args()
    key = next((os.environ[n].strip() for n in KEY_NAMES if os.environ.get(n, "").strip()), "")
    if not key:
        sys.exit("No PitchAPI key in the environment")
    season = args.season.strip() or None
    if season and not re.fullmatch(r"20[0-9]{2}/20[0-9]{2}", season):
        sys.exit("Season must look like 2025/2026")
    feed = Feed(key, args.max_requests)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    problem = run_export(feed, args.league, args.out, now, season=season)
    if problem:
        if args.problem_file:
            args.problem_file.write_text(problem + "\n", "utf-8")
        print(f"::error::{problem}")
        sys.exit(1)


if __name__ == "__main__":
    main()
