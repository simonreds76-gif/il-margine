"""PitchAPI's own team sheets (predicted or confirmed) for the fixtures in the line-up files that have not kicked off.

Saves each starter's player id and position, so the new goalscorer prices use where a player is named to play
tonight, not only where he usually plays. One listing request per league with a fixture, one per fixture.

    python scripts/pitchapi_upcoming_lineups.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fair_odds_board as BOARD
import goalscorer_v3_board as V3
import shots_fable as NAMES
from goalscorer_v3_board import by_clubs  # noqa: F401  (read-back of the saved file lives with its reader)

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://api.pitchapi.dev/v1"
LEAGUE_IDS = {"epl": "l_4WFCIZ", "serie-a": "l_0ALvwF", "la-liga": "l_0ErfuF", "bundesliga": "l_1Isor4", "ligue-1": "l_3FJFUl"}
KEY_NAMES = ("PITCHAPI_API_KEY", "PITCHAPI_KEY")
KICKOFF_SLACK = dt.timedelta(minutes=5)


def default_get():
    key = next((os.environ[name] for name in KEY_NAMES if os.environ.get(name)), None)
    if not key:
        return None
    import requests
    http = requests.Session()
    http.headers.update({"X-API-KEY": key, "Accept": "application/json", "User-Agent": "il-margine-lineups/1"})

    def get(path, **params):
        reply = http.get(BASE + path, params=params or None, timeout=10)
        body = reply.json() if reply.status_code == 200 else None
        return body.get("data") if isinstance(body, dict) else None
    return get


def _side(squad, club):
    starters = [dict(id=player.get("id"), name=player.get("name"), pos=player.get("pos")) for player in squad.get("starters") or []]
    if len(starters) != 11 or not all(player["id"] and player["name"] for player in starters):
        return None
    return dict(team_id=(club or {}).get("id"), name=(club or {}).get("name"), confirmed=squad.get("confirmed") is True,
                type=squad.get("lineup_type") or squad.get("type"), formation=squad.get("formation"), starters=starters,
                subs=[dict(id=player.get("id"), name=player.get("name")) for player in squad.get("subs") or [] if player.get("id")])


def collect(fixtures, get, now):
    """[(league, line-up file fixture)] in; the saved entry for each one PitchAPI has a full sheet for."""
    listings, out, seen = {}, [], set()
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for league, fixture in fixtures:
        try:
            if league not in listings:
                listings[league] = []          # a failed listing is not asked for again in this run
                answer = get(f"/leagues/{LEAGUE_IDS[league]}/matches", status="upcoming")
                listings[league] = (answer if isinstance(answer, list) else (answer or {}).get("matches")) or []
            kickoff = BOARD.instant(fixture.get("kickoff_utc"))
            found = []
            for match in listings[league]:
                at = BOARD.instant(match.get("time_utc"))
                if not at or not kickoff or abs(at - kickoff) > KICKOFF_SLACK:
                    continue
                # A club plays one match at a time, so either side names the fixture.
                if (NAMES.alike(fixture.get("home_team", ""), (match.get("home_team") or {}).get("name") or "")
                        or NAMES.alike(fixture.get("away_team", ""), (match.get("away_team") or {}).get("name") or "")):
                    found.append(match)
            if len(found) != 1 or found[0]["id"] in seen:
                continue
            sheets = get(f"/matches/{found[0]['id']}/lineups") or {}
            home, away = _side(sheets.get("home") or {}, found[0].get("home_team")), _side(sheets.get("away") or {}, found[0].get("away_team"))
            if not home or not away:
                continue
            seen.add(found[0]["id"])
            out.append(dict(league=league, match_id=found[0]["id"], time_utc=found[0].get("time_utc"), home_team=fixture.get("home_team"),
                            away_team=fixture.get("away_team"), fetched_at=stamp, home=home, away=away))
        except Exception:      # one bad answer must not cost the other fixtures their sheets
            continue
    return out


def main():
    get = default_get()
    if get is None:
        print("No PitchAPI key in this job; team sheets not refreshed.")
        return 0
    now = dt.datetime.now(dt.timezone.utc)
    fixtures = V3.lineup_fixtures(ROOT, now)
    entries = collect(fixtures, get, now)
    for entry in entries:
        placed = sum(player["pos"] is not None for side in ("home", "away") for player in entry[side]["starters"])
        print(f"{entry['league']}: {entry['home_team']} v {entry['away_team']}: home {entry['home']['type']}, away {entry['away']['type']}, "
              f"positions on {placed} of 22, club ids {'present' if entry['home']['team_id'] and entry['away']['team_id'] else 'MISSING'}")
    print(f"{len(entries)} of {len(fixtures)} upcoming fixtures have a PitchAPI team sheet")
    if entries:
        path = ROOT / V3.SHEETS_FILE
        path.write_text(json.dumps(dict(fetched_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"), fixtures=entries), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
