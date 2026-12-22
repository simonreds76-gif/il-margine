"""Replay the private, append-only identity decision ledger."""
from collections import Counter, defaultdict
from datetime import date, datetime
import json
import re

from player_name_matching import fold_name_text

KEY = re.compile(r"atlas-portrait/[0-9]{4}-[0-9]{2}/[a-z0-9-]+/[a-z0-9-]+")


def load(path, clubs):
    decisions, links, fixtures = {}, {}, []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("scope") == "worldcup-registration":
                # The registry and map validate these together against the saved rosters.
                continue
            if row.get("scope") == "fixture-starter":
                proof = row["evidence"]
                kickoff = datetime.fromisoformat(proof["kickoff"])
                if (row["source"] != "pitchapi" or not re.fullmatch(r"p_[A-Za-z0-9]+", row["source_id"])
                        or not re.fullmatch(r"IMP-[0-9]{6}", row["player_id"])
                        or not re.fullmatch(r"m_[A-Za-z0-9]+", proof["fixture"])
                        or kickoff.utcoffset() is None or kickoff.date().isoformat() != row["date"]
                        or proof["side"] not in ("home", "away") or not proof["reference"]
                        or not re.fullmatch(r"[1-9][0-9]?", proof["shirt"])
                        or row["club_id"] == proof["opponent"]
                        or any(c not in clubs or clubs[c].get("national")
                               for c in (row["club_id"], proof["opponent"]))):
                    raise ValueError("Invalid reviewed fixture starter")
                fixtures.append(row)
                continue
            if row.get("scope") == "fixture-spelling":
                check_fixture_spelling(row, clubs)
                fixtures.append(row)
                continue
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
    return decisions, links, fixtures


def reviewed_starters(rows, people, clubs, matches, as_of):
    """One dated observation per explicit decision, never a new source link or a team override."""
    def linked(record):
        if (record.get("status") == "confirmed" and not record.get("merged_into")
                and record.get("links", {}).get("pitchapi", {}).get("status") == "confirmed"):
            return record.get("ids", {}).get("pitchapi")

    wanted = {r["evidence"]["fixture"] for r in rows}
    by_id = defaultdict(list)
    for game in matches:
        if game.get("id") in wanted:
            by_id[game["id"]].append(game)
    events = set()
    for row in rows:
        proof, pid, club = row["evidence"], row["source_id"], row["club_id"]
        person = people.get(row["player_id"], {})
        native = person.get("ids", {}).get("feed")
        found = by_id[proof["fixture"]]
        if (row["date"] > as_of or len(found) != 1 or linked(person) != pid
                or type(native) is not int or native <= 0):
            continue
        game, side = found[0], proof["side"]
        other = "away" if side == "home" else "home"
        sheets = game.get("lineups") or {}
        teams = {side: linked(clubs[club]), other: linked(clubs[proof["opponent"]])}
        if (game.get("status") != "finished" or game.get("date") != row["date"]
                or game.get("time_utc") != proof["kickoff"]
                or teams[side] == teams[other] or any(
                    not tid or game[s].get("id") != tid or (sheets.get(s) or {}).get("confirmed") is not True
                    or sheets[s].get("team_id", tid) != tid or not sheets[s].get("starters")
                    for s, tid in teams.items())):
            continue
        starters = sheets[side]["starters"]
        listed = [p for s in teams for group in ("starters", "subs")
                  for p in sheets[s].get(group) or [] if p.get("id") == pid]
        if len(listed) != 1 or listed[0] not in starters:
            continue
        name = folded(person.get("name"))
        if (name and folded(listed[0].get("name")) == name
                and [p for p in starters if str(p.get("no")) == proof["shirt"]] == listed):
            events.add((row["date"], native, club, "line-up"))
    return events


def dated_club(person, club, day):
    return person.get("status") == "confirmed" and any(
        spell["club"] == club and spell["status"] == "confirmed" and spell["from"] <= day
        and (not spell.get("to") or day <= spell["to"]) for spell in person.get("clubs", ())
    )


