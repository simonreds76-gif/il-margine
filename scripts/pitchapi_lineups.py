"""A second, independent reading of a team sheet, from PitchAPI.

Used only to answer one question: does a second feed also flag this fixture's
line-ups as confirmed, and with which eleven on each side? Anything unclear
answers None, which leaves the existing waiting rule in charge.
"""
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://api.pitchapi.dev/v1"
LEAGUES = {"epl": "l_4WFCIZ", "serie-a": "l_0ALvwF", "la-liga": "l_0ErfuF", "bundesliga": "l_1Isor4", "ligue-1": "l_3FJFUl"}
KEY_NAMES = ("PITCHAPI_API_KEY", "PITCHAPI_KEY")
SIDES = ("home", "away")
KICKOFF_SLACK = timedelta(minutes=5)
# Words that say what kind of club it is, not which one.
CLUB_WORDS = {"fc", "afc", "cf", "ac", "as", "ss", "ssc", "sc", "rc", "rcd", "ud", "cd", "sv", "vfl", "vfb", "tsg", "fsv",
              "ogc", "aj", "losc", "us", "de", "club", "calcio", "the"}
_LISTINGS = {}


# Letters that have no accent to strip.
LETTERS = str.maketrans({"ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ß": "ss", "æ": "ae", "Æ": "AE",
                         "œ": "oe", "Œ": "OE", "ı": "i", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th"})


def tokens(name):
    plain = unicodedata.normalize("NFKD", str(name or "").translate(LETTERS)).encode("ascii", "ignore").decode().lower()
    return [t for t in re.split(r"[^a-z0-9]+", plain) if t]


def same_club(ours, theirs):
    a, b = (set(tokens(n)) - CLUB_WORDS for n in (ours, theirs))
    return bool(a and b) and (a <= b or b <= a)


def alike(ours, theirs):
    """Two spellings that can be one player: same words, one inside the other, or same surname and initial."""
    a, b = tokens(ours), tokens(theirs)
    if not a or not b:
        return False
    return a == b or set(a) <= set(b) or set(b) <= set(a) or (a[-1] == b[-1] and a[0][0] == b[0][0])


def same_eleven(ours, theirs):
    """True only when every starter pairs with exactly one starter on the other sheet."""
    if len(ours) != 11 or len(theirs) != 11:
        return False
    left, right = list(ours), list(theirs)
    for name in list(left):
        twin = next((other for other in right if tokens(other) == tokens(name) and tokens(name)), None)
        if twin is not None:
            left.remove(name)
            right.remove(twin)
    moved = True
    while moved and left:
        moved = False
        for name in list(left):
            options = [other for other in right if alike(name, other)]
            if len(options) == 1 and sum(alike(rival, options[0]) for rival in left) == 1:
                left.remove(name)
                right.remove(options[0])
                moved = True
    return not left and not right


def default_get():
    key = next((os.environ[k] for k in KEY_NAMES if os.environ.get(k)), None)
    if not key:
        return None
    http = requests.Session()
    http.headers.update({"X-API-KEY": key, "Accept": "application/json", "User-Agent": "il-margine-lineups/1"})

    def get(path, **params):
        r = http.get(BASE + path, params=params or None, timeout=10)
        body = r.json() if r.status_code == 200 else None
        return body.get("data") if isinstance(body, dict) else None
    return get


def moment(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else None


def confirmed_elevens(league, kickoff, home, away, get=None, listing=None):
    """{'home': [eleven names], 'away': [...]} when PitchAPI flags both sides confirmed, else None."""
    get = get or default_get()
    if get is None or league not in LEAGUES:
        return None
    listing = _LISTINGS if listing is None else listing
    if league not in listing:
        answer = get(f"/leagues/{LEAGUES[league]}/matches", status="upcoming")
        listing[league] = (answer if isinstance(answer, list) else (answer or {}).get("matches")) or []
    found = []
    for match in listing[league]:
        try:
            at = moment(match.get("time_utc"))
        except ValueError:
            continue
        if at is None or abs(at - kickoff) > KICKOFF_SLACK:
            continue
        # A club plays one match at a time, so either side names the fixture.
        if (same_club(home, (match.get("home_team") or {}).get("name"))
                or same_club(away, (match.get("away_team") or {}).get("name"))):
            found.append(match)
    if len(found) != 1:
        return None
    sheets = get(f"/matches/{found[0]['id']}/lineups") or {}
    result = {}
    for side in SIDES:
        squad = sheets.get(side) or {}
        starters = squad.get("starters") or []
        names = [p.get("name") for p in starters]
        if squad.get("confirmed") is not True or len(names) != 11 or not all(tokens(n) for n in names):
            return None
        result[side] = names
    return result


def main():
    """Show how the second feed flags the team sheets of fixtures about to start (totals only)."""
    get = default_get()
    if get is None:
        print("No PitchAPI key in this job.")
        return 1
    now = datetime.now(timezone.utc)
    print(f"read at {now:%Y-%m-%d %H:%M} UTC")
    for league, code in LEAGUES.items():
        answer = get(f"/leagues/{code}/matches", status="upcoming")
        rows = (answer if isinstance(answer, list) else (answer or {}).get("matches")) or []
        soon = sorted((m for m in rows if m.get("time_utc") and timedelta(minutes=-10) < moment(m["time_utc"]) - now <= timedelta(hours=30)),
                      key=lambda m: m["time_utc"])
        print(f"{league}: {len(rows)} upcoming fixtures listed, {len(soon)} in the next 30 hours")
        for match in soon:
            sheets = get(f"/matches/{match['id']}/lineups") or {}
            parts = []
            for side in SIDES:
                squad = sheets.get(side) or {}
                parts.append(f"{side} confirmed={squad.get('confirmed')} type={squad.get('lineup_type')} starters={len(squad.get('starters') or [])}")
            away_in = round((moment(match["time_utc"]) - now).total_seconds() / 60)
            print(f"  {match['time_utc']} (in {away_in} min) {(match.get('home_team') or {}).get('name')} v "
                  f"{(match.get('away_team') or {}).get('name')}: " + "; ".join(parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
