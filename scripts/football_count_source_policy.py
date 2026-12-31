"""Verify approved football counts before they can grade a pending selection."""
from datetime import datetime, timedelta

METRICS = {
    "corners": ("corner_kicks", "corners"),
    "shots": ("total_shots", "total_shots"),
    "sot": ("shots_on_target", "shots_on_target"),
    "fouls": ("fouls", "fouls"),
    "tackles": ("total_tackles", "matchstats.headers.tackles"),
    "saves": ("goalkeeper_saves", "keeper_saves"),
}


def time_of(value):
    try:
        value = datetime.fromisoformat(value)
        return value if value.tzinfo is not None else None
    except (ValueError, TypeError):
        return None


def exact_source_record(record, fixture, kickoff, now):
    if not record or tuple(record.get("fixture", ())) != fixture:
        return False
    starts = time_of(kickoff) if isinstance(kickoff, str) else kickoff
    observed = time_of(record.get("observed_at"))
    return bool(starts and observed and time_of(record.get("kickoff")) == starts
                and starts + timedelta(minutes=90) <= observed <= now
                and now >= starts + timedelta(hours=3))


def pair(values):
    if (isinstance(values, (tuple, list)) and len(values) == 2
            and all(type(v) is int and v >= 0 for v in values)):
        return tuple(values)
    return None


def decide_counts(primary, pitch, espn):
    counts, sources, pending = {}, {}, {}
    for metric in METRICS:
        native, second, check = (pair(data.get(metric)) for data in (primary, pitch, espn))
        if native is None and second is None:
            pending[metric] = "approved sources missing"
        elif native is not None and second is not None and native != second:
            pending[metric] = "approved sources disagree"
        else:
            chosen = native if native is not None else second
            if check is not None and check != chosen:
                pending[metric] = "ESPN cross-check disagrees"
            else:
                counts[metric] = chosen
                sources[metric] = "private-feed" if native is not None else "pitchapi"
    return counts, sources, pending


def choose_keepers(primary, pitch):
    def valid(keeper):
        return (isinstance(keeper, (list, tuple)) and len(keeper) in (2, 3) and keeper[0]
                and type(keeper[1]) is int and keeper[1] >= 0)

    from player_name_matching import fold_name_text

    def same(first, second):
        """The starting keeper of one team in one match: the same name, or the same shirt number when the sources spell him differently."""
        shirts = [str(keeper[2]) if len(keeper) == 3 and keeper[2] is not None else "" for keeper in (first, second)]
        return first[1] == second[1] and (
            fold_name_text(first[0]).casefold() == fold_name_text(second[0]).casefold()
            or shirts[0].isdecimal() and shirts[0] == shirts[1])

    keepers = {}
    pending = {}
    for side in ("home", "away"):
        first, second = primary.get(side), pitch.get(side)
        first = first if valid(first) else None
        second = second if valid(second) else None
        if first and second and not same(first, second):
            pending[side] = "approved keeper evidence disagrees"
        elif first or second:
            name, saves = (first or second)[:2]
            keepers[side] = {"name":name,"saves":saves,"source":"private-feed" if first else "pitchapi"}
        else:
            pending[side] = "approved keeper evidence missing"
    return keepers, pending


def private_team_counts(body, event):
    if body.get("event_id") != event:
        return {}
    sides = body.get("stats") or {}
    values = {metric: pair([sides.get(side, {}).get(key) for side in ("home", "away")])
              for metric, (key, _) in METRICS.items()}
    return {metric: sides for metric, sides in values.items() if sides is not None}


def pitch_int(value):
    return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() else value


def pitch_team_counts(body, event):
    if body.get("match_id") != event.get("id"):
        return {}
    if any(not event.get(side, {}).get("id") or (body.get(side) or {}).get("id") != event[side]["id"]
           for side in ("home_team", "away_team")):
        return {}
    periods = [p for p in body.get("periods", ()) if p.get("period") == "All"]
    if len(periods) != 1:
        return {}
    items = [i for group in periods[0].get("groups", ()) for i in group.get("items", ())]
    result = {}
    for metric, (_, key) in METRICS.items():
        seen = {pair([pitch_int(i.get(side)) for side in ("home","away")])
                for i in items if i.get("key") == key}
        if len(seen) == 1 and None not in seen:
            result[metric] = seen.pop()
    return result
