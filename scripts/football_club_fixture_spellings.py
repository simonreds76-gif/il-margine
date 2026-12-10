"""Read team-name fields only and corroborate them against confirmed fixtures."""

import csv
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache

from football_identity_names import LEAGUES, folded, valid_text
from football_prop_names import utc

SOURCE = "fixture-club-name"
RULE = "verified-club-spelling"
INPUTS = (
    "data/team-shots/team-shots-odds-history.csv",
    "data/football-form/football-1x2-odds-history.csv",
    "data/football-form/football-goals-odds-history.csv",
)


def saved_rows(root):
    scopes = {league: slug for slug, (_, league) in LEAGUES.items()}
    rows = set()
    for name in INPUTS:
        path = root / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                scope = scopes.get((row.get("competition") or "").casefold().strip())
                kickoff = utc(row.get("kickoff_at"))
                event, source = row.get("event_id"), row.get("source")
                home, away, team = (row.get(key) for key in ("home_team", "away_team", "team"))
                if scope and kickoff and event and source and valid_text(home) and valid_text(away):
                    rows.add((source, event, scope, kickoff, home, away, team if valid_text(team) else ""))
    return rows


def verified_fixture(catalog, key, confirmed_clubs):
    _, home, away = key
    if home == away or not {home, away} <= confirmed_clubs:
        return None
    fixture = catalog.get(key, {})
    sheet = fixture.get("sheet") or {}
    if fixture.get("error") or not (sheet.get(home) and sheet.get(away)):
        return None
    return fixture.get("id")


def completed_result(game, sides):
    """Capture a finished source fixture's score and per-side shot totals."""
    if game.get("status") != "finished" or not game.get("shots"):
        return None
    scores = tuple(game[side].get("score") for side in ("home", "away"))
    if any(type(score) is not int or score < 0 for score in scores):
        return None
    allowed = (sides["home"], sides["away"])
    if not isinstance(game["shots"], list) or any(
        not isinstance(shot, dict) or shot.get("team") not in allowed for shot in game["shots"]
    ):
        return None
    shots = Counter(shot["team"] for shot in game["shots"] if not shot.get("own"))
    return *scores, shots[sides["home"]], shots[sides["away"]]


def corners_rows(root, results, catalog, confirmed_clubs, lookup):
    """Attach a dated Corners result to one exact kickoff, using both clubs, score and shots."""
    by_date = defaultdict(set)
    for scope, kickoff, home, away, result in results:
        ref = verified_fixture(catalog, (kickoff, home, away), confirmed_clubs)
        if ref:
            by_date[scope, kickoff[:10], home, away].add((kickoff, result, ref))
    rows, observed = set(), set()
    for file in sorted((root/"data/corners-ou/fable-history").glob("*.csv")):
        scope = file.stem.rsplit("-", 2)[0]
        if scope not in LEAGUES:
            continue
        with file.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                names = (row.get("HomeTeam"), row.get("AwayTeam"))
                if not all(valid_text(name) for name in names):
                    continue
                clubs = [lookup(scope, name) for name in names]
                observed.update((club, name) for name, hits in zip(names, clubs) for club in hits)
                if any(len(hits) != 1 for hits in clubs):
                    continue
                try:
                    stamp = row["Date"]
                    fmt = "%d/%m/%Y" if len(stamp.rsplit("/", 1)[-1]) == 4 else "%d/%m/%y"
                    day = datetime.strptime(stamp, fmt).date().isoformat()
                    result = tuple(int(row[key]) for key in ("FTHG", "FTAG", "HS", "AS"))
                except (KeyError, TypeError, ValueError):
                    continue
                home, away = (next(iter(hits)) for hits in clubs)
                matches = by_date.get((scope, day, home, away), ())
                if len(matches) == 1:
                    kickoff, expected, ref = next(iter(matches))
                    if result == expected:
                        rows.add(("corners-history", ref, scope, kickoff, *names, ""))
    return rows, observed


def proofs(rows, catalog, confirmed_clubs, lookup, *, known_names=()):
    """Count distinct native fixture IDs. Conflicting observed owners veto a spelling."""
    @lru_cache(None)
    def candidates(scope, name):
        return lookup(scope, name)

    evidence = defaultdict(set)
    observed = defaultdict(set)
    for club, name in known_names:
        if valid_text(name):
            observed[folded(name)].add(club)
    events = defaultdict(set)
    verified = {}
    opponents = defaultdict(set)
    for kickoff, home_id, away_id in catalog:
        ref = verified_fixture(catalog, (kickoff, home_id, away_id), confirmed_clubs)
        if ref is None:
            continue
        verified[kickoff, home_id, away_id] = ref
        opponents[kickoff, "home", home_id].add(away_id)
        opponents[kickoff, "away", away_id].add(home_id)

    for source, event, scope, kickoff, home, away, team in rows:
        events[source, event].add((scope, kickoff, home, away))
        for name in (home, away, team):
            if name:
                observed[folded(name)].update(candidates(scope, name))
        # One independently named side can expose a conflict on the other side.
        # It never contributes positive evidence for that spelling.
        for side, name, opposite in (("home", home, away), ("away", away, home)):
            anchors = candidates(scope, name)
            if len(anchors) == 1:
                anchor, = anchors
                others = opponents[kickoff, side, anchor]
                if len(others) == 1:
                    observed[folded(opposite)].update(others)

    for source, event, scope, kickoff, home, away, team in rows:
        if len(events[source, event]) != 1:
            continue
        homes, aways = candidates(scope, home), candidates(scope, away)
        if len(homes) != 1 or len(aways) != 1:
            continue
        home_id, = homes
        away_id, = aways
        fixture = verified.get((kickoff, home_id, away_id))
        if fixture is None:
            continue
        evidence[home_id, home].add(fixture)
        evidence[away_id, away].add(fixture)
        if team:
            side = candidates(scope, team)
            if len(side) == 1 and side <= {home_id, away_id}:
                club, = side
                evidence[club, team].add(fixture)
    return {(club, name): tuple(sorted(fixtures)) for (club, name), fixtures in evidence.items()
            if len(fixtures) >= 2 and observed[folded(name)] == {club}}
