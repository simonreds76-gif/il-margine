"""Identify a player on two confirmed team sheets for one kickoff and ordered pair of clubs."""
from collections import Counter
from functools import lru_cache

from football_identity_names import folded, valid_text


RULES = ("fixture-name-shirt", "fixture-name-position", "fixture-name", "fixture-shirt-compatible-name")


def number(value):
    text = str(value).strip()
    if not text.isascii() or not text.isdecimal():
        return None
    try:
        return int(text) or None
    except ValueError:
        return None


def position(value):
    # Only unambiguous formation slots. Generic substitute codes carry no confirmation.
    value = str(value).upper()
    groups = {"G": ("G", "GK", "11"), "D": ("D", "DF", "32", "33", "34", "35", "36", "37", "38"),
              "M": ("M", "MF", "64", "65", "66", "73", "74", "75", "76", "77", "84", "85", "86"),
              "F": ("F", "FW", "103", "104", "105", "106", "107", "115")}
    return next((group for group, values in groups.items() if value in values), None)


@lru_cache(maxsize=32768)
def tokens(name):
    if not valid_text(name):
        return ()
    if name.count(",") == 1:
        surname, given = name.split(",")
        name = given + " " + surname
    return tuple(folded(name).split())


def compatible(left, right):
    if not left or not right:
        return False
    if left[-1] == right[-1] and len(left[-1]) > 1:
        return True
    # An abbreviated name may put the surname first. Consume each token only once.
    short, long = sorted((left, right), key=lambda seq: (len(seq), sum(map(len, seq))))
    if not any(len(t) == 1 for t in short):
        return len(short) == 1 and short[0] == long[-1]
    remaining = list(long)
    for part in sorted(short, key=len, reverse=True):
        match = next((word for word in remaining if word == part or
                      (len(part) == 1 and word.startswith(part))), None)
        if match is None:
            return False
        remaining.remove(match)
    return len(short) >= 2


def decide(game, club, name, shirt, pos):
    """Return matching native IDs, the rule or hold reason, and a unique supporting row."""
    sheet = game.get("sheet") or {}
    if game.get("error") or not all(sheet.get(game.get(side)) for side in ("home", "away")):
        return set(), "unverified-fixture", None
    if club not in (game["home"], game["away"]):
        return set(), "wrong-side", None
    roster = sheet[club]
    extras = game.get("kit", {}).get(club, [])
    starting = {(p, label): role for p, label, role in (game.get("starters") or {}).get(club, [])}
    ids = Counter(pid for team in sheet.values() for pid, _ in team)
    rows = []
    for i, (pid, label) in enumerate(roster):
        role, no = starting.get((pid, label)), None
        if i < len(extras) and extras[i][0] == label:
            _, role, no = extras[i]
        rows.append((pid, label, number(no), position(role)))
    words = tokens(name)
    full = [r for r in rows if words and sorted(tokens(r[1])) == sorted(words)]
    shirts = [r for r in rows if shirt is not None and r[2] == shirt]
    if len(full) > 1:
        return {r[0] for r in full}, "ambiguous-name", None
    if full:
        row, = full
        if len(shirts) == 1 and shirts[0] != row:
            return {row[0], shirts[0][0]}, "conflicting-shirt", None
        rule = ("fixture-name-shirt" if shirts == full else "fixture-name-position"
                if pos and pos == row[3] else "fixture-name")
    elif len(shirts) == 1:
        row, = shirts
        if not compatible(words, tokens(row[1])):
            return set(), "shirt-only", row
        rule = "fixture-shirt-compatible-name"
    else:
        return set(), "no-unique-sheet-match", None
    if row[0] is None:
        return set(), "missing-native-id", None
    if ids[row[0]] != 1:
        return set(), "duplicate-native-id", None
    return {row[0]}, rule, row


def evidence(when, ref, side, label, native_name, home, away, shirt, role, dob, native_shirt, native_role):
    return dict(fixture=ref, kickoff=when, side=side, source_name=label, native_name=native_name,
                source_home=home, source_away=away, source_shirt=shirt or None, source_position=role or None,
                source_dob=dob or None, native_shirt=native_shirt or None, native_position=native_role or None)


def rotated_observation(proof):
    home, away = proof["source_home"], proof["source_away"]
    tid = home if proof["side"] == "home" else away
    day = proof["kickoff"][:10]
    return (tid, home, away, day, day, proof["source_name"], proof.get("source_dob") or "", True,
            proof["kickoff"], proof.get("source_shirt"), proof.get("source_position"), False)


def propose(observations, catalog, team_ids, index, duplicate_games, player_alias, log_names):
    """Pool exact-sheet evidence across fixtures and hold conflicting targets before claiming an ID."""
    sheet_choices, dated, hits, holds = set(), set(), [], set()
    missing, witnesses = set(), []
    paired = False
    for obs in observations:
        tid, home, away, day, _, spelling, dob, on_sheet, kickoff, shirt, role, duplicate = obs
        club = team_ids.get(tid)
        if on_sheet:
            home_club, away_club = team_ids.get(home), team_ids.get(away)
            if not kickoff or not home_club or not away_club or home_club == away_club:
                continue
            game = catalog.get((kickoff, home_club, away_club))
            if not game or not (game.get("error") or game.get("sheet")):
                continue
            paired = True
            if duplicate or (kickoff, home, away) in duplicate_games:
                holds.add("ambiguous-source-fixture-or-player")
                continue
            natives, rule, row = decide(game, club, spelling, shirt, role)
            keys = {index.feed[n] for n in natives if n in index.feed and index.compatible(index.feed[n], dob)}
            sheet_choices.update(keys)
            if any(n is not None and n not in index.feed for n in natives):
                holds.add("unmapped-or-held-player")
            if rule in RULES and len(keys) == 1:
                key, = keys
                hits.append((RULES.index(rule), kickoff, game["id"], "home" if tid == home else "away",
                             spelling, row[1], home, away, shirt or 0, role or "", dob, row[2] or 0, row[3] or ""))
            elif rule in {"no-unique-sheet-match", "missing-native-id", "unverified-fixture"}:
                missing.add(rule)
            else:
                holds.add(rule if rule not in RULES else "unmapped-or-held-player")
                if rule == "shirt-only":
                    witnesses.append((kickoff, game["id"], "home" if tid == home else "away", spelling, row[1],
                                      home, away, shirt, role or "", dob, row[2], row[3] or ""))
        else:
            names = {spelling, player_alias.get(spelling, spelling)}
            names.update(log_names)
            dated.update(index.dated(club, day, {folded(n) for n in names}, dob))
    if not paired:
        return (dated, "probable", "name-club-date"), None, None
    if holds or len(sheet_choices) != 1 or not hits:
        if "shirt-only" in holds:
            reason = "shirt-only"
        elif holds:
            reason = min(holds)
        else:
            reason = "conflicting-fixture-candidates" if hits else min(missing, default="no-unique-sheet-match")
        proof = evidence(*min(witnesses)) if witnesses else None
        return (sheet_choices, "review", reason), proof, reason
    rank, *support = min(hits)
    rule = RULES[rank]
    proof = evidence(*support)
    status = "confirmed" if rule in ("fixture-name-shirt", "fixture-name-position") else "probable"
    return (sheet_choices, status, rule), proof, None
