"""Turn the saved PitchAPI season into goalscorer player match logs.

Two steps, both offline (they read the files written by pitchapi_season_export.py):

  crosswalk  Match PitchAPI clubs, players and position ids to the spellings, ids and position codes of the
             existing logs, using the part of the season both sources cover. Written once and reviewed.
  convert    Write one log row per player who played, in the existing column layout, using the crosswalk.

xG stays at PitchAPI's own level. Nothing here rescales it.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import gzip
import json
import re
import unicodedata
from pathlib import Path

import pitchapi_store as STORE

COLUMNS = ["season", "competition", "match_date", "team", "opponent", "is_home", "player_id", "player_name",
           "position", "started", "minutes", "goals", "assists", "shots", "shots_on_target", "xg", "npxg", "xa",
           "big_chances", "big_chance_goals", "big_chance_misses", "big_chance_xg", "penalties_scored",
           "penalties_attempted", "team_xg", "team_xga"]
LEAGUES = {"epl": "Premier League", "serie-a": "Serie A", "la-liga": "La Liga", "bundesliga": "Bundesliga",
           "ligue-1": "Ligue 1"}
BIG_CHANCE_XG = 0.20  # same rule as the previous scraper: a non-penalty shot worth at least this much
NEW_ID = "pitchapi:"
LETTERS = str.maketrans({"ø": "o", "Ø": "o", "đ": "d", "Đ": "d", "ß": "ss", "æ": "ae", "Æ": "ae", "ł": "l", "Ł": "l",
                         "ı": "i", "þ": "th", "ð": "d", "œ": "oe"})


def fold(text):
    plain = unicodedata.normalize("NFKD", str(text or "").translate(LETTERS)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def tokens(text):
    plain = unicodedata.normalize("NFKD", str(text or "").translate(LETTERS)).encode("ascii", "ignore").decode()
    return {fold(part) for part in re.split(r"[\s\-'.]+", plain) if len(fold(part)) > 1}


def number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def near(day):
    base = dt.date.fromisoformat(day[:10])
    return [(base + dt.timedelta(days=offset)).isoformat() for offset in (0, 1, -1)]


def minutes_missing(game):
    return any(p.get("s") and p["s"].get("minutes_played") is None for p in game["players"])


def held_matches(export):
    """Matches whose stat lines arrived without minutes and without saved events to derive them from."""
    return sorted(mid for mid, game in export["matches"].items() if minutes_missing(game) and "events" not in game)


def derived_minutes(game):
    """Minutes from the starting line-ups and the substitution and red-card events, stoppage time not counted."""
    start = {p["id"]: 0 for side in ("home", "away") for p in game["lineups"][side]["starters"]}
    end = {}
    for event in sorted(game.get("events") or [], key=lambda e: (e.get("min") or 0, e.get("add") or 0)):
        minute = min(90, int(event.get("min") or 0))
        kind = str(event.get("t") or "").lower()
        if kind == "substitution":
            if event.get("p"):
                end[event["p"]] = minute
            if event.get("on"):
                start[event["on"]] = minute
        elif "red" in kind or kind in {"secondyellow", "second_yellow"}:
            if event.get("p"):
                end[event["p"]] = minute
    return {pid: max(1, end.get(pid, 90) - began) for pid, began in start.items()}


def player_lines(game):
    """One line per player who played, with shot-derived fields taken from the shot list."""
    home, away = game["home"]["id"], game["away"]["id"]
    starters = {p["id"]: p.get("pos") for side in ("home", "away") for p in game["lineups"][side]["starters"]}
    team_xg = collections.Counter()
    shots = collections.defaultdict(list)
    for entry in game["shots"]:
        if entry.get("own"):
            continue
        team_xg[entry["team"]] += number(entry.get("xg"))
        shots[entry["p"]].append(entry)
    derived = derived_minutes(game) if minutes_missing(game) and "events" in game else None
    lines = []
    for player in game["players"]:
        stats = player.get("s") or {}
        minutes = derived.get(player["id"]) if derived is not None and stats else stats.get("minutes_played")
        if not minutes or minutes <= 0:
            continue
        team = player["team"]
        other = away if team == home else home
        mine = shots.get(player["id"], [])
        penalties = [s for s in mine if s.get("sit") == "Penalty"]
        big = [s for s in mine if s.get("sit") != "Penalty" and number(s.get("xg")) >= BIG_CHANCE_XG]
        xg = sum(number(s.get("xg")) for s in mine)
        lines.append({
            "pitch_id": player["id"], "name": player["name"], "team_id": team, "opponent_id": other,
            "is_home": 1 if team == home else 0, "started": player["id"] in starters, "pos": starters.get(player["id"]),
            "minutes": min(90, int(minutes)), "goals": int(stats.get("goals") or 0),
            "assists": int(stats.get("assists") or 0), "shots": int(stats.get("total_shots") or 0),
            "xg": xg, "npxg": xg - sum(number(s.get("xg")) for s in penalties),
            "xa": number(stats.get("expected_assists")),
            "big_chances": len(big), "big_chance_goals": sum(1 for s in big if s.get("ev") == "Goal"),
            "big_chance_misses": sum(1 for s in big if s.get("ev") != "Goal"),
            "big_chance_xg": sum(number(s.get("xg")) for s in big),
            "penalties_attempted": len(penalties), "penalties_scored": sum(1 for s in penalties if s.get("ev") == "Goal"),
            "team_xg": team_xg[team], "team_xga": team_xg[other],
        })
    return lines


def club_names(export, old_rows):
    """Recognise each PitchAPI club by its fixture list in the old logs (date, venue and opponent), not by spelling.

    Dates and venues alone leave ties, because many clubs alternate home and away on the same weekends. Each
    round keeps, for every club, the old names that fit at least four fifths of that name's fixtures given the
    names still possible for its opponents, until nothing changes. A club left with one name is recognised.
    """
    old = collections.defaultdict(set)
    for row in old_rows:
        old[row["team"]].add((row["match_date"][:10], str(row["is_home"]).strip() in {"1", "true", "True"}, row["opponent"]))
    played = collections.defaultdict(list)
    for game in export["matches"].values():
        played[game["home"]["id"]].append((game["date"], True, game["away"]["id"]))
        played[game["away"]["id"]].append((game["date"], False, game["home"]["id"]))
    possible = {team: set(old) for team in played}
    for _ in range(20):
        narrowed = {}
        for team, fixtures in played.items():
            narrowed[team] = {name for name in possible[team]
                              if sum(1 for day, venue, other in fixtures
                                     if any((d, venue, rival) in old[name] for d in near(day) for rival in possible[other]))
                              >= max(1, 0.8 * len(old[name]))}
        if narrowed == possible:
            break
        possible = narrowed
    best = {team: next(iter(names)) for team, names in possible.items() if len(names) == 1}
    taken = collections.Counter(best.values())
    return {team: name for team, name in best.items() if taken[name] == 1}


def pair_players(old_rows, lines):
    """Pair old-log rows and PitchAPI lines of one club in one match: by name, then by what the player did."""
    pairs, free_old, free_new = [], list(old_rows), list(lines)

    def settle(agree, how):
        links = [(o, n) for o in free_old for n in free_new if agree(o, n)]
        old_count = collections.Counter(id(o) for o, _ in links)
        new_count = collections.Counter(id(n) for _, n in links)
        for o, n in links:
            if old_count[id(o)] == 1 and new_count[id(n)] == 1:
                pairs.append((o, n, how))
                free_old.remove(o)
                free_new.remove(n)

    settle(lambda o, n: fold(o["player_name"]) == fold(n["name"]), "name")
    settle(lambda o, n: bool(tokens(o["player_name"]) & tokens(n["name"])), "name")
    settle(lambda o, n: abs(min(90, int(number(o["minutes"]))) - n["minutes"]) <= 3
           and int(number(o["goals"])) == n["goals"] and int(number(o["shots"])) == n["shots"], "identity")
    return pairs


def overlap_pairs(export, old_rows, teams):
    """Every (old row, PitchAPI line, how) pair across the matches both sources cover."""
    by_match = collections.defaultdict(list)
    for row in old_rows:
        if number(row["minutes"]) > 0:
            by_match[(row["team"], row["match_date"][:10])].append(row)
    held = set(held_matches(export))
    for mid, game in sorted(export["matches"].items()):
        if mid in held or game["home"]["id"] not in teams or game["away"]["id"] not in teams:
            continue
        lines = player_lines(game)
        for team in (game["home"]["id"], game["away"]["id"]):
            rows = next((by_match[(teams[team], day)] for day in near(game["date"]) if (teams[team], day) in by_match), [])
            for pair in pair_players(rows, [line for line in lines if line["team_id"] == team]):
                yield pair


def build_crosswalk(export, old_rows, history_rows=()):
    teams = club_names(export, old_rows)
    votes = collections.defaultdict(collections.Counter)
    named = collections.Counter()
    spelling = {}
    positions = collections.defaultdict(collections.Counter)
    for old, line, how in overlap_pairs(export, old_rows, teams):
        votes[line["pitch_id"]][old["player_id"]] += 1
        named[line["pitch_id"]] += how == "name"
        if old["match_date"] >= spelling.get(old["player_id"], ("", ""))[0]:
            spelling[old["player_id"]] = (old["match_date"], old["player_name"])
        if line["started"] and line["pos"] is not None and old["position"] and old["position"] != "Sub":
            positions[str(line["pos"])][old["position"]] += 1
    players, conflicts = {}, []
    for pitch_id, seen in votes.items():
        if len(seen) > 1:
            conflicts.append({"pitch_id": pitch_id, "old_ids": dict(seen)})
        elif named[pitch_id] or sum(seen.values()) >= 3:
            players[pitch_id] = next(iter(seen))
    claimed = collections.Counter(players.values())
    for pitch_id in sorted(p for p, old_id in players.items() if claimed[old_id] > 1):
        conflicts.append({"pitch_id": pitch_id, "old_ids": {players[pitch_id]: votes[pitch_id][players[pitch_id]]},
                          "shared": True})
    players = {p: {"id": old_id, "name": spelling[old_id][1]} for p, old_id in sorted(players.items())
               if claimed[old_id] == 1}
    earlier = history_ids(export, teams, players, set(votes), history_rows)
    players.update(earlier)
    return {"teams": dict(sorted(teams.items())), "players": dict(sorted(players.items())),
            "from_earlier_seasons": sorted(earlier),
            "positions": {pos: seen.most_common(1)[0][0] for pos, seen in sorted(positions.items())},
            "conflicts": sorted(conflicts, key=lambda c: c["pitch_id"])}


def history_ids(export, teams, players, seen_in_overlap, history_rows):
    """Second pass: a player absent from the overlap takes an old id from earlier seasons on an identical name.

    When several old ids share the name, the one last seen at the player's current club is taken. Old ids already
    mapped are never reused, and a player who was paired in the overlap is not matched again by name alone.
    """
    used = {entry["id"] for entry in players.values()}
    latest = {}
    for row in history_rows:
        if row["player_id"] in used:
            continue
        if row["match_date"] >= latest.get(row["player_id"], {"match_date": ""})["match_date"]:
            latest[row["player_id"]] = row
    by_name = collections.defaultdict(list)
    for old_id, row in latest.items():
        by_name[fold(row["player_name"])].append((old_id, row))
    current = {}
    for game in sorted(export["matches"].values(), key=lambda g: g["date"]):
        for player in game["players"]:
            if player.get("s") and player["id"] not in players and player["id"] not in seen_in_overlap:
                current[player["id"]] = (player["name"], teams.get(player["team"]))
    found = {}
    for pitch_id, (name, club) in current.items():
        options = by_name.get(fold(name), [])
        if len(options) > 1:
            options = [option for option in options if club and option[1]["team"] == club]
        if len(options) == 1:
            found[pitch_id] = {"id": options[0][0], "name": options[0][1]["player_name"]}
    claimed = collections.Counter(entry["id"] for entry in found.values())
    return {pitch_id: entry for pitch_id, entry in found.items() if claimed[entry["id"]] == 1}


def band_position(pos):
    """Fallback for a position id never seen in the overlap: the usual code for its line on the pitch."""
    if pos is None:
        return ""
    if pos < 20:
        return "GK"
    if pos < 50:
        return "DC"
    if pos < 60:
        return "DMC"
    if pos < 80:
        return "MC"
    if pos < 100:
        return "AMC"
    return "FW"


def convert(export, crosswalk, season, competition):
    teams, players, positions = crosswalk["teams"], crosswalk["players"], crosswalk["positions"]
    held = set(held_matches(export))
    rows = []
    for mid, game in export["matches"].items():
        if mid in held or game["home"]["id"] not in teams or game["away"]["id"] not in teams:
            continue
        for line in player_lines(game):
            known = players.get(line["pitch_id"])
            position = (positions.get(str(line["pos"])) or band_position(line["pos"])) if line["started"] else "Sub"
            rows.append({
                "season": season, "competition": competition, "match_date": game["date"],
                "team": teams[line["team_id"]], "opponent": teams[line["opponent_id"]], "is_home": line["is_home"],
                "player_id": known["id"] if known else NEW_ID + line["pitch_id"],
                "player_name": known["name"] if known else line["name"],
                "position": position, "started": "", "minutes": line["minutes"], "goals": line["goals"],
                "assists": line["assists"], "shots": line["shots"], "shots_on_target": "",
                "xg": round(line["xg"], 6), "npxg": round(line["npxg"], 6), "xa": round(line["xa"], 6),
                "big_chances": line["big_chances"], "big_chance_goals": line["big_chance_goals"],
                "big_chance_misses": line["big_chance_misses"], "big_chance_xg": round(line["big_chance_xg"], 6),
                "penalties_scored": line["penalties_scored"], "penalties_attempted": line["penalties_attempted"],
                "team_xg": round(line["team_xg"], 6), "team_xga": round(line["team_xga"], 6),
            })
    rows.sort(key=lambda row: (row["match_date"], row["team"], row["player_name"], row["player_id"]))
    return rows


def read_export(path):
    export = STORE.read(path)                      # month files, or the old single file at this path
    if not export:
        raise FileNotFoundError(path)
    return export


def read_logs(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_logs(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["crosswalk", "convert"])
    parser.add_argument("--export-dir", type=Path, default=Path("data/goalscorer/pitchapi"))
    parser.add_argument("--logs-dir", type=Path, default=Path("data/goalscorer"))
    parser.add_argument("--crosswalk", type=Path, default=Path("data/goalscorer/pitchapi/crosswalk.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("data/goalscorer/pitchapi/candidate"))
    parser.add_argument("--season", default="2026-2027")
    parser.add_argument("--leagues", nargs="*", default=list(LEAGUES))
    args = parser.parse_args(argv)
    walk = json.loads(args.crosswalk.read_text("utf-8")) if args.crosswalk.exists() else {}
    for league in args.leagues:
        export = read_export(args.export_dir / f"{league}.json.gz")
        held = held_matches(export)
        if args.step == "crosswalk":
            old = read_logs(args.logs_dir / f"{league}-player-match-logs-{args.season}.csv")
            history = [row for path in sorted(args.logs_dir.glob("*-player-match-logs-*.csv")) for row in read_logs(path)]
            walk[league] = build_crosswalk(export, old, history)
            part = walk[league]
            print(f"{league}: {len(part['teams'])} clubs, {len(part['players'])} players, "
                  f"{len(part['positions'])} position ids, {len(part['conflicts'])} conflicts, {len(held)} matches held")
        else:
            rows = convert(export, walk[league], args.season, LEAGUES[league])
            write_logs(args.out_dir / f"{league}-player-match-logs-{args.season}.csv", rows)
            new = sum(1 for row in rows if row["player_id"].startswith(NEW_ID))
            print(f"{league}: {len(rows)} rows to {max((r['match_date'] for r in rows), default='-')}, "
                  f"{new} rows for players new to the logs, {len(held)} matches held for missing minutes")
    if args.step == "crosswalk":
        args.crosswalk.write_text(json.dumps(walk, ensure_ascii=False, indent=1, sort_keys=True) + "\n", "utf-8")


if __name__ == "__main__":
    main()
