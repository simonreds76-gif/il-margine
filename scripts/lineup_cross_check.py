"""Compare complete, independently confirmed starting XIs for the same fixture."""
from __future__ import annotations

import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations

from goalscorer_penalty_utils import best_name_match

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


def _unmatched(left, right):
    # Reserve exact matches before trying aliases, independent of the published order.
    left = {_fold(name): name for name in left}
    right = {_fold(name): name for name in right}
    for key in left.keys() & right.keys():
        del left[key], right[key]
    matches = set()
    for name in left.values():
        match = best_name_match(name, right.values(), minimum_score=82)
        if match and best_name_match(match, left.values(), minimum_score=82) == name:
            matches.add(match)
    return len(left) - len(matches)


def _difference(left, right):
    return sum(_unmatched(left[side], right[side]) for side in SIDES)


def differing(fixture, sheet):
    return _difference(_board_players(fixture), _sheet_players(sheet))


def consensus(fixture, pitch, feed=None):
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
    conflicts = []
    for (left_name, left), (right_name, right) in combinations(sources.items(), 2):
        if count := _difference(left, right):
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
