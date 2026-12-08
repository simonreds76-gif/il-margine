"""A line-up reads "Confirmed" only when two sources agree.

For each fixture the board's own line-up file for the league is compared with PitchAPI's team sheet
(data/goalscorer/pitchapi-upcoming-lineups.json). Both must call the line-up confirmed and name the same eleven
on each side. When they differ, or only one of them has a confirmed line-up, the board shows it as not yet
confirmed. Only totals are logged, never a name.
"""
from __future__ import annotations

import unicodedata
from collections import Counter

from goalscorer_penalty_utils import best_name_match

AGREED, DIFFERENT, BOARD_ONLY, SHEET_ONLY, NEITHER = "agreed", "different", "board_only", "sheet_only", "neither"
SIDES = ("home", "away")


def _fold(value):
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "")).lower() if c.isalnum())


def _key(league, home, away):
    return (league, _fold(home), _fold(away))


def sheets_by_fixture(saved):
    """{(league, home club, away club): team sheet} from the saved PitchAPI sheets file, by the line-up file's own club names."""
    return {_key(entry.get("league"), entry.get("home_team"), entry.get("away_team")): entry
            for entry in (saved or {}).get("fixtures", []) if entry.get("home_team") and entry.get("away_team")}


def sheet_for(sheets, league, fixture):
    return (sheets or {}).get(_key(league, fixture.get("home_team"), fixture.get("away_team")))


def differing(fixture, sheet):
    """How many of the board's 22 starters the team sheet does not name as starters."""
    missing = 0
    for side in SIDES:
        left = [str(player.get("name") or "") for player in ((sheet or {}).get(side) or {}).get("starters") or []]
        for name in fixture.get(side + "_players") or []:
            exact = next((other for other in left if _fold(other) == _fold(name)), None)
            found = exact or best_name_match(name, left, minimum_score=82)
            if found in left:
                left.remove(found)
            else:
                missing += 1
    return missing


def compare(fixture, sheet):
    """How the two sources stand on one fixture: agreed, different, board_only, sheet_only or neither."""
    board = fixture.get("lineup_type") == "standard" and all(len(fixture.get(side + "_players") or []) == 11 for side in SIDES)
    other = bool(sheet) and all(((sheet.get(side) or {}).get("confirmed") is True
                                 and len((sheet.get(side) or {}).get("starters") or []) == 11) for side in SIDES)
    if board and other:
        return AGREED if differing(fixture, sheet) == 0 else DIFFERENT
    return BOARD_ONLY if board else SHEET_ONLY if other else NEITHER


def summary(verdicts: Counter, players=0):
    """One log line of totals."""
    return (f"Line-up cross-check: {verdicts[AGREED]} confirmed by both sources, {verdicts[DIFFERENT]} where the two differ "
            f"({players} starters), {verdicts[BOARD_ONLY]} confirmed only by the board's source, "
            f"{verdicts[SHEET_ONLY]} confirmed only by PitchAPI, {verdicts[NEITHER]} not confirmed by either")
