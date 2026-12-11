"""Corroborate a Paddy Power spelling on independent verified team sheets."""
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
import re

from football_identity_names import valid_text
from football_identity_review import fingerprint


@lru_cache(maxsize=32768)
def words(text):
    if any(not (c.isalpha() or c.isspace() or c in "-'’.") for c in text):
        return ()
    tokens = re.findall(r"[^\W_]+", text.replace("’","").replace("'",""))
    if {"and","or","to","each","shots","score","assists"}.intersection(tokens):
        return ()
    return tuple("junior" if token=="jr" else token for token in tokens)


def similar(a, b, minimum):
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= minimum


def given_matches(a,b):
    if a[0]!=b[0]:
        return False
    if a==b or min(len(a),len(b))==1:
        return True
    return (min(len(a),len(b))>=3 and (a.startswith(b) or b.startswith(a))) or similar(a,b,0.78)


@lru_cache(maxsize=65536)
def near(a, b):
    """Full spelling, initial and surname, common shortened forms, or a close typo."""
    x, y = words(a), words(b)
    if not x or not y:
        return False
    if sorted(x) == sorted(y):
        return True
    if len(x) == 1 or len(y) == 1:
        return x[-1] == y[-1] and len(x[-1]) >= 4
    short,long = sorted((x,y),key=len)
    # Some sheets omit a second surname. Require the retained surname in full.
    if len(short)==2 and len(long)>2 and len(short[-1])>=3 and short[-1] in long[1:-1]:
        return given_matches(short[0],long[0])
    if x[-1] != y[-1] and not (x[-1][0] == y[-1][0] and similar(x[-1], y[-1], 0.80)):
        return False
    if not given_matches(x[0],y[0]):
        # Shared full surname and a spelled-out second given name, or its sheet initial.
        return (len(short)==2 and len(short[0])>=3 and len(long)>2 and short[-1]==long[-1]
                and any(short[0]==token or (len(long[0])==1 and token==short[0][0]) for token in long[1:-1]))
    # Initial and last name, allowing omitted middle names. If both quote extra names,
    # require that those tokens agree (an initial may expand to its full token).
    return len(x) == 2 or len(y) == 2 or (len(x)==len(y) and all(
        u == v or (min(len(u),len(v))==1 and u[0]==v[0]) for u,v in zip(x[1:-1],y[1:-1])))


def corroborate(people, results, catalog, native_ids, blocked, fold):
    paddy = "paddy-power"
    targets = defaultdict(set)       # Across clubs, including contradictory sheets.
    player_spellings = defaultdict(set)
    support = defaultdict(dict)     # One observation per native fixture, not per quote.
    proposals = []
    native_names = {native:fold(people[pid]["name"]) for native,pid in native_ids.items()
                    if pid and valid_text(people[pid].get("name"))}

    def matches(label,native,text):
        sheet_label = fold(text)
        if near(label,sheet_label):
            return True
        # A shortened sheet spelling can retain just one name (including a mononym).
        # The independently identified player's full map name must then match the quote exactly.
        return (label==native_names.get(native) and
                any(len(token)>=4 and token in words(label) for token in words(sheet_label)))
    for pid, person in people.items():
        for s in person.get("spellings", []):
            if s.get("source") == paddy and s.get("status") in {"confirmed","probable"}:
                # These links are replayed from their underlying observations on every run.
                if s.get("managed_by") == "prop-names" and s.get("rule") in {
                        "repeated-near-match", "fixture-compatible-name", "fixture-name-shirt", "fixture-name-position"}:
                    continue
                label = fold(s["text"])
                player_spellings[pid].add(label)
                targets[label].add(pid)

    for r in results:
        if r["source"] != paddy or not valid_text(r["name"]):
            continue
        label = fold(r["name"])
        if r["player"]:
            targets[label].add(r["player"])
            player_spellings[r["player"]].add(label)
            continue
        f = catalog.get((r["kickoff"],r["home"],r["away"])) or {}
        sheet = f.get("sheet")
        if not sheet or f.get("error") or r.get("error"):
            continue
        if r["reason"] != "absent-from-sheet":
            # A held exact match cannot be silently reassigned to a near candidate.
            if any(fold(text)==label for side in sheet.values() for _,text in side):
                targets[label].add(None)
            continue
        hits = [(native,club) for club,side in sheet.items() for native,text in side
                if matches(label,native,text)]
        targets[label].update(native_ids.get(native) for native,_ in hits)
        if len(hits) != 1:
            if hits:
                targets[label].add(None)
            continue
        native,club = hits[0]
        pid = native_ids.get(native)
        if not pid or r.get("club") not in (None,club) or any(
                n==native for c,side in sheet.items() if c!=club for n,_ in side):
            targets[label].add(None)
            continue
        if (fingerprint(pid,"spelling",paddy,r["name"],club) in blocked
                or people[pid].get("links",{}).get(paddy,{}).get("status") == "review"):
            targets[label].add(None)
            continue
        key = (label,pid,club)
        support[key][str(f["id"])] = r["kickoff"]
        proposals.append((r,key))

    eligible = {key for key, games in support.items()
                if len(games)>=3 and targets[key[0]]=={key[1]}}
    for label,pid,club in eligible:
        player_spellings[pid].add(label)
    evidence = {}
    for label,pid,club in eligible:
        if player_spellings[pid] != {label}:
            continue
        games = support[label,pid,club]
        ordered = sorted(games,key=lambda ref:(games[ref],ref))
        evidence[label,pid,club] = (ordered,games[ordered[2]])
    for r,key in proposals:
        if key in evidence:
            _,pid,club = key
            ids,when = evidence[key]
            r.update(player=pid,linked_club=club,reason="repeated-near-match",support_fixtures=ids,qualified_at=when)