def check_fixture_spelling(row, clubs):
    evidence = row["evidence"]
    day = date.fromisoformat(row["date"])
    kickoff = datetime.fromisoformat(evidence["kickoff"])
    club, opponent = row["club_id"], evidence["opponent"]
    pid = row.get("player_id")
    expected_sources = {"pitchapi", "statshub"} if pid else {"fixture-club-name"}
    spelling = row["spelling"]
    if (club == opponent or any(clubs.get(team, {}).get("status") != "confirmed" for team in (club, opponent))
            or row["source"] not in expected_sources or kickoff.utcoffset() is None or kickoff.date() != day
            or evidence["side"] not in {"home", "away"} or str(day) != row["date"]
            or not isinstance(evidence["fixture"], str) or not evidence["fixture"]
            or not isinstance(evidence["reference"], str) or not evidence["reference"]
            or not isinstance(spelling, str) or not spelling.strip() or len(spelling) > 160
            or spelling.strip() != spelling or any(ord(char) < 32 or char in "/:@" + chr(92) for char in spelling)
            or (pid is not None and not re.fullmatch(r"IMP-[0-9]{6}", pid))):
        raise ValueError("Invalid verified fixture spelling")


def apply_fixture_spellings(decisions, people, clubs, as_of):
    """Promote the evidenced spelling only, without assigning a provider ID or changing a club spell."""
    active = [row for row in decisions if row["date"] <= as_of]
    if not active:
        return
    player_owners = defaultdict(set)
    club_owners = defaultdict(set)
    wanted = {row["club_id"] for row in active if row.get("player_id")}
    for pid, person in people.items():
        if person.get("merged_into") or person.get("status") != "confirmed":
            continue
        scopes = {spell["club"] for spell in person.get("clubs", ()) if spell["status"] == "confirmed"} & wanted
        for club in scopes:
            if person.get("name"):
                player_owners[club, folded(person["name"])].add(pid)
            for spelling in person.get("spellings", ()):
                if spelling["status"] == "confirmed" and spelling.get("club") in {None, club}:
                    player_owners[club, folded(spelling["text"])].add(pid)
    if any(not row.get("player_id") for row in active):
        for cid, club in clubs.items():
            names = [club.get("name"), club.get("short_name")]
            names.extend(row["text"] for row in club.get("spellings", ()) if row["status"] == "confirmed")
            for name in filter(None, names):
                club_owners[folded(name).replace(" ", "")].add(cid)

    for row in active:
        check_fixture_spelling(row, clubs)
        day, club, text, source = (row[key] for key in ("date", "club_id", "spelling", "source"))
        name = folded(text)
        pid = row.get("player_id")
        if pid:
            pid = canonical(people, pid)
            target = people[pid]
            if not dated_club(target, club, day):
                raise ValueError("Verified fixture spelling lacks a confirmed dated club")
            owners = player_owners[club, name]
            if any(key != pid and dated_club(people[key], club, day) for key in owners):
                raise ValueError("Verified fixture spelling conflicts with a confirmed player")
            owners.add(pid)
            scope = {"club": club}
        else:
            target = clubs[club]
            owners = club_owners[name.replace(" ", "")]
            if owners - {club}:
                raise ValueError("Verified fixture spelling conflicts with a confirmed club")
            owners.add(club)
            scope = {}
        spellings = target.setdefault("spellings", [])
        same = [item for item in spellings if item["text"] == text and item.get("source") == source
                and item.get("club") == scope.get("club")]
        promoted = [item for item in spellings if pid and item.get("automatic") and item.get("club") is None
                    and item.get("status") == "probable" and item.get("source") == source and item["text"] == text]
        spellings[:] = [item for item in spellings if item not in same and item not in promoted]
        spellings.append(dict(text=text, source=source, status="confirmed", rule="verified-fixture-decision",
                              automatic=False, managed_by="identity-decisions",
                              first_seen=min([day, *(item.get("first_seen") or day for item in same)]),
                              last_seen=max([day, *(item.get("last_seen") or day for item in same)]), **scope))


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
