"""Bring a saved goaloo season calendar up to date with football-data.org.

goaloo refuses GitHub's servers since 10 Dec 2026. Its calendar stays the master list (fixture and team IDs the atlas
history is keyed on, and the season's full fixture list, which does not change). football-data.org, which GitHub can
reach, supplies what does change: kickoff moves, postponements, status and scores.

Teams are matched by their fixture pattern (kickoff time and home or away for each game), never by name, and every
check runs before anything is changed, so a payload is either fully updated or left exactly as it was.
"""
from datetime import datetime, timedelta, timezone
import json
import os
import time
import urllib.request

UTC = timezone.utc
COMPETITIONS = {36: "PL", 34: "SA", 31: "PD", 8: "BL1", 11: "FL1", 37: "ELC"}
STATUS = {"FINISHED": -1, "AWARDED": -1, "SCHEDULED": 0, "TIMED": 0, "IN_PLAY": 1, "PAUSED": 1, "LIVE": 1,
          "SUSPENDED": -10, "CANCELLED": -12, "POSTPONED": -14}
GOALOO_OFFSET = timedelta(hours=8)  # goaloo writes kickoffs in UTC+8
CONFIRMED = {"TIMED", "FINISHED", "AWARDED", "IN_PLAY", "PAUSED", "LIVE"}  # kickoff time is real, not a placeholder
FINISHED = {"FINISHED", "AWARDED"}
MIN_SHARE = 0.8   # a team must share at least 80% of its finished games' pattern with its match
MIN_MARGIN = 2    # and beat the next-best candidate by at least two games


def _walk(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        if value and isinstance(value[0], int):
            yield value
        else:
            for child in value:
                yield from _walk(child)


def goaloo_kickoff(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC) - GOALOO_OFFSET


def goaloo_text(kickoff):
    return (kickoff + GOALOO_OFFSET).strftime("%Y-%m-%d %H:%M")


def fd_kickoff(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def _patterns(games):
    out = {}
    for kickoff, home, away in games:
        stamp = kickoff.isoformat()
        out.setdefault(home, set()).add((stamp, "H"))
        out.setdefault(away, set()).add((stamp, "A"))
    return out


def map_teams(rows, matches):
    """football-data.org team ID -> goaloo team ID, from who played when, home or away. Only finished games count:
    unconfirmed future games carry placeholder times."""
    ours = _patterns((goaloo_kickoff(r[3]), r[4], r[5]) for r in rows if r[2] == -1)
    theirs = _patterns((fd_kickoff(m["utcDate"]), m["homeTeam"]["id"], m["awayTeam"]["id"])
                       for m in matches if m.get("status") in FINISHED)
    if not ours or not theirs:
        raise ValueError("No finished games yet to match football-data.org teams on")
    mapping = {}
    for fd_team, pattern in theirs.items():
        scores = sorted(((len(pattern & mine), team) for team, mine in ours.items()), reverse=True)
        best, team = scores[0]
        runner_up = scores[1][0] if len(scores) > 1 else 0
        if best < MIN_SHARE * len(pattern) or best - runner_up < MIN_MARGIN:
            raise ValueError(f"Unclear football-data.org team mapping for team {fd_team} ({best} shared games)")
        mapping[fd_team] = team
    if len(set(mapping.values())) != len(mapping) or len(mapping) != len(ours):
        raise ValueError("football-data.org team mapping is not one to one")
    return mapping


def overlay(payload, season, code):
    """Update the goaloo payload in place from a football-data.org /competitions/{code}/matches answer."""
    rows = list(_walk(payload["ScheduleList"]))
    matches = season.get("matches") or []
    if not rows or not matches:
        raise ValueError(f"Empty goaloo or football-data.org season for {code}")
    teams = map_teams(rows, matches)
    by_pair = {}
    for m in matches:
        if m["homeTeam"]["id"] not in teams or m["awayTeam"]["id"] not in teams:
            raise ValueError(f"football-data.org team without a finished game to match on ({code})")
        pair = (teams[m["homeTeam"]["id"]], teams[m["awayTeam"]["id"]])
        if pair in by_pair:
            raise ValueError(f"football-data.org lists {pair} twice for {code}")
        if m.get("status") not in STATUS:
            raise ValueError(f"Unknown football-data.org status {m.get('status')} for {code}")
        by_pair[pair] = m
    updates = []
    for r in rows:
        m = by_pair.get((r[4], r[5]))
        if m is None:
            raise ValueError(f"football-data.org has no match for goaloo fixture {r[0]} ({code})")
        status = STATUS[m["status"]]
        score = r[6]
        if status == -1:
            full = (m.get("score") or {}).get("fullTime") or {}
            if not isinstance(full.get("home"), int) or not isinstance(full.get("away"), int):
                raise ValueError(f"football-data.org finished match {m.get('id')} has no score ({code})")
            score = f"{full['home']}-{full['away']}"
        elif status in (0, -10, -12, -14):
            score = ""
        kickoff = goaloo_text(fd_kickoff(m["utcDate"])) if m["status"] in CONFIRMED else r[3]
        updates.append((r, status, kickoff, score))
    if len(by_pair) != len(rows):
        raise ValueError(f"football-data.org lists {len(by_pair)} matches, goaloo {len(rows)} ({code})")
    changed = 0
    for r, status, kickoff, score in updates:
        if (r[2], r[3], r[6]) != (status, kickoff, score):
            r[2], r[3], r[6] = status, kickoff, score
            changed += 1
    return {"matched": len(updates), "changed": changed}


def client_from_env(environ=None):
    """A season reader for football-data.org, or None without FOOTBALL_DATA_TOKEN. The token is never printed."""
    token = (environ if environ is not None else os.environ).get("FOOTBALL_DATA_TOKEN")
    if not token:
        return None
    last = [0.0]

    def get(code, year):
        wait = 7 - (time.monotonic() - last[0])  # free plan: 10 calls a minute
        if last[0] and wait > 0:
            time.sleep(wait)
        last[0] = time.monotonic()
        request = urllib.request.Request(
            f"https://api.football-data.org/v4/competitions/{code}/matches?season={year}",
            headers={"X-Auth-Token": token, "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    return get
