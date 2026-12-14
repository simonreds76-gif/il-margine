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
from goalscorer_prematch import WINDOW as PREMATCH_WINDOW, scope_ids
import goalscorer_v3_board as V3
import shots_fable as NAMES
from goalscorer_v3_board import by_clubs  # noqa: F401  (read-back of the saved file lives with its reader)

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://api.pitchapi.dev/v1"
LEAGUE_IDS = {"epl": "l_4WFCIZ", "serie-a": "l_0ALvwF", "la-liga": "l_0ErfuF", "bundesliga": "l_1Isor4", "ligue-1": "l_3FJFUl"}
KEY_NAMES = ("PITCHAPI_API_KEY", "PITCHAPI_KEY")
KICKOFF_SLACK = dt.timedelta(minutes=5)
WINDOW, REFRESH, LATE = dt.timedelta(hours=30), dt.timedelta(hours=3), dt.timedelta(minutes=100)
# PitchAPI sometimes confirms after kick-off (14 Dec 2026: Espanyol v Celta still predicted at 19:56 for 20:00).
AFTER_KICKOFF = dt.timedelta(minutes=15)


def default_get(environ=None, session=None):
    environ = os.environ if environ is None else environ
    key = next((environ[name] for name in KEY_NAMES if environ.get(name)), None)
    if not key:
        return None
    if session is None:
        import requests
        session = requests.Session()
    session.headers.update({"X-API-KEY": key, "Accept": "application/json", "User-Agent": "il-margine-lineups/1"})

    def get(path, **params):
        reply = session.get(BASE + path, params=params or None, timeout=10)
        if reply.status_code in (401, 403):
            get.refused = reply.status_code      # a dead key, not a missing sheet: main() says so out loud
        body = reply.json() if reply.status_code == 200 else None
        return body.get("data") if isinstance(body, dict) else None
    get.refused = None
    return get


def refusal_note(get):
    """A GitHub warning when PitchAPI refused the key this run, else None."""
    status = getattr(get, "refused", None)
    return f"::warning::PitchAPI refused the key (HTTP {status}); team sheets not refreshed. Replace the key." if status else None


def _pid(player):
    """A player's id: `player_id` in the live sheet, `id` in the saved season files."""
    return player.get("player_id") or player.get("id")


def _spot(player):
    """A starter's position id: `position_id` in the live sheet, `pos` in the saved season files."""
    return player.get("position_id") if player.get("position_id") is not None else player.get("pos")


def _side(squad, club):
    starters = [dict(id=_pid(player), name=player.get("name"), pos=_spot(player)) for player in squad.get("starters") or []]
    if len(starters) != 11 or not all(player["id"] and player["name"] for player in starters):
        return None
    return dict(team_id=(club or {}).get("id"), name=(club or {}).get("name"), confirmed=squad.get("confirmed") is True,
                type=squad.get("lineup_type") or squad.get("type"), formation=squad.get("formation"), starters=starters,
                subs=[dict(id=_pid(player), name=player.get("name")) for player in squad.get("subs") or [] if _pid(player)])


def _due(saved, kickoff, now):
    """Whether a fixture's sheet can have changed since it was saved."""
    if saved is None:
        return True
    if saved["home"]["confirmed"] and saved["away"]["confirmed"]:
        return False
    fetched = BOARD.instant(saved.get("fetched_at"))
    return not fetched or kickoff - now <= LATE or now - fetched >= REFRESH


def _shape(squad):
    """Counts and field names of one side's sheet; never the values."""
    starters = squad.get("starters") or []
    usable = sum(1 for player in starters if isinstance(player, dict) and _pid(player) and player.get("name"))
    text = f"{len(starters)} starters, {usable} with id and name"
    if usable != 11 and starters and isinstance(starters[0], dict):
        text += ", fields " + ",".join(sorted(starters[0]))
    return text


def _fetch(league, fixture, kickoff, get, listings, stamp):
    """(the entry to save, "") or (None, why there is none)."""
    if league not in listings:
        listings[league] = []          # a failed listing is not asked for again in this run
        answer = get(f"/leagues/{LEAGUE_IDS[league]}/matches", status="upcoming")
        listings[league] = (answer if isinstance(answer, list) else (answer or {}).get("matches")) or []
    timed = [match for match in listings[league]
             if BOARD.instant(match.get("time_utc")) and abs(BOARD.instant(match.get("time_utc")) - kickoff) <= KICKOFF_SLACK]
    # Confirm both clubs before allowing this sheet to corroborate another source.
    found = [match for match in timed
             if NAMES.alike(fixture.get("home_team", ""), (match.get("home_team") or {}).get("name") or "")
             and NAMES.alike(fixture.get("away_team", ""), (match.get("away_team") or {}).get("name") or "")]
    if len(found) != 1:
        return None, f"{len(listings[league])} listed, {len(timed)} at this kick-off, {len(found)} with this club"
    sheets = get(f"/matches/{found[0]['id']}/lineups") or {}
    home, away = _side(sheets.get("home") or {}, found[0].get("home_team")), _side(sheets.get("away") or {}, found[0].get("away_team"))
    if not home or not away:
        return None, f"sheet not usable: home {_shape(sheets.get('home') or {})}; away {_shape(sheets.get('away') or {})}"
    return dict(league=league, match_id=found[0]["id"], time_utc=found[0].get("time_utc"), home_team=fixture.get("home_team"),
                away_team=fixture.get("away_team"), fetched_at=stamp, home=home, away=away), ""


