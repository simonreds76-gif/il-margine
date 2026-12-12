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
               if (time := _kickoff(entry.get("time_utc"))) and abs(time - kickoff) <= timedelta(minutes=5)]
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


def _source_identities(identity, fixture, pitch, sources):
    maps = {source: {side: {} for side in SIDES} for source in sources}
    if identity is None:
        return maps
    day = str(fixture.get("match_date") or fixture.get("kickoff_utc") or "")[:10]
    for side in SIDES:
        pitch_side = ((pitch or {}).get(side) or {})
        club_match = identity.lookup_public({"kind": "clubs", "name": fixture.get(side + "_team")})
        if not club_match and pitch_side.get("team_id"):
            club_match = identity.lookup_public({"kind": "clubs", "source": "pitchapi",
                                                 "source_id": pitch_side["team_id"]})
        club = (club_match or {}).get("id")
        squad = _dated_squad(identity, club, day)
        if not squad:
            continue
        pitch_ids = {row.get("name"): row.get("id") for row in pitch_side.get("starters") or []}
        observed = {identity_fold(name) for names in sources.values() for name in names[side]}
        for source, names in sources.items():
            for name in names[side]:
                by_name = identity.lookup({"kind": "players", "name": name, "club": club,
                                           "date": day, "mode": "live"}) or {}
                provider_id = pitch_ids.get(name) if source == "PitchAPI" else None
                by_id = identity.lookup({"kind": "players", "source_id": provider_id,
                                         "source": "pitchapi", "mode": "live"}) if provider_id else None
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


def differing(fixture, sheet):
    return _difference(_board_players(fixture), _sheet_players(sheet))


def consensus(fixture, pitch, feed=None, *, identities=None):
    """Return the verdict, confirmed conflicts (source names and counts), and an alternate XI."""
    players = _board_players(fixture)
    sources = {}
    side_statuses = [fixture.get(side + "_status") for side in SIDES]
    if (fixture.get("lineup_type") == "standard" and all(complete_xi(names) for names in players.values())
            and all(status in (None, "Confirmed Lineup") for status in side_statuses)):
        sources["board"] = players
    for source, sheet in (("PitchAPI", pitch), ("private feed", feed)):
        sheet_players = _sheet_players(sheet)
        if _confirmed_sheet(sheet, sheet_players):
            sources[source] = sheet_players
    if len(sources) < 2:
        lone = next(iter(sources), None)
        return {"board": BOARD_ONLY, "PitchAPI": SHEET_ONLY, "private feed": FEED_ONLY, None: NEITHER}[lone], [], None
    ids = _source_identities(identities, fixture, pitch, sources)
    conflicts = []
    for (left_name, left), (right_name, right) in combinations(sources.items(), 2):
        if count := _difference(left, right, ids[left_name], ids[right_name]):
            conflicts.append((left_name, right_name, count))
    if conflicts:
        return DIFFERENT, conflicts, None
    return AGREED, [], pitch if "board" not in sources else None


def compare(fixture, sheet, feed=None):
    return consensus(fixture, sheet, feed)[0]


def apply_alternate(fixture, sheet):
    """Use the corroborated PitchAPI XI where the board's own sheet is still expected."""
    updated = dict(fixture, lineup_type="standard", observed_at=sheet.get("fetched_at") or fixture.get("observed_at"))
    for side in SIDES:
        old_names = fixture.get(side + "_players") or []
        official_names = [row["name"] for row in sheet[side]["starters"]]
        if complete_xi(old_names) and not _unmatched(old_names, official_names):
            continue
        old = {_fold(row.get("name")): row for row in fixture.get(side + "_starters") or []}
        updated[side + "_players"] = official_names
        updated[side + "_starters"] = [
            dict(old.get(_fold(row["name"]), {}), name=row["name"], position_id=row.get("pos"))
            for row in sheet[side]["starters"]
        ]
        updated[side + "_formation"] = sheet[side].get("formation") or ""
        updated[side + "_subs"] = [row for row in sheet[side].get("subs") or [] if row.get("name")]
        updated["changed_at"] = sheet.get("fetched_at") or fixture.get("changed_at")
    return updated


def summary(verdicts: Counter, players=0):
    return (f"Line-up cross-check: {verdicts[AGREED]} confirmed by at least two sources, "
            f"{verdicts[DIFFERENT]} with confirmed disagreement ({players} starters across source pairs), "
            f"{verdicts[BOARD_ONLY]} confirmed only by the board's source, "
            f"{verdicts[SHEET_ONLY]} confirmed only by PitchAPI, {verdicts[FEED_ONLY]} confirmed only by private feed, "
            f"{verdicts[NEITHER]} with no confirmed source")
