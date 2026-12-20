"""Intersect saved registry gaps with current-season fixture participants, offline.

Read two private inputs: the registry directory and a JSON object keyed by league ID.
Each value has id (season ID), start_date, end_date and the saved fixtures for
that season, including both team IDs. Omit fixtures if the calendar was not
collected in full. An empty list means the calendar had no fixtures.
Redirect stdout to a private file. No network calls, writes or name matching.
"""
import argparse
from collections import Counter
from datetime import date, datetime
import json
import re
from pathlib import Path


# Native competition IDs. International cups between clubs are club competitions.
NATIONAL = {27, 30, 31, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 71}
ACTIVE = {"finished", "notstarted", "scheduled", "live", "1st_half", "2nd_half", "halftime"}
PLACEHOLDER = re.compile(r"(?:(?:quarter|semi)?finalist\s+\d+|tbd|to be determined)", re.I)


def valid(key):
    return type(key) is int and key > 0


def participants(league, season, fixtures):
    start, end = (date.fromisoformat(season[k]) for k in ("start_date", "end_date"))
    result = set()
    for game in fixtures:
        home, away = game.get("home_team_id"), game.get("away_team_id")
        if (game.get("league_id") != league or game.get("season_id") != season["id"]
                or game.get("status") not in ACTIVE or game.get("replaced_by")
                or not valid(game.get("id")) or not valid(home) or not valid(away) or home == away):
            continue
        kickoff = datetime.fromisoformat(game["event_date"].replace("Z", "+00:00"))
        if kickoff.utcoffset() is not None and start <= kickoff.date() <= end:
            for field, team in (("home_team", home), ("away_team", away)):
                if not PLACEHOLDER.fullmatch((game.get(field) or "").strip()):
                    result.add(team)
    return result


def classify(gaps, by_league, national, mixed=()):
    result = {}
    for team in sorted(gaps):
        competitions = sorted(k for k, ids in by_league.items() if team in ids)
        if not competitions:
            kind = "unverified"
        elif team in mixed:
            kind = "mixed"
        else:
            kind = "national" if team in national else "club"
        result[team] = kind, competitions
    return result


def audit(seasons, gaps, as_of, *, listed=None):
    when = date.fromisoformat(as_of)
    by_league, outside, unavailable, empty = {}, [], [], []
    national, clubs = set(), set()
    for key, season in seasons.items():
        league = int(key)
        if not season or not all(season.get(k) for k in ("id", "start_date", "end_date")):
            unavailable.append(league)
            continue
        if not date.fromisoformat(season["start_date"]) <= when <= date.fromisoformat(season["end_date"]):
            outside.append(league)
            continue
        if not isinstance(season.get("fixtures"), list):
            unavailable.append(league)
            continue
        teams = participants(league, season, season["fixtures"])
        if not teams:
            empty.append(league)
        by_league[league] = teams
        (national if league in NATIONAL else clubs).update(teams)
    hits = classify(gaps, by_league, national, national & clubs)
    extra = (national | clubs) - listed if listed is not None else set()
    return dict(teams=hits, counts=dict(Counter(kind for kind, _ in hits.values())),
                additional=classify(extra, by_league, national, national & clubs),
                outside_window=sorted(outside), unavailable=sorted(unavailable),
                no_participants=sorted(empty),
                competitions={league: dict(participants=len(teams), gaps=sorted(teams & gaps.keys()))
                              for league, teams in by_league.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--seasons", required=True, type=Path)
    parser.add_argument("--as-of", required=True)
    args = parser.parse_args()
    state = json.loads((args.registry / "state.json").read_bytes())
    seasons = json.loads(args.seasons.read_bytes())
    wanted = {str(row["id"]) for row in state["leagues"] if not row.get("is_women") and valid(row.get("id"))}
    team_ids = {t["id"] for k, listing in state["teams"].items() if k in wanted
                for t in listing.get("clubs", []) if valid(t.get("id"))}
    gaps = {}
    for tid in sorted(team_ids):
        path = args.registry / "squads" / f"{tid}.json"
        if not path.is_file():
            gaps[tid] = "missing"
        elif not json.loads(path.read_bytes()):
            gaps[tid] = "empty"
    result = audit({k: seasons.get(k) for k in sorted(wanted)}, gaps, args.as_of, listed=team_ids)
    print(json.dumps(dict(result, source_gaps=gaps, as_of=args.as_of), indent=2))


if __name__ == "__main__":
    main()
