"""Match context for a verified penalty, read from its saved PitchAPI match.

Every value is optional: a field is filled only when the saved match states it without doubt, so an article
never guesses. The verified attempt itself (taker, minute, outcome) always comes from the penalty evidence."""
from penalty_weekly import normalized, same_taker

STAT_KEYS = {"minutes": "minutes_played", "goals": "goals", "shots": "total_shots", "onTarget": "ShotsOnTarget",
             "chances": "chances_created"}


def _when(shot):
    return shot.get("min"), shot.get("add") or 0


def _int(value):
    return value if type(value) is int and value >= 0 else None


def pitch_context(match, side, player, minute, added, outcome):
    """{stats, keeper, moment, attempts} for one penalty, or None when the saved match cannot place it exactly."""
    if not match:
        return None
    try:
        people = {p["id"]: p for p in match.get("players") or []}
        team = match[side]["id"]
        other = "away" if side == "home" else "home"
        shots = match.get("shots") or []
        penalties = [s for s in shots if s.get("sit") == "Penalty" and not s.get("own") and s.get("team") == team]
        mine = [s for s in penalties if _when(s) == (minute, added)
                and (normalized(people.get(s.get("p"), {}).get("name", "")) == player
                     or same_taker(normalized(people.get(s.get("p"), {}).get("name", "")), player))]
        if len(mine) != 1 or (mine[0].get("ev") == "Goal") != (outcome == "scored"):
            return None
        shot, = mine
        taker = people[shot["p"]].get("s") or {}
        stats = {key: _int(taker.get(field)) for key, field in STAT_KEYS.items()}
        return {"stats": stats, "moment": _moment(match, shots, shot, side, outcome),
                "keeper": _keeper(match, people, other) if outcome == "saved" else None,
                "attempts": [(people.get(s.get("p"), {}).get("name"), s.get("ev") == "Goal")
                             for s in sorted(penalties, key=_when)]}
    except (KeyError, TypeError, ValueError):
        return None


def _moment(match, shots, shot, side, outcome):
    """Score just before and just after the kick. None if goal times are incomplete or share the kick's minute."""
    ids = {match["home"]["id"]: 0, match["away"]["id"]: 1}
    goals = [s for s in shots if s.get("ev") == "Goal"]
    if any(type(s.get("min")) is not int or s.get("team") not in ids for s in goals):
        return None
    scored = [0, 0]
    for goal in goals:
        if goal is shot:
            continue
        if _when(goal) == _when(shot):
            return None
        # An own goal is listed under the scorer's own club; it counts for the other side.
        index = ids[goal["team"]] ^ bool(goal.get("own"))
        if _when(goal) < _when(shot):
            scored[index] += 1
    final = [match["home"]["score"], match["away"]["score"]]
    total = [0, 0]
    for goal in goals:
        total[ids[goal["team"]] ^ bool(goal.get("own"))] += 1
    if total != final:
        return None
    after = list(scored)
    if outcome == "scored":
        after[0 if side == "home" else 1] += 1
    return {"before": scored, "after": after}


def _keeper(match, people, side):
    """The opposing starting keeper, only when no other keeper of theirs played."""
    lineup = (match.get("lineups") or {}).get(side) or {}
    starters = [p for p in lineup.get("starters") or [] if p.get("pos") == 11]
    others = [p for p in lineup.get("subs") or [] if p.get("pos") == 11
              and (people.get(p.get("id"), {}).get("s") or {}).get("minutes_played")]
    return starters[0].get("name") if len(starters) == 1 and not others else None
