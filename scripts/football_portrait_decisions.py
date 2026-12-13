"""Replay the private, append-only identity decision ledger."""
from collections import Counter, defaultdict
from datetime import date
import json
import re

from player_name_matching import fold_name_text

KEY = re.compile(r"atlas-portrait/[0-9]{4}-[0-9]{2}/[a-z0-9-]+/[a-z0-9-]+")


def load(path, clubs):
    decisions, links = {}, {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("scope") == "player-source-link":
                links[load_player_link(row, clubs)] = row
                continue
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
    return decisions, links


def load_player_link(row, clubs):
    source = row.get("source")
    source_id = row.get("source_id", "")
    source_patterns = {"pitchapi": r"p_[A-Za-z0-9]+", "statshub": r"[0-9]+"}
    names = row.get("spellings")
    reviews = row.get("review_keys")
    if (source not in source_patterns or not isinstance(source_id, str)
            or not re.fullmatch(source_patterns[source], source_id)
            or row.get("club_id") not in clubs
            or not re.fullmatch(r"IMP-[0-9]{6}", row.get("player_id", ""))
            or not isinstance(names, list) or not names
            or not all(isinstance(n, str) and n.strip() and n == n.strip() for n in names)
            or not isinstance(reviews, list) or not all(isinstance(k, str) for k in reviews)):
        raise ValueError("Invalid player source decision")
    if source == "pitchapi":
        valid_reviews = reviews == ["pitchapi-player/" + source_id]
    else:
        valid_reviews = reviews and all(re.fullmatch(r"prop-player/[0-9a-f]{64}", k) for k in reviews)
    if not valid_reviews or date.fromisoformat(row["date"]).isoformat() != row["date"]:
        raise ValueError("Invalid player source decision review or date")
    return source, source_id


def apply_player_links(decisions, people, review, as_of):
    """Apply approved source IDs and scoped spellings after both automatic matchers."""
    owner = "identity-decisions"
    active = {key: row for key, row in decisions.items() if row["date"] <= as_of}
    if not active:
        return
    owners = defaultdict(set)
    for pid, person in people.items():
        for source in ("pitchapi", "statshub"):
            pair = source, str(person["ids"].get(source, ""))
            if pair in active:
                owners[pair].add(pid)

    for (source, source_id), decision in active.items():
        pid = canonical(people, decision["player_id"])
        person = people[pid]
        club, day = decision["club_id"], decision["date"]
        names = decision["spellings"]
        if person.get("status") != "confirmed" or not any(
            s["club"] == club and s["status"] == "confirmed"
            and s["from"] <= day and (not s.get("to") or s["to"] >= day)
            for s in person.get("clubs", [])
        ):
            raise ValueError("Player source decision lacks a confirmed dated club")

        for previous in owners[source, source_id] - {pid}:
            other = people[previous]
            if str(other["ids"].get(source, "")) != source_id:
                continue
            linked = other.get("links", {}).get(source, {})
            if not linked.get("automatic") and linked.get("managed_by") != owner:
                raise ValueError("Player source decision conflicts with an independent manual link")
            other["ids"].pop(source)
            other.get("links", {}).pop(source, None)
            other["spellings"] = [
                s for s in other.get("spellings", [])
                if not (s.get("source") == source and s.get("club") == club and s.get("text") in names
                        and (s.get("automatic") or s.get("managed_by") == owner))
            ]

        current = person.get("links", {}).get(source, {})
        if (source in person["ids"] and str(person["ids"][source]) != source_id
                and not current.get("automatic")):
            raise ValueError("Player source decision conflicts with an independent manual link")
        person["ids"][source] = source_id
        person.setdefault("links", {})[source] = dict(
            status="confirmed", rule="admin", automatic=False, managed_by=owner)
        for name in dict.fromkeys(names):
            spellings = person.setdefault("spellings", [])
            same = [s for s in spellings if s.get("source") == source and s.get("text") == name
                    and s.get("club") == club]
            spellings[:] = [s for s in spellings if s not in same]
            spellings.append(dict(text=name, source=source, club=club, status="confirmed", rule="admin",
                                  automatic=False, managed_by=owner,
                                  first_seen=min([day, *(s.get("first_seen") or day for s in same)]),
                                  last_seen=max([day, *(s.get("last_seen") or day for s in same)])))

        for key in decision["review_keys"]:
            item = review.get(key)
            if item is None:
                continue
            compatible = (item.get("kind") == "pitchapi-player" if source == "pitchapi" else
                          item.get("kind") == "statshub-player" and item.get("club") == club
                          and item.get("text") in names and item.get("source_ids") == [source_id])
            if compatible:
                item.update(status="resolved", resolution="manual", resolved_at=day, resolved_player=pid)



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