def _refetch(saved, get):
    """After kick-off the match is no longer listed as upcoming: ask for its saved match id directly."""
    sheets = get(f"/matches/{saved['match_id']}/lineups") or {}
    clubs = {side: dict(id=saved[side].get("team_id"), name=saved[side].get("name")) for side in ("home", "away")}
    home, away = _side(sheets.get("home") or {}, clubs["home"]), _side(sheets.get("away") or {}, clubs["away"])
    if not home or not away:
        return None, f"sheet not usable after kick-off: home {_shape(sheets.get('home') or {})}; away {_shape(sheets.get('away') or {})}"
    return dict(saved, home=home, away=away), ""


def collect(fixtures, get, now, saved=None, notes=None, *, scope=None):
    """[(league, line-up file fixture)] in; one entry for each fixture PitchAPI has a full sheet for.

    `notes`, when given, collects one line for each fixture asked for and left without a sheet.

    `saved` is the last run's entries. A sheet is asked for again only when it can have changed: inside 30 hours of
    kick-off, not yet confirmed on both sides, and either three hours old or inside the last 100 minutes."""
    def key_for(league, entry, kickoff):
        return league, entry.get("home_team"), entry.get("away_team"), kickoff.date().isoformat() if kickoff else None

    held = {key_for(entry.get("league"), entry, BOARD.instant(entry.get("time_utc"))): entry
            for entry in saved or []}
    listings, out, done = {}, [], set()
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for league, fixture in fixtures:
        kickoff, fresh = BOARD.instant(fixture.get("kickoff_utc")), None
        key = key_for(league, fixture, kickoff)
        if key in done:
            continue
        if scope is None:
            fetch = kickoff and dt.timedelta(0) <= kickoff - now <= WINDOW and _due(held.get(key), kickoff, now)
        else:
            fetch = (fixture.get("fixture_id") in scope and kickoff
                     and dt.timedelta(0) <= kickoff - now <= PREMATCH_WINDOW)
        previous = held.get(key)
        started = (scope is not None and fixture.get("fixture_id") in scope and kickoff and previous
                   and previous.get("match_id") and -AFTER_KICKOFF <= kickoff - now < dt.timedelta(0)
                   and not (previous["home"]["confirmed"] and previous["away"]["confirmed"]))
        if started:
            try:
                fresh, why = _refetch(previous, get)
                fresh = dict(fresh, fetched_at=stamp) if fresh else None
            except Exception as problem:
                fresh, why = None, f"request failed ({type(problem).__name__})"
            if why and notes is not None:
                notes.append(f"{league}: {fixture.get('home_team')} v {fixture.get('away_team')}: {why}")
        elif fetch:
            try:
                fresh, why = _fetch(league, fixture, kickoff, get, listings, stamp)
            except Exception as problem:      # one bad answer must not cost the other fixtures their sheets
                fresh, why = None, f"request failed ({type(problem).__name__})"
            if why and notes is not None:
                notes.append(f"{league}: {fixture.get('home_team')} v {fixture.get('away_team')}: {why}")
        previous = held.get(key)
        if fresh and previous and all(fresh[field] == previous.get(field) for field in
                                      ("match_id", "time_utc", "home", "away")):
            # Keep the first confirmed capture time while the lineup is unchanged.
            if all(fresh[side]["confirmed"] for side in ("home", "away")):
                fresh = previous
        entry = fresh or previous
        if entry:
            out.append(entry)
            done.add(key)
    return out


def main():
    get = default_get()
    if get is None:
        print("No PitchAPI key in this job; team sheets not refreshed.")
        return 0
    now = dt.datetime.now(dt.timezone.utc)
    fixtures = V3.lineup_fixtures(ROOT, now - dt.timedelta(hours=4))
    path = ROOT / V3.SHEETS_FILE
    previous = BOARD.read_json(path).get("fixtures", [])
    notes = []
    entries = collect(fixtures, get, now, previous, notes, scope=scope_ids())
    for note in notes:
        print(note)
    for entry in entries:
        placed = sum(player["pos"] is not None for side in ("home", "away") for player in entry[side]["starters"])
        print(f"{entry['league']}: {entry['home_team']} v {entry['away_team']}: home {entry['home']['type']}, away {entry['away']['type']}, "
              f"positions on {placed} of 22, club ids {'present' if entry['home']['team_id'] and entry['away']['team_id'] else 'MISSING'}")
    print(f"{len(entries)} of {len(fixtures)} upcoming fixtures have a PitchAPI team sheet")
    if refusal_note(get):
        print(refusal_note(get))
    if entries != previous:
        path.write_text(json.dumps(dict(fetched_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"), fixtures=entries), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
