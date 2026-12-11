"""Resolve private prop spellings against both clubs at the exact kickoff."""
from collections import Counter, defaultdict
from datetime import datetime, timezone

from football_identity_names import valid_text
from football_identity_review import disputed_keys, fingerprint
from football_pitchapi_fixture import number, position, tokens
from football_prop_repeated import corroborate
from player_name_matching import fold_name_text


FIXTURE_CONFIRMATIONS = {"fixture-name-shirt", "fixture-name-position"}
FIXTURE_LINKS = FIXTURE_CONFIRMATIONS | {"fixture-compatible-name", "verified-sheet"}


def exact(text):
    return " ".join(fold_name_text(text).casefold().split())


def utc(value):
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if t.tzinfo:
            return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, TypeError, AttributeError, OverflowError):
        pass
    return None


class NameIndex:
    def __init__(self, people, squad_dates=None):
        self.native = {}
        self.dated = defaultdict(list)
        for pid, row in people.items():
            usable = row.get("status") == "confirmed" and not row.get("merged_into")
            native = row["ids"].get("feed")
            if native is not None:
                self.native[native] = pid if usable and native not in self.native else None
            # Do not bootstrap from either bookmaker's own probable spellings.
            names = {exact(n) for n in [row.get("name")] + [
                s["text"] for s in row.get("spellings", [])
                if s.get("status") == "confirmed" and s.get("managed_by") != "prop-names"
            ] if valid_text(n)}
            for spell in row.get("clubs", []):
                dates = (squad_dates or {}).get((row["ids"].get("feed"), spell["club"]), ())
                registered = spell["from"] if spell.get("how") == "squad list" else min(
                    (d for d in dates if d >= spell["from"]), default=None)
                for name in names:
                    self.dated[name, spell["club"]].append((spell, pid if usable else None, registered))


def decide(index, game, sheet, text, stated=None):
    kickoff, home, away = game
    if not kickoff or not home or not away or home == away:
        return None, None, "unknown-fixture-clubs"
    if not valid_text(text):
        return None, None, "invalid-name"
    name = exact(text)
    if sheet is not None:
        if not sheet.get(home) or not sheet.get(away):
            return None, None, "invalid-sheet"
        if any(not valid_text(label) for club in (home, away) for _, label in sheet[club]):
            return None, None, "invalid-sheet"
        hits = {(native, club) for club in (home, away) for native, label in sheet[club]
                if valid_text(label) and exact(label) == name}
        if len(hits) != 1:
            return None, None, "ambiguous-sheet-name" if hits else "absent-from-sheet"
        native, club = hits.pop()
        opposite = away if club == home else home
        if native is not None and any(other == native for other, _ in sheet[opposite]):
            return None, None, "invalid-sheet"
        pid = index.native.get(native)
        rule = "verified-sheet"
    else:
        hits = set()
        for club in (home, away):
            for spell, pid, registered in index.dated[name, club]:
                if spell["from"] <= kickoff[:10] and (not spell.get("to") or spell["to"] >= kickoff[:10]):
                    supported = registered and registered <= kickoff[:10] and spell.get("status") == "confirmed"
                    hits.add((pid if supported else None, club))
        if len(hits) != 1:
            return None, None, "ambiguous-dated-name" if hits else "no-dated-name"
        pid, club = hits.pop()
        rule = "dated-registry"
    if not pid:
        return None, None, "unmapped-or-held-player"
    if stated is not None and stated != club:
        return None, None, "source-club-conflict"
    return pid, club, rule


def compatible_name(source, native):
    left, right = Counter(tokens(source)), Counter(tokens(native))
    if not left or not right:
        return False
    if left == right:
        return True
    if not any(len(word) > 1 for word in left.keys() & right.keys()):
        return False
    a, b = sorted((left - right, right - left), key=lambda words: sum(map(len, words.elements())))
    # Expand initials only. A shared surname never overrides a different given name.
    initials = list(a.elements())
    return (bool(initials) and all(len(word) == 1 for word in initials)
            and Counter(initials) == Counter(word[0] for word in b.elements()))


