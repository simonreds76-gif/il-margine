"""Compare complete, independently confirmed starting XIs for the same fixture."""
from __future__ import annotations

import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path

from goalscorer_penalty_utils import best_name_match
from identity_map import IdentityMap, fold as identity_fold

AGREED, DIFFERENT, BOARD_ONLY, SHEET_ONLY, FEED_ONLY, NEITHER = (
    "agreed", "different", "board_only", "sheet_only", "feed_only", "neither"
)
SIDES = ("home", "away")
FEED_SHEETS_FILE = "data/goalscorer/feed-event-lineups.json"
STATSHUB_SHEETS_FILE = "data/goalscorer/statshub-upcoming-lineups.json"
HUB_ONLY = "statshub_only"
SHEET_SOURCES = ("PitchAPI", "private feed", "StatsHub")


def _fold(value):
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "")).lower() if c.isalnum())


def _kickoff(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.utcoffset() is not None else None
    except ValueError:
        return None


def _key(league, home, away):
    return (league, _fold(home), _fold(away))


def sheets_by_fixture(saved):
    sheets = {}
    for entry in (saved or {}).get("fixtures", []):
        if entry.get("home_team") and entry.get("away_team"):
            key = _key(entry.get("league"), entry["home_team"], entry["away_team"])
            sheets.setdefault(key, []).append(entry)
    return sheets


def sheet_for(sheets, league, fixture):
    key = _key(league, fixture.get("home_team"), fixture.get("away_team"))
    kickoff = _kickoff(fixture.get("kickoff_utc"))
    if not kickoff:
        return None
    matches = [entry for entry in (sheets or {}).get(key, [])
               if (time := _kickoff(entry.get("time_utc"))) and abs(time - kickoff) <= timedelta(minutes=5)
               and entry.get("fixture_id") in (None, fixture.get("fixture_id"))]
    return matches[0] if len(matches) == 1 else None


def complete_xi(names):
    keys = {_fold(name) for name in names}
    return len(names) == len(keys) == 11 and "" not in keys


def _sheet_players(sheet):
    return {side: [player.get("name") for player in ((sheet or {}).get(side) or {}).get("starters") or []]
            for side in SIDES}


def _confirmed_sheet(sheet, players):
    return all(((sheet or {}).get(side) or {}).get("confirmed") is True
               and str(sheet[side].get("type") or "").lower() not in {"predicted", "expected", "provisional"}
               and complete_xi(players[side]) for side in SIDES)


def _board_players(fixture):
    return {side: fixture.get(side + "_players") or [] for side in SIDES}


def load_identities(root):
    path = Path(root) / "data/identity/map.json.gz"
    try:
        return IdentityMap.load(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, EOFError):
        print("::warning::Starter identity map unavailable; using name matching.")
        return None


def _dated_squad(identity, club, day):
    if not club or not day:
        return {}
    return {key: row for key, row in identity.data["players"].items()
            if row.get("status") == "confirmed" and not row.get("merged_into")
            and any(spell.get("club") == club and spell.get("status") == "confirmed"
                    and spell["from"] <= day <= (spell.get("to") or day)
                    for spell in row.get("clubs", []))}


def _unique_short_form(name, squad, observed):
    matches = set()
    for person, row in squad.items():
        for label in {identity_fold(row.get("name")), identity_fold(row.get("short_name"))} - {""}:
            # An abbreviated name must fit one member of the dated club squad.
            # To extend a registered short name, the short form and exactly one
            # expansion must also occur among the confirmed sheets.
            if label.startswith(name + " ") or (
                name.startswith(label + " ") and label in observed
                and {value for value in observed if value.startswith(label + " ")} == {name}
            ):
                matches.add(person)
    return next(iter(matches)) if len(matches) == 1 else None


def _source_identities(identity, fixture, pitch, sources, statshub=None):
    maps = {source: {side: {} for side in SIDES} for source in sources}
    if identity is None:
        return maps
    day = str(fixture.get("match_date") or fixture.get("kickoff_utc") or "")[:10]
    for side in SIDES:
        pitch_side = ((pitch or {}).get(side) or {})
        club_match = identity.lookup_public({"kind": "clubs", "name": fixture.get(side + "_team")})
        hub_side = ((statshub or {}).get(side) or {})
        for provider, provider_side in (("pitchapi", pitch_side), ("statshub", hub_side)):
            if not club_match and provider_side.get("team_id"):
                club_match = identity.lookup_public({"kind": "clubs", "source": provider,
                                                     "source_id": provider_side["team_id"]})
        club = (club_match or {}).get("id")
        squad = _dated_squad(identity, club, day)
        if not squad:
            continue
        provider_rows = {"PitchAPI": ("pitchapi", pitch_side), "StatsHub": ("statshub", hub_side)}
        provider_ids = {label: (provider, {row["name"]: row.get("id") for row in rows.get("starters") or []})
                        for label, (provider, rows) in provider_rows.items()}
        observed = {identity_fold(name) for names in sources.values() for name in names[side]}
        for source, names in sources.items():
            for name in names[side]:
                by_name = identity.lookup({"kind": "players", "name": name, "club": club,
                                           "date": day, "mode": "live"}) or {}
                provider, native_ids = provider_ids.get(source, (None, {}))
                provider_id = native_ids.get(name)
                by_id = identity.lookup({"kind": "players", "source_id": provider_id,
                                         "source": provider, "mode": "live"}) if provider_id else None
                eligible = {match.get("id") for match in (by_name, by_id or {})} & squad.keys()
                if by_id and by_id.get("status") == "confirmed" and by_id.get("id") in eligible:
                    maps[source][side][name] = by_id["id"]
                elif len(eligible) == 1:
                    maps[source][side][name] = next(iter(eligible))
                elif not eligible:
                    person = _unique_short_form(identity_fold(name), squad, observed)
                    if person:
                        maps[source][side][name] = person
    return maps


def _unmatched(left, right, left_ids=None, right_ids=None):
    left_ids, right_ids = left_ids or {}, right_ids or {}
    left = {_fold(name): name for name in left}
    right = {_fold(name): name for name in right}

    def by_id(names, ids):
        counts = Counter(ids.get(name) for name in names.values())
        return {ids[name]: key for key, name in names.items() if name in ids and counts[ids[name]] == 1}

    def compatible(a, b):
        return not (left_ids.get(a) and right_ids.get(b) and left_ids[a] != right_ids[b])

    left_people, right_people = by_id(left, left_ids), by_id(right, right_ids)
    for person in left_people.keys() & right_people.keys():
        del left[left_people[person]], right[right_people[person]]
    # Reserve unambiguous folded matches before trying legacy name aliases.
    for key in left.keys() & right.keys():
        if compatible(left[key], right[key]):
            del left[key], right[key]
    matches = set()
    for name in left.values():
        match = best_name_match(name, [other for other in right.values() if compatible(name, other)],
                                minimum_score=82)
        if match and best_name_match(match, [other for other in left.values() if compatible(other, match)],
                                     minimum_score=82) == name:
            matches.add(match)
    return len(left) - len(matches)


def _difference(left, right, left_ids=None, right_ids=None):
    return sum(_unmatched(left[side], right[side], (left_ids or {}).get(side),
                          (right_ids or {}).get(side)) for side in SIDES)


def matching_sides(fixture, sheet, source, identities=None):
    players = {"board": _board_players(fixture), source: _sheet_players(sheet)}
    ids = _source_identities(identities, fixture, sheet if source == "PitchAPI" else None, players)
    return {side for side in SIDES if complete_xi(players["board"][side])
            and not _unmatched(players["board"][side], players[source][side],
                               ids["board"][side], ids[source][side])}


def differing(fixture, sheet):
    return _difference(_board_players(fixture), _sheet_players(sheet))


def confirmed_sources(pitch, feed, statshub=None):
    """One vote per source, with two complete and explicitly confirmed XIs."""
    sheets = dict(zip(SHEET_SOURCES, (pitch, feed, statshub)))
    return {source: sheet for source, sheet in sheets.items()
            if _confirmed_sheet(sheet, _sheet_players(sheet))}


def consensus(fixture, pitch, feed=None, statshub=None, *, identities=None):
    """Return the verdict, all confirmed conflicts, and the agreed replacement sheet."""
    sheets = confirmed_sources(pitch, feed, statshub)
    if len(sheets) < 2:
        lone = next(iter(sheets), None)
        return dict(zip(SHEET_SOURCES, (SHEET_ONLY, FEED_ONLY, HUB_ONLY))).get(lone, NEITHER), [], None
    sources = {source: _sheet_players(sheet) for source, sheet in sheets.items()}
    sources["board"] = _board_players(fixture)
    ids = _source_identities(identities, fixture, pitch, sources, statshub)
    conflicts, agreed = [], None
    for left, right in combinations(sheets, 2):
        if count := _difference(sources[left], sources[right], ids[left], ids[right]):
            conflicts.append((left, right, count))
        elif agreed is None:
            agreed = left
    if agreed is None:
        return DIFFERENT, conflicts, None
    board_players = sources["board"]
    keep_board = (all(complete_xi(names) for names in board_players.values())
                  and not _difference(board_players, sources[agreed], ids["board"], ids[agreed]))
    return AGREED, conflicts, None if keep_board else sheets[agreed]


def pitch_shape(starters, formation):
    """(formation, starters with line_index and slot_index) for an eleven from the match data, else None.

    Position codes rise from goal to attack (11 keeper, 3x back line, 5x wing-back, 6x to 8x midfield, 10x attack),
    and their last digit runs from the right flank (2) to the left (8). Players are taken in code order and cut into
    the reported lines, so wing-backs join a back five; the left flank comes first in each line. Without a reported
    formation the lines are read from the codes' bands."""
    if len(starters) != 11 or any(not isinstance(p.get("pos"), int) for p in starters):
        return None
    keeper = [p for p in starters if p["pos"] < 20]
    field = sorted((p for p in starters if p["pos"] >= 20), key=lambda p: p["pos"])
    if len(keeper) != 1:
        return None
    band = lambda pos: 10 if pos >= 100 else pos // 10
    try:
        counts = [int(n) for n in str(formation or "").split("-") if n.strip()]
    except ValueError:
        counts = []
    if not counts:
        counts = [sum(1 for p in field if band(p["pos"]) == b) for b in sorted({band(p["pos"]) for p in field})]
    if len(counts) < 2 or sum(counts) != 10 or min(counts) < 1:
        return None
    placed, start = [dict(keeper[0], line_index=-1, slot_index=0)], 0
    for line, size in enumerate(counts):
        group = sorted(field[start:start + size], key=lambda p: (-(p["pos"] % 10), p["pos"]))
        placed += [dict(p, line_index=line, slot_index=slot) for slot, p in enumerate(group)]
        start += size
    return "-".join(map(str, counts)), placed


def with_sheet_positions(fixture, sheet, sides):
    """Fill pitch positions on a confirmed board eleven from a PitchAPI sheet with the same names.

    The board keeps its own names, order and roles. A side is filled only when none of its starters
    has a position yet, every board name matches one sheet name and the sheet gives a full set of codes."""
    updated = dict(fixture)
    for side in sides:
        starters = fixture.get(side + "_starters") or []
        rows = ((sheet or {}).get(side) or {}).get("starters") or []
        if len(starters) != 11 or any(p.get("line_index") not in (None, -1) or p.get("slot_index") is not None
                                      for p in starters if p.get("role_group") != "GK"):
            continue
        codes = {r.get("name"): r.get("pos") for r in rows if r.get("name")}
        if len(codes) != 11:
            continue
        # Exact (accent-blind) name first, then the same ambiguity-rejecting matcher the board uses.
        pairs, free = {}, set(codes)
        for p in starters:
            exact = [n for n in free if _fold(n) == _fold(p.get("name"))]
            match = exact[0] if len(exact) == 1 else best_name_match(p.get("name") or "", sorted(free))
            if match is None:
                break
            pairs[p["name"]] = match
            free.discard(match)
        if len(pairs) != 11:
            continue
        shape = pitch_shape([dict(name=p["name"], pos=codes[pairs[p["name"]]]) for p in starters],
                            sheet[side].get("formation"))
        if not shape:
            continue
        spots = {p["name"]: p for p in shape[1]}
        updated[side + "_starters"] = [dict(p, position_id=spots[p["name"]]["pos"], line_index=spots[p["name"]]["line_index"],
                                            slot_index=spots[p["name"]]["slot_index"], position_source="PitchAPI")
                                       for p in starters]
        # The shape must match the positions drawn on the pitch.
        updated[side + "_formation"] = shape[0]
    return updated


def compare(fixture, sheet):
    """Legacy pricing comparison for callers without a three-source board verdict."""
    players, sheet_players = _board_players(fixture), _sheet_players(sheet)
    board_confirmed = (fixture.get("lineup_type") == "standard"
                       and all(complete_xi(names) for names in players.values())
                       and all(fixture.get(side + "_status") in (None, "Confirmed Lineup") for side in SIDES))
    sheet_confirmed = _confirmed_sheet(sheet, sheet_players)
    if board_confirmed and sheet_confirmed:
        return DIFFERENT if _difference(players, sheet_players) else AGREED
    return BOARD_ONLY if board_confirmed else SHEET_ONLY if sheet_confirmed else NEITHER


def apply_alternate(fixture, sheet):
    """Put the corroborated XI on the board when the saved names differ."""
    updated = dict(fixture, lineup_type="standard", observed_at=sheet.get("fetched_at") or fixture.get("observed_at"))
    for side in SIDES:
        old_names = fixture.get(side + "_players") or []
        official_names = [row["name"] for row in sheet[side]["starters"]]
        if complete_xi(old_names) and not _unmatched(old_names, official_names):
            continue
        old = {_fold(row.get("name")): row for row in fixture.get(side + "_starters") or []}
        updated[side + "_players"] = official_names
        updated[side + "_starters"] = [
            dict(old.get(_fold(row["name"]), {}), name=row["name"], position_id=row.get("pos"),
                 **({"role_group": "GK"} if row.get("role_group") == "GK"
                    or (type(row.get("pos")) is int and row["pos"] < 20) else {}))
            for row in sheet[side]["starters"]
        ]
        updated[side + "_formation"] = sheet[side].get("formation") or ""
        updated[side + "_subs"] = [row for row in sheet[side].get("subs") or [] if row.get("name")]
        updated["changed_at"] = sheet.get("fetched_at") or fixture.get("changed_at")
    return updated


def summary(verdicts: Counter, players=0, *, disputed=None):
    if disputed is None:
        disputed = verdicts[DIFFERENT]
    return (f"Line-up cross-check: {verdicts[AGREED]} confirmed by at least two sources, "
            f"{disputed} with confirmed disagreement ({players} starters across source pairs), "
            f"{verdicts[SHEET_ONLY]} confirmed only by PitchAPI, {verdicts[FEED_ONLY]} confirmed only by private feed, "
            f"{verdicts[HUB_ONLY]} confirmed only by StatsHub, {verdicts[NEITHER]} with no confirmed source")
