"""Private, append-only Atlas decisions. Never treat a portrait label as a registration."""
from collections import Counter, defaultdict
from datetime import date
import json
import re

from player_name_matching import fold_name_text

KEY = re.compile(r"atlas-portrait/[0-9]{4}-[0-9]{2}/[a-z0-9-]+/[a-z0-9-]+")


def load(path, clubs):
    decisions = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if (row.get("scope") != "atlas-portrait" or not KEY.fullmatch(row.get("key", ""))
                    or row.get("club_id") not in clubs or not row.get("name")
                    or row.get("action") not in {"link", "hold", "missing-map-id"}):
                raise ValueError("Invalid portrait decision")
            if row["action"] == "link":
                if row.get("status") not in {"confirmed", "probable"} or not row.get("player_id"):
                    raise ValueError("Invalid portrait link")
            elif row.get("player_id") or row.get("birth_date"):
                raise ValueError("Unexpected player on unresolved decision")
            decisions[row["key"]] = row
    return decisions


def verified_registrations(decisions, fixtures, profiles, events, as_of):
    """Replay a missing native observation through the usual allocator, never from the log alone."""
    games = {str(f["id"]): f for f in fixtures}
    for row in decisions.values():
        if row["action"] != "missing-map-id":
            continue
        evidence = row.get("evidence", {}).get("native", {})
        game = games.get(evidence.get("fixture"))
        if not game or game.get("error"):
            continue
        day = game["kickoff"][:10]
        club = row["club_id"]
        if (day > as_of or day != evidence.get("date") or game["home"] == game["away"]
                or {game["home"], game["away"]} != {club, evidence.get("opp")}):
            continue
        side = (game.get("sheet") or {}).get(club, [])
        pid = evidence.get("id")
        if type(pid) is not int or pid <= 0 or pid in profiles:
            continue
        names = [name for source, name in side if source == pid]
        if names != [evidence.get("name")] or sum(name == names[0] for _, name in side) != 1:
            continue
        kit = (game.get("kit") or {}).get(club, [])
        shirts = [item for item in kit if item[2] and item[2] == evidence.get("shirt")]
        if len(shirts) != 1 or shirts[0][0] != names[0]:
            continue
        profiles[pid] = {"name": names[0], "position": shirts[0][1]}
        events.add((day, pid, club, "line-up"))


def canonical(people, key):
    seen = set()
    while key in people and key not in seen:
        seen.add(key)
        if not people[key].get("merged_into"):
            return key
        key = people[key]["merged_into"]
    raise ValueError("Missing or cyclic portrait identity")


def folded(name):
    return " ".join(fold_name_text(name or "").casefold().split())


def apply(decisions, people, by_feed):
    """Apply after automatic matching. Portrait choices must not become global spellings or transfers."""
    index = defaultdict(set)
    wanted = {row["club_id"] for row in decisions.values() if row["action"] == "missing-map-id"}
    for key, person in people.items():
        if person.get("status") != "confirmed" or person.get("merged_into"):
            continue
        for spell in person.get("clubs", []):
            if spell["club"] in wanted and spell["status"] == "confirmed":
                index[spell["club"], folded(person["name"])].add(key)

    result = {}
    for scope, row in decisions.items():
        if row["action"] == "hold":
            result[scope] = {"status": "review"}
            continue
        if row["action"] == "link":
            key = canonical(people, row["player_id"])
            if row.get("birth_date"):
                people[key]["date_of_birth"] = date.fromisoformat(row["birth_date"]).isoformat()
            result[scope] = {"id": key, "status": row["status"]}
            continue
        ev = row.get("evidence", {})
        native = ev.get("native", {}).get("id")
        if native is not None:
            if type(native) is not int or native <= 0:
                raise ValueError("Invalid native portrait reference")
            if native in by_feed:
                key = canonical(people, by_feed[native])
                result[scope] = {"id": key, "status": "confirmed"}
                continue
            result[scope] = {"status": "unmapped"}
            continue
        day = date.fromisoformat(ev.get("appearance", {}).get("date", row["date"])[:10]).isoformat()
        club = row["club_id"]
        choices = {k for k in index[club, folded(row["name"])]
                   if any(s["club"] == club and s["status"] == "confirmed" and s["from"] <= day
                          and (not s.get("to") or day <= s["to"]) for s in people[k]["clubs"])}
        if len(choices) == 1:
            result[scope] = {"id": choices.pop(), "status": "probable"}
        else:
            result[scope] = {"status": "review" if choices else "unmapped"}
    return result


def counts(result):
    return dict(Counter(row["status"] for row in result.values()))