def paddy_fixture_link(index, fixture, row, decision):
    """Require a unique player on the verified teams before weighing independent kit evidence."""
    pid, club, rule = decision
    if rule not in {"verified-sheet", "absent-from-sheet"} or not fixture.get("id"):
        return pid, club, rule, None
    sheet = fixture["sheet"]
    name, stated = row["name"], row.get("club")
    shirt, role = number(row.get("shirt")), position(row.get("position"))
    if pid and not (shirt or role):
        return pid, club, rule, None
    full_name = Counter(tokens(name))
    candidates = [(team, i, native, label) for team, players in sheet.items()
                  for i, (native, label) in enumerate(players)
                  if (Counter(tokens(label)) == full_name if stated is None and not pid
                      else compatible_name(name, label))]
    if not candidates:
        if shirt and stated in sheet and any(number(kit[2]) == shirt for kit in fixture.get("kit", {}).get(stated, [])):
            return None, stated, "shirt-only", None
        return pid, club, rule, None
    if len(candidates) != 1:
        # Preserve the absence count for unsided rows that add no exact spelling evidence.
        if not pid and stated is None:
            return pid, club, rule, None
        return None, stated, "ambiguous-sheet-name", None
    team, i, native, label = candidates[0]
    if stated is not None and stated != team:
        return None, stated, "source-club-conflict", None
    if native is not None and sum(p == native for side in sheet.values() for p, _ in side) != 1:
        return None, team, "invalid-sheet", None
    if not (target := index.native.get(native)):
        return None, team, "unmapped-or-held-player", None

    kit = fixture.get("kit", {}).get(team, [])
    native_role = next((position(pos) for p, text, pos in (fixture.get("starters") or {}).get(team, [])
                        if (p, text) == (native, label)), None)
    native_shirt = None
    if i < len(kit) and kit[i][0] == label:
        native_role = position(kit[i][1]) or native_role
        native_shirt = number(kit[i][2])
    if shirt and native_shirt and shirt != native_shirt:
        return None, team, "conflicting-shirt", None
    if role and native_role and role != native_role:
        return None, team, "conflicting-position", None
    if shirt and native_shirt == shirt and sum(number(kit_row[2]) == shirt for kit_row in kit) == 1:
        rule = "fixture-name-shirt"
    elif role and role == native_role:
        rule = "fixture-name-position"
    elif pid:
        return pid, club, rule, None
    else:
        rule = "fixture-compatible-name"
    proof = dict(fixture=fixture["id"], kickoff=row["kickoff"], side="home" if team == row["home"] else "away",
                 source_name=name, native_name=label, source_shirt=shirt, native_shirt=native_shirt,
                 source_position=role, native_position=native_role)
    return target, team, rule, proof


def fixture_index(fixtures):
    catalog = {}
    for f in fixtures:
        key = (f["kickoff"], f["home"], f["away"])
        if key in catalog and catalog[key] != f:
            catalog[key] = {"error": "ambiguous-fixture"}
        else:
            catalog[key] = f
    return catalog


def match_game(catalog, game):
    return catalog.get(game)


def source_key(row):
    return tuple(row.get(k) for k in ("source", "event", "kickoff", "home", "away", "name", "club", "source_id"))


