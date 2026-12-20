"""Read-only audit of saved competition lists, squads and private map evidence.

Run with --archive PRIVATE_CHECKOUT. JSON goes to stdout, with no player names.
The denominator is distinct observed club/player pairs, never a guessed squad size.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path

from football_squad_registry import EUROPE, SOUTH_AMERICA, league_country, ordered_leagues


def valid(value):
    return type(value) is int and value > 0


def index(records):
    owners = defaultdict(list)
    for key, row in records.items():
        native = row.get("ids", {}).get("feed")
        if valid(native):
            owners[native].append((key, row))
    linked = {}
    for native, entries in owners.items():
        targets = set()
        for key, row in entries:
            seen = set()
            while row.get("merged_into"):
                if key in seen:
                    raise ValueError("Cyclic identity")
                seen.add(key)
                key = row["merged_into"]
                row = records[key]
            targets.add(key)
        if len(targets) == 1 and records[key].get("status") == "confirmed":
            linked[native] = key
    return linked, {n for n, entries in owners.items() if len(entries) > 1 and n not in linked}


def audit(state, maps, squads, national):
    people, disputed = index(maps["players"])
    teams, _ = index(maps["clubs"])
    leagues, _ = index(maps["leagues"])

    exceptions = []

    def coverage(ids, *, world=False, details=False):
        roster = national if world else squads
        totals = dict(teams=len(ids), mapped_teams=0, missing_squads=0, empty_squads=0,
                      invalid_rows=0, slots=0, linked=0, ambiguous=0, missing_dates=0)
        measure = "assigned" if world else "dated"
        totals[measure] = 0
        gaps = Counter()
        seen = set()
        for tid in sorted(ids):
            team = teams.get(tid)
            if team and bool(maps["clubs"][team].get("national")) != world:
                team = None
            totals["mapped_teams"] += int(bool(team))
            if tid not in roster:
                totals["missing_squads"] += 1
                continue
            if not roster[tid]:
                totals["empty_squads"] += 1
                continue
            stamp = (state["squads"].get(str(tid)) or "")[:10]
            if not world and not stamp:
                totals["missing_dates"] += 1
            elif not world:
                date.fromisoformat(stamp)
            players = set()
            for item in roster[tid]:
                native = item.get("player_id" if world else "id")
                if not valid(native) or (world and item.get("team_id") != tid):
                    totals["invalid_rows"] += 1
                    continue
                players.add(native)
            totals["slots"] += len(players)
            seen.update(players)
            for native in sorted(players):
                pid = people.get(native)
                totals["linked"] += int(bool(pid))
                totals["ambiguous"] += int(native in disputed)
                reason = None
                if not pid:
                    reason = "ambiguous" if native in disputed else "no_identity"
                elif not team:
                    reason = "unmapped_or_national_club"
                elif world:
                    if maps["players"][pid].get("national_team") != team:
                        reason = "other_national_assignment"
                elif not stamp:
                    reason = "no_squad_date"
                else:
                    player = maps["players"][pid]
                    active = [s for s in player.get("clubs", []) if s["from"] <= stamp
                              and (not s.get("to") or s["to"] >= stamp)]
                    if not active:
                        reason = "no_dated_spell"
                    elif len({s["club"] for s in active}) > 1 or any(s.get("status") != "confirmed" for s in active):
                        reason = "disputed_or_overlapping"
                    elif active[0]["club"] != team:
                        reason = "different_club"
                if reason:
                    gaps[reason] += 1
                    if details:
                        exceptions.append(dict(team=tid, club_id=team, player=native, player_id=pid,
                                               date=stamp, reason=reason))
                else:
                    totals[measure] += 1
        totals["gaps"] = dict(gaps)
        totals["distinct_players"] = len(seen)
        totals["distinct_linked_ids"] = len({people[p] for p in seen if p in people})
        return totals

    rows = []
    groups = defaultdict(set)
    for lg in ordered_leagues(state["leagues"]):
        listing = state["teams"].get(str(lg["id"]), {})
        country = league_country(lg)
        region = ("Europe" if country in EUROPE else
                  "South America" if country in SOUTH_AMERICA else "Other")
        ids = {t["id"] for t in listing.get("clubs", []) if valid(t.get("id"))}
        groups[region].update(ids)
        groups["all"].update(ids)
        rows.append(dict(id=lg["id"], country=country, name=lg["name"],
                         mapped=lg["id"] in leagues, region=region,
                         listed="clubs" in listing, listed_at=listing.get("listed_at"), **coverage(ids)))

    wc = state.get("worldcup", {}).get("ids") or []
    return dict(competitions=rows, exceptions=exceptions,
                **{key: coverage(ids, details=key == "all") for key, ids in groups.items()},
                worldcup=dict(listed_rows=len(wc), **coverage({n for n in wc if valid(n)}, world=True)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    registry = args.archive / "registry"

    def read(path):
        return json.loads(path.read_bytes())

    def files(folder):
        fields = ("id",) if folder == "squads" else ("team_id", "player_id")
        return {int(p.stem): [{k: row.get(k) for k in fields} for row in read(p)]
                for p in (registry / folder).glob("*.json")}

    maps = {kind: read(args.archive / "identity" / (kind + ".json"))
            for kind in ("players", "clubs", "leagues")}
    for player in maps["players"].values():
        for key in list(player):
            if key not in {"ids", "status", "clubs", "merged_into", "national_team"}:
                del player[key]
    print(json.dumps(audit(read(registry / "state.json"), maps, files("squads"), files("worldcup")),
                     ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
