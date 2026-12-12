#!/usr/bin/env python3
"""
Settle matchday shortlist value-bets against actual corner results.

Reads all value-bets-{date}.csv files from data/shortlist/, matches each bet
against actual corner results in data/corners-ou/historical/, and writes:

  data/shortlist/settled-pnl.csv          — all bets with result + running P&L
  data/shortlist/corners-live-pnl.txt     — human-readable P&L report

Matching uses the bet's kick_off date if present (new format), falling back to
the file creation date for older files.  This fixes the bug where Tuesday
shortlists for Saturday games never settled.

Usage:
  python scripts/shortlist-settle.py
  python scripts/shortlist-settle.py --date 2026-04-12
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
import sys
from typing import Dict, List, Optional
from settlement_audit import (
    build_settlement_audit,
    load_settlement_overrides,
    write_audit,
)
from settlement_club_matches import load_settlement_clubs, resolve_pending_fixture
from settlement_utils import (
    build_fixture_key,
    load_manual_settlement_results,
    load_results_snapshot,
    normalize_team_name,
    parse_isoish_date,
)

ROOT = Path(__file__).resolve().parent.parent
SHORTLIST_DIR   = ROOT / "data" / "shortlist"
SETTLED_PATH    = ROOT / "data" / "shortlist" / "settled-pnl.csv"
PNL_REPORT_PATH = ROOT / "data" / "shortlist" / "corners-live-pnl.txt"
PINNACLE_ODDS_PATH = ROOT / "data" / "corners-ou" / "pinnacle-corners-odds.csv"
AUDIT_PATH = ROOT / "data" / "shortlist" / "settlement-audit.json"
OVERRIDES_PATH = ROOT / "data" / "settlement-overrides.csv"
HISTORICAL_RESULTS_DIR = ROOT / "data" / "corners-ou" / "historical"
DEFAULT_POLICY_VERSION = "V2"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def policy_display_name(policy_version: str) -> str:
    version = (policy_version or "").strip()
    return {
        "V3": "Official live lane",
        "V3.1": "Research lane",
        "V2": "Archive",
    }.get(version, version or "Unknown lane")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _norm_team(text: str) -> str:
    return normalize_team_name((text or "").replace("(Corners)", ""))


def load_pinnacle_odds_index() -> Dict[str, List[dict]]:
    """
    Build an index from the Pinnacle corners odds archive.

    Primary key:   match_date|home_norm|away_norm|line|side
    Secondary key: home_norm|away_norm|line|side  (dateless fallback for bets
                   where our match_date is the shortlist run date, not game date)
    Value: list of {captured_at, kickoff_iso, odds} sorted ascending by captured_at.
    """
    index: Dict[str, List[dict]] = {}
    if not PINNACLE_ODDS_PATH.exists():
        return index
    with open(PINNACLE_ODDS_PATH, "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            home = _norm_team(row.get("home_team", ""))
            away = _norm_team(row.get("away_team", ""))
            match_date = (row.get("match_date") or "").strip()[:10]
            line = (row.get("line") or "").strip()
            side = (row.get("side") or "").strip().lower()
            if not (home and away and match_date and line and side):
                continue
            entry = {
                "captured_at": (row.get("captured_at") or "").strip(),
                "kickoff_iso": (row.get("kickoff_iso") or "").strip(),
                "odds": float(row.get("odds_decimal") or 0),
            }
            # Date-keyed (precise)
            index.setdefault(f"{match_date}|{home}|{away}|{line}|{side}", []).append(entry)
            # Dateless (fallback for bets logged with wrong match_date)
            index.setdefault(f"__any__|{home}|{away}|{line}|{side}", []).append(entry)
    for entries in index.values():
        entries.sort(key=lambda e: e["captured_at"])
    return index


def find_closing_odds(
    match: str,
    match_date_str: str,
    line: str,
    side: str,
    kick_off_raw: str,
    odds_index: Dict[str, List[dict]],
) -> Optional[float]:
    """
    Return the last Pinnacle odds captured on/before kickoff for this bet.
    Falls back to match_date 23:59:59 if kickoff_iso is unavailable.
    """
    parts = match.split(" vs ", 1)
    if len(parts) != 2:
        return None
    home = _norm_team(parts[0])
    away = _norm_team(parts[1])

    # Try date-keyed lookup first (exact match_date from the bet file)
    entries = odds_index.get(f"{match_date_str[:10]}|{home}|{away}|{line}|{side}")

    # Fallback: our match_date may be the shortlist run date, not the actual
    # game date (happens when kick_off wasn't written to the CSV). Use the
    # dateless index so we can still find the correct Pinnacle entries.
    if not entries:
        entries = odds_index.get(f"__any__|{home}|{away}|{line}|{side}")
    if not entries:
        return None

    # Determine cutoff: use kickoff_iso from the archive rows (most reliable),
    # then the kick_off field from the bet, then date-end fallback.
    kickoff_candidates = [e["kickoff_iso"] for e in entries if e.get("kickoff_iso")]
    if kickoff_candidates:
        cutoff = max(kickoff_candidates)
    elif kick_off_raw:
        cutoff = kick_off_raw
    else:
        cutoff = f"{match_date_str[:10]}T23:59:59Z"

    candidates = [e for e in entries if e["captured_at"] <= cutoff and e["odds"] > 0]
    if not candidates:
        return None
    return candidates[-1]["odds"]  # already sorted ascending


def find_match_kickoff(match: str, odds_index: Dict[str, List[dict]]) -> Optional[str]:
    """
    Resolve the fixture kickoff from the Pinnacle archive for bets that were
    logged before kick_off was written into the shortlist CSV.
    """
    parts = match.split(" vs ", 1)
    if len(parts) != 2:
        return None
    home = _norm_team(parts[0])
    away = _norm_team(parts[1])
    prefix = f"__any__|{home}|{away}|"
    kickoff_candidates: List[str] = []
    for key, entries in odds_index.items():
        if not key.startswith(prefix):
            continue
        kickoff_candidates.extend(
            entry["kickoff_iso"] for entry in entries if entry.get("kickoff_iso")
        )
    if not kickoff_candidates:
        return None
    return max(kickoff_candidates)


def _norm(text: str) -> str:
    return normalize_team_name(text)


def _parse_date(val: str) -> Optional[date]:
    text = (val or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            dt = datetime.strptime(text[:19], fmt[:len(text[:19].replace("T", " "))])
            return dt.date()
        except ValueError:
            pass
    # ISO with timezone suffix
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _pf(val: object, default: float = 0.0) -> float:
    try:
        text = str(val or "").strip()
        return float(text or default)
    except (TypeError, ValueError):
        return default


def _parse_optional_int(raw: object) -> Optional[int]:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def load_historical_corner_results() -> Dict[str, dict]:
    """
    Load actual corner results from the historical corner CSVs.

    Results snapshots can miss recently settled fixtures when an upstream API is
    incomplete. The historical Football-Data files are already refreshed by the
    corners pipeline and include HC/AC, so they are the safest local fallback.
    """
    results: Dict[str, dict] = {}
    if not HISTORICAL_RESULTS_DIR.exists():
        return results

    for path in sorted(HISTORICAL_RESULTS_DIR.glob("*.csv")):
        if path.name == "all-historical-matches.csv":
            continue
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                match_date = parse_isoish_date(row.get("Date") or row.get("date") or "")
                home_team = (row.get("HomeTeam") or row.get("home_team") or "").strip()
                away_team = (row.get("AwayTeam") or row.get("away_team") or "").strip()
                home_corners = _parse_optional_int(row.get("HC") or row.get("actual_home_corners"))
                away_corners = _parse_optional_int(row.get("AC") or row.get("actual_away_corners"))
                if match_date is None or not home_team or not away_team:
                    continue
                if home_corners is None or away_corners is None:
                    continue
                key = build_fixture_key(match_date, home_team, away_team)
                results[key] = {
                    "home_team": normalize_team_name(home_team),
                    "away_team": normalize_team_name(away_team),
                    "home_corners": home_corners,
                    "away_corners": away_corners,
                    "total_corners": home_corners + away_corners,
                    "source": f"historical-corners:{path.name}",
                }
    return results


def merge_manual_results_for_corners(actual: Dict[str, dict], manual_results: Dict[str, dict]) -> Dict[str, dict]:
    """
    Merge manual overrides without letting shots-only rows hide corner results.

    Team-shots and corners share the same override CSV. A row can legitimately
    contain only shot totals, but corners settlement must keep any existing
    HC/AC/total_corners from snapshots or historical results.
    """
    merged = dict(actual)
    for key, manual in manual_results.items():
        existing = merged.get(key)
        if existing and existing.get("total_corners") is not None and manual.get("total_corners") is None:
            combined = {**manual, **existing}
            for stat_key in ("home_shots", "away_shots"):
                if stat_key in manual:
                    combined[stat_key] = manual[stat_key]
            merged[key] = combined
        else:
            merged[key] = {**(existing or {}), **manual}
    return merged


def _fixture_date_for_row(row: dict) -> str:
    return (
        ((row.get("kick_off") or "").strip()[:10])
        or ((row.get("match_date") or "").strip()[:10])
        or ((row.get("file_date") or "").strip()[:10])
    )


def _policy_version(row: dict) -> str:
    return (row.get("policy_version") or "").strip() or DEFAULT_POLICY_VERSION


def _row_identity(row: dict) -> str:
    """
    Unique identity for a single logged bet.

    We include file_date, league, fixture_date, match, line, side, AND bookmaker so that:
      - Multiple bets on the same fixture (different lines or sides) are all preserved.
      - The same line/side at different bookmakers remains distinct if that ever happens.
      - The same bet re-appearing across consecutive shortlist runs (same file_date,
        same line/side) deduplicates correctly.
      - Old fixture-level deduplication that discarded earlier bets is gone.
    """
    match_norm = (row.get("match") or "").strip().lower()
    league_norm = (row.get("league") or "").strip().lower()
    fixture_date = _fixture_date_for_row(row)
    file_date = (row.get("file_date") or "").strip()[:10]
    line_norm = str(row.get("line") or "").strip()
    side_norm = (row.get("side") or "").strip().lower()
    bookmaker_norm = (row.get("bookmaker") or "").strip().lower()
    return f"{file_date}|{league_norm}|{fixture_date}|{match_norm}|{line_norm}|{side_norm}|{bookmaker_norm}"


def _row_identity_without_file_date(row: dict) -> str:
    match_norm = (row.get("match") or "").strip().lower()
    league_norm = (row.get("league") or "").strip().lower()
    fixture_date = _fixture_date_for_row(row)
    line_norm = str(row.get("line") or "").strip()
    side_norm = (row.get("side") or "").strip().lower()
    bookmaker_norm = (row.get("bookmaker") or "").strip().lower()
    return f"{league_norm}|{fixture_date}|{match_norm}|{line_norm}|{side_norm}|{bookmaker_norm}"


def _rerun_fixture_identity(row: dict) -> str:
    """
    Identity for replacing stale same-day shortlist rows on rerun.

    If a date file is regenerated for the same fixture, the latest file should
    supersede older same-day rows even if the line/side changed.
    """
    match_norm = (row.get("match") or "").strip().lower()
    league_norm = (row.get("league") or "").strip().lower()
    fixture_date = _fixture_date_for_row(row)
    file_date = (row.get("file_date") or "").strip()[:10]
    return f"{file_date}|{league_norm}|{fixture_date}|{match_norm}"


def _split_match(match: str) -> tuple[str, str] | tuple[None, None]:
    parts = [part.strip() for part in (match or "").split(" vs ", 1)]
    if len(parts) != 2:
        return None, None
    return parts[0], parts[1]


def _canonical_match_identity(match: str) -> str:
    home, away = _split_match(match)
    if home is None or away is None:
        return _norm(match or "")
    return f"{_norm_team(home)} vs {_norm_team(away)}"


def _canonical_bet_identity(row: dict) -> str:
    league_norm = (row.get("league") or "").strip().lower()
    fixture_date = _fixture_date_for_row(row)
    match_norm = _canonical_match_identity(row.get("match", ""))
    market_norm = (row.get("market") or "").strip().lower()
    line_norm = str(row.get("line") or "").strip()
    side_norm = (row.get("side") or "").strip().lower()
    bookmaker_norm = (row.get("bookmaker") or "").strip().lower()
    return (
        f"{league_norm}|{fixture_date}|{match_norm}|{market_norm}|"
        f"{line_norm}|{side_norm}|{bookmaker_norm}"
    )


def _row_preference(row: dict) -> tuple[str, int, int]:
    file_date = ((row.get("file_date") or "").strip()[:10]) or "9999-99-99"
    settled_rank = 0 if (row.get("settled") or "").strip() == "yes" else 1
    kickoff_rank = 0 if (row.get("kick_off") or "").strip() else 1
    return (settled_rank, file_date, kickoff_rank)
# ── Settle ────────────────────────────────────────────────────────────────────

def settle_all(target_date: Optional[str] = None, snapshot_date: Optional[str] = None) -> tuple[List[dict], dict]:
    actual, source_freshness, snapshot_path, _snapshot_payload = load_results_snapshot(snapshot_date)
    if snapshot_path is None:
        print("No results snapshot found; corners settlement will keep rows pending.")
    else:
        print(f"Loaded {len(actual)} snapshot results from {snapshot_path}")
    historical_results = load_historical_corner_results()
    if historical_results:
        actual = {**historical_results, **actual}
        print(f"Loaded {len(historical_results)} historical corner result fallback(s)")
    manual_results = load_manual_settlement_results(OVERRIDES_PATH)
    if manual_results:
        actual = merge_manual_results_for_corners(actual, manual_results)
        print(f"Loaded {len(manual_results)} manual settlement override result(s)")
    odds_index = load_pinnacle_odds_index()
    print(f"Loaded {len(odds_index)} Pinnacle odds series")

    bet_files = sorted(
        path for path in SHORTLIST_DIR.glob("value-bets-*.csv")
        if path.name != "value-bets-latest.csv"
    )
    if target_date:
        bet_files = [f for f in bet_files if target_date in f.name]

    if not bet_files:
        print("No value-bet files found.")
        return [], {"settled_this_run": 0, "source_freshness": {}}

    existing_source_rows: List[dict] = []
    if SETTLED_PATH.exists():
        with open(SETTLED_PATH, "r", encoding="utf-8", newline="") as fh:
            existing_source_rows = list(csv.DictReader(fh))
        existing_source_rows = [
            row for row in existing_source_rows
            if (row.get("file_date") or "").strip().lower() != "latest"
        ]

    current_source_rows: List[dict] = []
    for path in bet_files:
        file_date = path.name.replace("value-bets-", "").replace(".csv", "")[:10]
        with open(path, "r", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                row = dict(row)
                if not (row.get("file_date") or "").strip():
                    row["file_date"] = file_date
                if not (row.get("kick_off") or "").strip():
                    row["kick_off"] = find_match_kickoff((row.get("match") or "").strip(), odds_index) or ""
                current_source_rows.append(row)

    current_file_dates_by_partial_identity: Dict[str, set[str]] = defaultdict(set)
    for row in current_source_rows:
        file_date = (row.get("file_date") or "").strip()[:10]
        if not file_date:
            continue
        current_file_dates_by_partial_identity[_row_identity_without_file_date(row)].add(file_date)
    for row in existing_source_rows:
        inferred_file_dates = current_file_dates_by_partial_identity.get(
            _row_identity_without_file_date(row),
            set(),
        )
        if len(inferred_file_dates) != 1:
            continue
        inferred_file_date = next(iter(inferred_file_dates))
        current_file_date = (row.get("file_date") or "").strip()[:10]
        if not current_file_date or current_file_date == "latest" or current_file_date != inferred_file_date:
            row["file_date"] = inferred_file_date

    current_keys = {_row_identity(row) for row in current_source_rows}
    current_rerun_keys = {_rerun_fixture_identity(row) for row in current_source_rows}
    source_rows = current_source_rows + [
        row
        for row in existing_source_rows
        if (row.get("settled") or "").strip() == "yes"
        or (
            _row_identity(row) not in current_keys
            and _rerun_fixture_identity(row) not in current_rerun_keys
        )
    ]

    club_matches = load_settlement_clubs(_snapshot_payload)
    from football_count_results import count_result_index, exact_result
    result_clock = datetime.now(UTC)
    approved = count_result_index(ROOT, result_clock)
    previously_settled = {_canonical_bet_identity(row) for row in existing_source_rows
                          if (row.get("settled") or "").strip() == "yes"}
    rows: List[dict] = []
    settled_this_run = 0
    for bet in source_rows:
        file_date_str = (bet.get("file_date") or "").strip() or _fixture_date_for_row(bet)
        match_str = bet.get("match", "")
        parts = match_str.split(" vs ")
        if len(parts) != 2:
            continue
        home_n = _norm(parts[0])
        away_n = _norm(parts[1])

        # Use kick_off date if present. Older shortlist files may not have
        # it yet, so backfill from the Pinnacle archive before falling
        # back to the shortlist run date.
        kick_off_raw = (bet.get("kick_off") or "").strip()
        if not kick_off_raw:
            kick_off_raw = find_match_kickoff(match_str, odds_index) or ""
        match_date = _parse_date(kick_off_raw) or _parse_date(file_date_str)

        settled = dict(bet)
        settled["file_date"] = file_date_str
        settled["kick_off"] = kick_off_raw

        if match_date is None:
            settled["match_date"] = ""
            settled["policy_version"] = _policy_version(bet)
            settled["settled"] = "pending"
            settled["actual_total_corners"] = ""
            settled["won"] = ""
            settled["pnl_units"] = ""
            settled["pnl_staked"] = ""
            rows.append(settled)
            continue

        settled["match_date"] = match_date.isoformat()
        settled["policy_version"] = _policy_version(bet)

        league = (bet.get("league") or "").strip().lower()
        known_result = (bet.get("settled") or "").strip() == "yes" or _canonical_bet_identity(bet) in previously_settled
        lookup_row = dict(match_date=match_date.isoformat(), kickoff_utc=kick_off_raw,
                          home_team=parts[0], away_team=parts[1], league=league)
        if known_result:
            # Existing settlements retain their locked grade further below.
            result = None
        else:
            result = exact_result(lookup_row, approved, result_clock)

        line_val = float(bet.get("line", 0))
        side = bet.get("side", "")
        bookie_odds = _pf(bet.get("bookie_odds", "0"))
        stake = _pf(bet.get("stake", "1"), 1.0)
        line_str = str(bet.get("line", "")).strip()

        closing = find_closing_odds(
            match=match_str,
            match_date_str=match_date.isoformat(),
            line=line_str,
            side=side,
            kick_off_raw=kick_off_raw,
            odds_index=odds_index,
        )
        if closing and closing > 0 and bookie_odds > 0:
            settled["closing_odds"] = round(closing, 4)
            settled["clv"] = round(bookie_odds / closing - 1, 4)
        else:
            settled["closing_odds"] = ""
            settled["clv"] = ""

        if result and result.get("total_corners") is not None:
            total_corners = result["total_corners"]
            # Push/void detection: integer lines (8.0, 9.0, 10.0) push when the result
            # lands exactly on the line. Half-point lines (8.5, 9.5) never push.
            is_integer_line = (line_val == round(line_val))
            if is_integer_line and total_corners == round(line_val):
                # Push: stake returned, P&L is zero.
                outcome = "push"
                pnl_units = 0.0
                pnl_staked = 0.0
            elif side == "over":
                won_bool = total_corners > line_val
                outcome = "yes" if won_bool else "no"
                pnl_units = round((bookie_odds - 1.0) if won_bool else -1.0, 3)
                pnl_staked = round(pnl_units * stake, 3)
            else:  # under — strict less-than for both integer and half-point lines
                won_bool = total_corners < line_val
                outcome = "yes" if won_bool else "no"
                pnl_units = round((bookie_odds - 1.0) if won_bool else -1.0, 3)
                pnl_staked = round(pnl_units * stake, 3)

            now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            # Preserve settled_at from an existing settled row; only set it the first time.
            settled["settled_at"] = bet.get("settled_at") or now_iso
            settled["settled"] = "yes"
            settled["actual_total_corners"] = total_corners
            settled["won"] = outcome
            settled["pnl_units"] = pnl_units
            settled["pnl_staked"] = pnl_staked
            if (bet.get("settled") or "").strip() != "yes":
                settled_this_run += 1
        elif (
            (bet.get("settled") or "").strip() == "yes"
            and str(bet.get("actual_total_corners") or "").strip()
        ):
            # Never regress a graded bet back to pending just because the
            # latest provider snapshot is temporarily missing that fixture.
            settled["settled"] = "yes"
            settled["settled_at"] = bet.get("settled_at") or ""
            settled["actual_total_corners"] = bet.get("actual_total_corners") or ""
            settled["won"] = bet.get("won") or ""
            settled["pnl_units"] = bet.get("pnl_units") or ""
            settled["pnl_staked"] = bet.get("pnl_staked") or ""
        else:
            settled["settled_at"] = bet.get("settled_at") or ""
            settled["settled"] = "pending"
            settled["actual_total_corners"] = ""
            settled["won"] = ""
            settled["pnl_units"] = ""
            settled["pnl_staked"] = ""

        rows.append(settled)

    if club_matches:
        club_matches.report()

    # First dedupe exact duplicated rows that can appear when we merge current
    # shortlist files with the cached settled CSV.
    seen: dict[str, dict] = {}
    for r in rows:
        key = _row_identity(r)
        if key not in seen:
            seen[key] = r
            continue
        # Preserve an already-settled row if the latest source snapshot cannot
        # currently reproduce the result. Otherwise a temporary provider gap can
        # regress a winning/losing pick back to pending and trip the audit again.
        if (seen[key].get("settled") or "").strip() != "yes" and (r.get("settled") or "").strip() == "yes":
            seen[key] = r
    rows = list(seen.values())

    # Then collapse ghost duplicates caused by team-name aliases / regime reruns
    # that logged the exact same bet under a different match string or file_date.
    # We keep the earliest logged instance so the tracker preserves the original
    # position rather than showing a duplicate under a later regime.
    canonical_seen: dict[str, dict] = {}
    canonical_dropped = 0
    for row in sorted(rows, key=_row_preference):
        key = _canonical_bet_identity(row)
        existing = canonical_seen.get(key)
        if existing is None:
            canonical_seen[key] = row
            continue
        canonical_dropped += 1
        for field in (
            "kick_off",
            "match_date",
            "closing_odds",
            "clv",
            "settled_at",
            "actual_total_corners",
            "won",
            "pnl_units",
            "pnl_staked",
        ):
            existing_value = str(existing.get(field) or "").strip()
            row_value = str(row.get(field) or "").strip()
            if not existing_value and row_value:
                existing[field] = row[field]
    rows = list(canonical_seen.values())
    if canonical_dropped:
        print(f"Dropped {canonical_dropped} canonical duplicate corner bet row(s)")

    return rows, {"settled_this_run": settled_this_run, "source_freshness": source_freshness}


# ── P&L report ────────────────────────────────────────────────────────────────

def _section(
    lines: List[str],
    label: str,
    bets: List[dict],
    indent: int = 2,
) -> None:
    p = " " * indent
    won    = [b for b in bets if b.get("won") == "yes"]
    lost   = [b for b in bets if b.get("won") == "no"]
    pushed = [b for b in bets if b.get("won") == "push"]
    n      = len(won) + len(lost) + len(pushed)
    if n == 0:
        lines.append(f"{p}{label}: no settled bets")
        return
    pnl    = sum(_pf(b.get("pnl_staked", "")) for b in won + lost + pushed)
    staked = sum(_pf(b.get("stake", "1"), 1.0) for b in won + lost + pushed)
    roi    = pnl / staked * 100 if staked else 0.0
    push_str = f"/P{len(pushed)}" if pushed else ""
    lines.append(
        f"{p}{label}: {n} settled  W{len(won)}/L{len(lost)}{push_str}  "
        f"({len(won)/n*100:.0f}%)  P&L {pnl:+.2f}u  ROI {roi:+.1f}%"
    )


def build_report(rows: List[dict]) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    out: List[str] = [
        "=" * 70,
        "  CORNERS O/U - LIVE P&L TRACKER",
        f"  Updated: {now}",
        "=" * 70,
        "",
    ]

    settled = [r for r in rows if r.get("settled") == "yes"]
    pending = [r for r in rows if r.get("settled") == "pending"]

    out.append(f"  Total bets tracked : {len(rows)}")
    out.append(f"  Settled            : {len(settled)}")
    out.append(f"  Pending            : {len(pending)}")
    out.append("")

    if not settled:
        out.append("  No settled bets yet.")
        out.append("=" * 70)
        return "\n".join(out)

    # Sort settled by settled_at (when the bet was graded), falling back to match_date.
    # This ensures "recent" is truly recent even if the settler catches up late.
    settled_sorted = sorted(
        settled,
        key=lambda r: r.get("settled_at") or r.get("match_date", ""),
    )

    # Running P&L
    running = 0.0
    peak    = 0.0
    max_dd  = 0.0
    for b in settled_sorted:
        running += _pf(b.get("pnl_staked", ""))
        if running > peak:
            peak = running
        max_dd = max(max_dd, peak - running)

    won_all    = [b for b in settled if b.get("won") == "yes"]
    lost_all   = [b for b in settled if b.get("won") == "no"]
    pushed_all = [b for b in settled if b.get("won") == "push"]
    total_staked = sum(_pf(b.get("stake", "1"), 1.0) for b in settled)
    total_pnl    = sum(_pf(b.get("pnl_staked", "")) for b in settled)
    roi = total_pnl / total_staked * 100 if total_staked else 0.0
    n_decisive = len(won_all) + len(lost_all)  # exclude pushes from win-rate denominator

    out.append("  -- OVERALL --------------------------------------------------")
    push_str = f"/P{len(pushed_all)}" if pushed_all else ""
    out.append(f"  Settled: {len(settled)}  W{len(won_all)}/L{len(lost_all)}{push_str}  "
               f"({len(won_all)/n_decisive*100:.0f}% ex-push)" if n_decisive else
               f"  Settled: {len(settled)}  (all pushes)")
    out.append(f"  Total staked : {total_staked:.1f}u")
    out.append(f"  P&L          : {total_pnl:+.2f}u")
    out.append(f"  ROI          : {roi:+.1f}%")
    out.append(f"  Max drawdown : {max_dd:.1f}u")

    clv_vals = [_pf(b.get("clv", ""), float("nan")) for b in settled if b.get("clv")]
    clv_vals = [v for v in clv_vals if v == v]  # drop NaN
    if clv_vals:
        avg_clv = sum(clv_vals) / len(clv_vals) * 100
        out.append(f"  Avg CLV      : {avg_clv:+.1f}%  (n={len(clv_vals)}, vs Pinnacle close)")
    out.append("")

    out.append("  -- BY LEAGUE ------------------------------------------------")
    leagues = sorted(set(b.get("league", "?") for b in settled))
    for lg in leagues:
        _section(out, lg, [b for b in settled if b.get("league") == lg])
    out.append("")

    out.append("  -- BY LINE --------------------------------------------------")
    all_lines = sorted(set(str(b.get("line", "")) for b in settled), key=lambda x: float(x) if x else 0)
    for line in all_lines:
        subset = [b for b in settled if str(b.get("line", "")) == line]
        if subset:
            _section(out, f"Line {line}", subset)
    out.append("")

    out.append("  -- BY SIDE --------------------------------------------------")
    for side in ["over", "under"]:
        _section(out, side.capitalize(), [b for b in settled if b.get("side") == side])
    out.append("")

    versions = [version for version in sorted({_policy_version(b) for b in settled}) if version in {"V3", "V3.1"}]
    if versions:
        out.append("  By lane")
        for version in versions:
            _section(
                out,
                policy_display_name(version),
                [b for b in settled if _policy_version(b) == version],
            )
        out.append("")

    out.append("  -- BY EDGE BAND ---------------------------------------------")
    bands = [("12-15%", 0.12, 0.15), ("15-20%", 0.15, 0.20),
             ("20-25%", 0.20, 0.25), ("25%+",   0.25, 1.0)]
    for label, lo, hi in bands:
        subset = [b for b in settled if lo <= _pf(b.get("edge", "0")) < hi]
        if subset:
            _section(out, label, subset)
    out.append("")

    # Recent bets table (last 15 settled)
    recent = settled_sorted[-15:][::-1]
    out.append("  -- RECENT RESULTS (latest first) ----------------------------")
    out.append(f"  {'Date':<11}  {'Match':<28}  {'Line':>5}  {'Side':>5}  "
               f"{'Edge':>6}  {'Odds':>5}  {'W/L':>3}  {'P&L':>6}")
    out.append(f"  {'-'*11}  {'-'*28}  {'-'*5}  {'-'*5}  "
               f"{'-'*6}  {'-'*5}  {'-'*3}  {'-'*6}")
    for b in recent:
        won_str = "W" if b.get("won") == "yes" else ("P" if b.get("won") == "push" else "L")
        pnl_str = f"{_pf(b.get('pnl_staked','')):+.2f}u"
        edge_str = f"{_pf(b.get('edge','0')):.0%}"
        out.append(
            f"  {b.get('match_date','?'):<11}  "
            f"{b.get('match','?')[:28]:<28}  "
            f"{float(b.get('line',0)):>5.1f}  "
            f"{b.get('side','?'):>5}  "
            f"{edge_str:>6}  "
            f"{_pf(b.get('bookie_odds','0')):>5.2f}  "
            f"{won_str:>3}  "
            f"{pnl_str:>6}"
        )

    out += ["", "=" * 70]
    return "\n".join(out)


# ── Output CSV fields ─────────────────────────────────────────────────────────

SETTLED_FIELDS = [
    "file_date", "match_date", "match", "kick_off", "league", "market",
    "line", "side",
    "model_prob", "model_prob_raw", "model_fair", "bookmaker", "bookie_odds",
    "edge", "stake", "stake_label",
    "lambda_h", "lambda_a", "lambda_h_recent", "lambda_a_recent",
    "divergence", "consensus", "policy_version",
    "settled", "settled_at", "actual_total_corners", "won", "pnl_units", "pnl_staked",
    "closing_odds", "clv",
]


def write_settled_csv(rows: List[dict]) -> None:
    if not rows:
        return
    # running P&L column — sorted by settled_at (when graded), then match_date as fallback.
    # Sorting by settled_at ensures "recent settled" in the monitor reflects actual recency,
    # not fixture date, which can be misleading when the settler catches up late.
    settled_rows = sorted(
        [r for r in rows if r.get("settled") == "yes"],
        key=lambda r: r.get("settled_at") or r.get("match_date", ""),
    )
    pending_rows = [r for r in rows if r.get("settled") != "yes"]

    running = 0.0
    for r in settled_rows:
        running += _pf(r.get("pnl_staked", ""))
        r["running_pnl"] = round(running, 3)
    for r in pending_rows:
        r["running_pnl"] = ""

    all_rows = settled_rows + pending_rows
    fields = SETTLED_FIELDS + ["running_pnl"]
    # include any extra columns from the bet CSV that aren't in SETTLED_FIELDS
    extra = [k for k in (all_rows[0].keys() if all_rows else [])
             if k not in fields]
    fields += extra

    with open(SETTLED_PATH, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"Settled CSV  → {SETTLED_PATH}  ({len(settled_rows)} settled, {len(pending_rows)} pending)")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Settle matchday shortlist")
    parser.add_argument("--date", type=str, default=None,
                        help="Settle only files containing this date string")
    parser.add_argument("--snapshot-date", type=str, default=None,
                        help="Preferred results snapshot date (YYYY-MM-DD). Defaults to today UTC.")
    args = parser.parse_args()

    rows, meta = settle_all(args.date, args.snapshot_date)
    if not rows:
        audit = build_settlement_audit(
            rows=[],
            model="corners",
            now_utc=datetime.now(UTC),
            settled_this_run=int(meta.get("settled_this_run", 0)),
            is_pending=lambda row: (row.get("settled") or "").strip() == "pending",
            is_settled=lambda row: (row.get("settled") or "").strip() == "yes",
            kickoff_fields=("kick_off",),
            date_fields=("match_date", "file_date"),
            source_freshness=meta.get("source_freshness", {}),
            overrides=load_settlement_overrides(OVERRIDES_PATH),
        )
        write_audit(AUDIT_PATH, audit)
        print(f"Settlement audit → {AUDIT_PATH}")
        return

    write_settled_csv(rows)

    report = build_report(rows)
    print("\n" + report)

    with open(PNL_REPORT_PATH, "w", encoding="utf-8") as fh:
        fh.write(report + "\n")
    print(f"P&L report   → {PNL_REPORT_PATH}")

    now_utc = datetime.now(UTC)
    audit = build_settlement_audit(
        rows=rows,
        model="corners",
        now_utc=now_utc,
        settled_this_run=int(meta.get("settled_this_run", 0)),
        is_pending=lambda row: (row.get("settled") or "").strip() == "pending",
        is_settled=lambda row: (row.get("settled") or "").strip() == "yes",
        kickoff_fields=("kick_off",),
        date_fields=("match_date", "file_date"),
        source_freshness=meta.get("source_freshness", {}),
        overrides=load_settlement_overrides(OVERRIDES_PATH),
    )
    write_audit(AUDIT_PATH, audit)
    print(f"Settlement audit → {AUDIT_PATH}")


if __name__ == "__main__":
    main()