def apply_names(people, review, names, fixtures, day, squad_dates=None):
    """Replace only our automatic spellings from the full private input history."""
    index = NameIndex(people, squad_dates)
    catalog = fixture_index(fixtures)
    blocked = disputed_keys(review)
    results = []
    owners = defaultdict(set)
    claims = defaultdict(set)
    ids_by_person = defaultdict(set)
    for pid, row in people.items():
        meta = row.get("links", {}).get("statshub", {})
        if meta.get("automatic") and meta.get("managed_by") == "prop-names":
            row["ids"] = {k:v for k,v in row["ids"].items() if k != "statshub"}
            row["links"] = {k:v for k,v in row["links"].items() if k != "statshub"}
        elif row["ids"].get("statshub") is not None:
            sid = str(row["ids"]["statshub"])
            claims["statshub", sid].add(pid)
            ids_by_person[pid].add(sid)
    for row in names:
        source, event, kickoff, home, away, name, stated, sid = source_key(row)
        if source not in {"paddy-power", "statshub"}:
            raise ValueError("Unexpected spelling source")
        game = (kickoff, home, away)
        fixture = match_game(catalog, game) or {}
        pid, club, rule = decide(index, game, fixture.get("sheet"), name, stated)
        error = row.get("error") or fixture.get("error")
        proof = None
        if error:
            pid, club, rule = None, None, error
        elif source == "paddy-power" and fixture.get("sheet") and (row.get("shirt") or row.get("position")):
            pid, club, rule, proof = paddy_fixture_link(index, fixture, row, (pid, club, rule))
        if pid:
            owners[source, exact(name), club].add(pid)
            if sid:
                claims[source, sid].add(pid)
                ids_by_person[pid].add(sid)
        result = dict(row, player=pid, linked_club=club, reason=rule, fixture=fixture.get("id"))
        if proof:
            result["evidence"] = proof
        results.append(result)
    corroborate(people, results, catalog, index.native, blocked, exact)
    fixture_proposals = defaultdict(list)
    for r in results:
        if r["source"] != "paddy-power":
            continue
        if r["player"]:
            owners["paddy-power", exact(r["name"]), r["linked_club"]].add(r["player"])
        elif r["reason"] == "absent-from-sheet":
            fixture = catalog[r["kickoff"], r["home"], r["away"]]
            pid, club, rule, proof = paddy_fixture_link(index, fixture, r, (None, None, r["reason"]))
            if pid:
                fixture_proposals["paddy-power", exact(r["name"]), club].append((r, pid, rule, proof))
            elif rule != r["reason"]:
                r.update(linked_club=club, reason=rule)
    for key, proposals in fixture_proposals.items():
        candidates = {pid for _, pid, _, _ in proposals} | owners[key]
        for r, pid, rule, proof in proposals:
            if len(candidates) == 1:
                r.update(player=pid, linked_club=key[2], reason=rule, evidence=proof)
            else:
                r.update(linked_club=key[2], reason="spelling-collision")
    active = {}
    links = {}
    for r in results:
        pid, club, source, name = r["player"], r["linked_club"], r["source"], r["name"]
        sid = r.get("source_id")
        if pid:
            if sid and (len(claims[source, sid]) > 1 or len(ids_by_person[pid]) > 1):
                r["reason"] = "source-id-collision"
            elif len(owners[source, exact(name), club]) > 1:
                r["reason"] = "spelling-collision"
            elif (fingerprint(pid, "spelling", source, name, club) in blocked or
                  (sid and fingerprint(pid, "id", source, sid) in blocked) or
                  people[pid].get("links", {}).get(source, {}).get("status") == "review"):
                r["reason"] = "disputed-spelling"
            else:
                r["status"] = "confirmed" if r["reason"] in FIXTURE_CONFIRMATIONS else "probable"
                date = r["kickoff"][:10]
                pair = (pid, club, source, name)
                link = links.setdefault(pair, dict(text=name, club=club, source=source, managed_by="prop-names",
                                                   automatic=True, status="probable", first_seen=date,
                                                   last_seen=date, rule=r["reason"]))
                link["first_seen"] = min(link["first_seen"], date)
                link["last_seen"] = max(link["last_seen"], date)
                if r["reason"] == "repeated-near-match" and link["status"] != "confirmed":
                    link.update(support_fixtures=r["support_fixtures"],qualified_at=r["qualified_at"])
                if r["status"] == "confirmed":
                    link.update(status="confirmed", rule=r["reason"], evidence=r["evidence"])
                    link.pop("support_fixtures", None)
                    link.pop("qualified_at", None)
                elif link["status"] != "confirmed":
                    # Keep the weakest rule on a mixed probable spelling. Per-offer evidence is unchanged.
                    order = ("verified-sheet", "fixture-compatible-name", "repeated-near-match", "dated-registry")
                    link["rule"] = max((link["rule"], r["reason"]), key=order.index)
                    if link["rule"] == "fixture-compatible-name" and r.get("evidence"):
                        link["evidence"] = r["evidence"]
                    elif link["rule"] != "fixture-compatible-name":
                        link.pop("evidence", None)
                if source == "statshub" and sid and source not in people[pid]["ids"]:
                    people[pid]["ids"] = dict(people[pid]["ids"], statshub=sid)
                    people[pid]["links"] = {**people[pid].get("links", {}), source:{
                        "status":"probable","rule":"prop-name-club-date","managed_by":"prop-names","automatic":True}}
                continue
        if r["reason"] == "absent-from-sheet":
            r.update(player=None, linked_club=None, status="absent")
            continue
        # The source club or a unique sheet side can group a decision even without a player ID.
        # Keep an unsided spelling together across opponents without assigning it to a club.
        context = r.get("club") or club
        if context is None and r.get("fixture") and not r.get("error"):
            fixture = catalog[(r["kickoff"], r["home"], r["away"])]
            sides = [c for c, roster in (fixture.get("sheet") or {}).items()
                     if any(exact(label) == exact(name) for _, label in roster)]
            if len(sides) == 1:
                context = sides[0]
        r.update(player=None, linked_club=None, status="review")
        group = ("source-club", r.get("scope"), exact(r.get("club_text"))) if context == "unknown" else context
        key = "prop-player/" + fingerprint(group, exact(name))
        item = active.setdefault(key, dict(managed_by="prop-names", sources=set(),
                                            text=name, club=context, fixtures={}, reasons=set(), source_ids=set()))
        item["sources"].add(source)
        item["reasons"].add(r["reason"])
        if sid:
            item["source_ids"].add(sid)
        item["fixtures"][source+"/"+r["event"]] = r["kickoff"]
    for row in people.values():
        if any(s.get("managed_by") == "prop-names" for s in row.get("spellings", [])):
            row["spellings"] = [s for s in row["spellings"] if s.get("managed_by") != "prop-names"]
    for (pid, _, _, _), link in sorted(links.items()):
        people[pid].setdefault("spellings", []).append(link)
    for item in active.values():
        item["sources"] = sorted(item["sources"])
        item["source"] = item["sources"][0] if len(item["sources"]) == 1 else "multiple"
        item["kind"] = "prop-player" if item["source"] == "multiple" else item["source"]+"-player"
        item["reasons"] = sorted(item["reasons"])
        item["reason"] = item["reasons"][0]
        item["source_ids"] = sorted(item["source_ids"])
    sync_reviews(review, active, "prop-names", day)
    return results


def sync_reviews(review, active, owner, day):
    for key, item in active.items():
        old = review.setdefault(key, {"status": "review"})
        if old.get("resolution") == "source-corrected":
            old.update(status="review")
            old.pop("resolution")
            old.pop("resolved_at", None)
        old.update(item)
    for key, old in review.items():
        if old.get("managed_by") == owner and key not in active and old.get("status") != "resolved":
            old.update(status="resolved", resolution="source-corrected", resolved_at=day)
