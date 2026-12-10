"""Read player spellings and the two standard shots markets in private snapshots."""
from datetime import datetime, timezone
from math import isfinite

from football_prop_names import utc

MARKETS = {"Player Shots": "shots", "Player Shots on Target": "shots_on_target"}
FOUL_MARKETS = {"Player Fouls": "fouls_committed", "Player To Be Fouled": "fouls_won"}
PLAYER_MARKETS = set(MARKETS) | {"Anytime Goalscorer", "First Goalscorer", "Player Fouls",
    "Player To Score or Assist", "Player to be Booked", "Player To Assist", "Player To Be Fouled",
    "Player Tackles", "Player Headed Shots on Target incl. Substitute",
    "Player Shots on Target Outside Box incl. Substitute"}
HUB_MARKETS = {"shots": "shots", "onTargetScoringAttempt": "shots_on_target",
               "fouls": "fouls_committed", "wasFouled": "fouls_won"}
HUB_LEAGUES = {1: "epl", 4: "ligue-1", 33: "serie-a", 36: "la-liga", 42: "bundesliga"}


def decimal(value):
    try:
        n = float(value)
        return n if not isinstance(value, bool) and isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def market_quotes(market):
    name = market.get("name")
    stat = MARKETS.get(name) or FOUL_MARKETS.get(name)
    if not stat:
        return
    for selection in market["odds"]:
        for direction in ("over", "under"):
            if selection.get(direction) is not None and str(selection[direction]).strip().upper() not in {"", "N/A"}:
                yield dict(name=selection.get("label"), market=stat, line=decimal(selection.get("hdp")),
                           direction=direction, book="Paddy Power", price=decimal(selection[direction]),
                           captured=utc(market.get("updatedAt")))


def shot_counts(event, teams, row):
    pid, tid, minutes, shots, on = (row.get(k) for k in
        ("player_id", "team_id", "minutes_played", "total_shots", "shots_on_target"))
    if (row.get("event_id") != event or tid not in teams or type(pid) is not int or pid <= 0
            or any(type(v) is not int or v < 0 for v in (shots, on)) or on > shots
            or (minutes is not None and (type(minutes) is not int or minutes < 0))):
        return None
    return pid, tid, minutes, shots, on


def outcome(facts, fixture, player, team):
    return facts.get((fixture, player, team))


def verified_roster(event, home, away, body, *, starters=None, kit=None):
    if body.get("event_id") != event:
        return {}
    if body.get("lineup_status") != "confirmed":
        return None
    result = {}
    starting = {}
    for side, tid in (("home", home), ("away", away)):
        team = (body.get("lineups") or {}).get(side) or {}
        if team.get("team_id") != tid or not team.get("players"):
            return {}
        rows = team["players"] + (team.get("substitutes") or [])
        if any(not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip()
               for p in rows):
            return {}
        if kit is not None:
            kit[side] = [[p["name"], p.get("position"), p.get("jersey_number")] for p in rows]
        result[side] = [[p.get("id"), p["name"]] for p in rows]
        starting[side] = [[p.get("id"),p["name"],p.get("position")] for p in team["players"]]
    if starters is not None:
        starters.update(starting)
    return result


def exclude_mismatches(db):
    """Retain the fixture checks while removing the fixture's data from the extract."""
    excluded = "select fixture from match_checks where team_totals='differ'"
    db.execute(f"delete from offers where fixture in ({excluded})")
    db.execute(f"delete from player_match where fixture in ({excluded})")


def research_views(db):
    db.executescript("""
    create view fable_research as select * from clean_prematch
      where status='confirmed' or (status='probable' and rule='verified-sheet');
    create view fable_dated_registry as select * from clean_prematch
      where status='probable' and rule='dated-registry';
    create view fable_repeated_near as select * from clean_prematch
      where status='probable' and rule='repeated-near-match'
      and julianday(qualified_at)<=julianday(kickoff);
    create view fable_research_with_repeated as select * from fable_research
      union all select * from fable_repeated_near;
    """)


def hub_kickoff(value):
    try:
        return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OSError, TypeError, OverflowError):
        return None
