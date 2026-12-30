"""Check only revised fixtures. The market listing by itself cannot rule out a resumption."""
from datetime import datetime, timedelta, timezone
import re
import unicodedata

import requests


def normal(value):
    text = unicodedata.normalize("NFKD", value or "").casefold()
    return " ".join(re.findall("[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))


# Verified alternative names scoped to this calendar's immutable competitor IDs.
PLAYER_ALIASES = {
    69417: {"melios efstathiou", "menelaos efstathiou"},
    52090: {"yshai oliel", "yishai oliel"},
    76212: {"jacopo bilardo", "bilardo j"},
}


def same_player(name, player):
    expected = normal(name).split()
    aliases = PLAYER_ALIASES.get(player.get("id"), set())
    if normal(name) in aliases and normal(player.get("name")) in aliases:
        return True
    for field in ("name", "longName", "shortName"):
        parts = normal(player.get(field)).split()
        if len(parts) < 2 or len(parts) != len(expected):
            continue
        if parts[0] == expected[0] and parts[-1] == expected[-1] and all(
            a == b or len(a) == 1 and b.startswith(a) for a, b in zip(parts[1:-1], expected[1:-1])
        ):
            return True
    return False


def sides(game):
    return [game.get(k) or {} for k in ("homeCompetitor", "awayCompetitor")]


def candidates(row, board):
    countries = {c["id"]: normal(c["name"]) for c in board["countries"]}
    place = normal(re.sub(r"^(?:ATP|WTA)(?: Challenger| 125k?)?\s+", "", row["league"].split(" - ")[0], flags=re.I))
    level = "wta 125k" if row["tour"] == "WTA 125" else normal(row["tour"])
    competitions = {c["id"] for c in board["competitions"]
                    if countries.get(c.get("countryId")) == level and normal(c["name"]) == place}
    found = []
    for game in board["games"]:
        if game.get("sportId") != 3 or game.get("competitionId") not in competitions:
            continue
        a, b = sides(game)
        if ((same_player(row["home"], a) and same_player(row["away"], b)) or
                (same_player(row["away"], a) and same_player(row["home"], b))):
            found.append(game)
    return found


def verdict(row, game, detail, checked):
    if not game.get("id") or any(game.get(k) != detail.get(k) for k in ("id", "sportId", "competitionId", "startTime")):
        return None
    if any(not a.get("id") or a["id"] != b.get("id") for a, b in zip(sides(game), sides(detail))):
        return None
    reference = datetime.fromisoformat(game["startTime"])
    revised = datetime.fromisoformat(row["start"])
    # Markets sometimes carry an evening placeholder for a morning match.
    # The same playing day, independent match identity and explicit score state
    # are required below. Verification expires at the earlier of the two starts.
    if reference.astimezone(timezone.utc).date() != revised.astimezone(timezone.utc).date():
        return None
    stages = detail.get("stages") or []
    if not stages or not all(isinstance(s, dict) for s in stages):
        return None
    # A played game/set is definitive even if another field still reads "Scheduled".
    scores = [s.get(k) for s in stages for k in ("homeCompetitorScore", "awayCompetitorScore")]
    scores.extend(p.get("score") for g in (game, detail) for p in sides(g))
    if any(isinstance(n, (int, float)) and n > 0 for n in scores):
        status = "started"
    elif (min(reference, revised) > checked and all(n == -1 for n in scores) and
          all(g.get("statusGroup") == 2 and g.get("statusText") == "Scheduled" and
              g.get("gameTime") == -1 and g.get("hasPointByPoint") is False and
              not g.get("events") and not g.get("currentPoint") for g in (game, detail))):
        status = "unplayed"
    else:
        return None
    return dict(status=status, start=row["start"], checked=checked.isoformat(), until=min(reference, revised).isoformat(),
                event=row["id"], reference_id=game["id"])


def fetch(path, **params):
    response = requests.get("https://webws.365scores.com/web/" + path + "/", params={
        "appTypeId": 5, "langId": 1, "timezoneName": "Etc/UTC", **params
    }, timeout=(2, 4), allow_redirects=False)
    response.raise_for_status()
    return response.json()


def check(rows, load=fetch, clock=lambda: datetime.now(timezone.utc)):
    boards, evidence = {}, {}
    deadline = clock() + timedelta(seconds=28)
    # ITF start times change all day. They come last, so they never use up the time for ATP and WTA.
    for row in sorted(rows, key=lambda r: (r["tour"].startswith("ITF"), r["start"], r["fixture"])):
        if clock() >= deadline:
            break
        day = datetime.fromisoformat(row["start"]).strftime("%d/%m/%Y")
        try:
            if day not in boards:
                boards[day] = None
                boards[day] = load("games", sports=3, startDate=day, endDate=day)
            if not boards[day]:
                continue
            matches = candidates(row, boards[day])
            if len(matches) == 1:
                game = matches[0]
                entry = verdict(row, game, load("game", gameId=game["id"])["game"], clock())
                if entry:
                    evidence[row["fixture"]] = entry
        except (requests.RequestException, TypeError, ValueError, KeyError, AttributeError) as exc:
            if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code in (401, 403, 429):
                break
            continue
    return evidence
