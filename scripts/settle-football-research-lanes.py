#!/usr/bin/env python3
"""Settle football-form research CLV lanes.

The V3 team-shots and V0 corners research lanes publish picks into CLV monitor
CSVs. This script is the missing settlement bridge: it updates those monitor
rows with actual results, PnL, and audit files so the model monitor can track
open and settled research picks without manual intervention.
"""

from __future__ import annotations

import argparse
import csv
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from settlement_audit import build_settlement_audit, load_settlement_overrides, write_audit
from football_count_reconciliation import bookmaker_review_pick_ids
from football_count_results import count_result_index, exact_result, waiting_count_results
from football_team_names import football_form_team_key
from settlement_club_matches import load_settlement_clubs, resolve_pending_fixture, team_side
from settlement_utils import (
    ROOT,
    build_fixture_key,
    load_manual_settlement_results,
    load_results_snapshot,
    normalize_team_name,
    parse_isoish_date,
)

FOOTBALL_FORM_DIR = ROOT / "data" / "football-form"
DEFAULT_TEAM_SHOTS = FOOTBALL_FORM_DIR / "team-shots-v3-ema20-clv-monitor.csv"
DEFAULT_CORNERS = FOOTBALL_FORM_DIR / "corners-v0-clv-monitor.csv"
DEFAULT_TEAM_AUDIT = FOOTBALL_FORM_DIR / "team-shots-v3-ema20-settlement-audit.json"
DEFAULT_CORNERS_AUDIT = FOOTBALL_FORM_DIR / "corners-v0-settlement-audit.json"
OVERRIDES_PATH = ROOT / "data" / "settlement-overrides.csv"
HISTORICAL_CORNERS_DIR = ROOT / "data" / "corners-ou" / "historical"

SETTLED_RESULTS = {"won", "lost", "push"}
PENDING_RESULTS = {"", "pending"}


def _pf(value: Any, default: float = 0.0) -> float:
    try:
        text = str(value or "").strip()
        return float(text) if text else default
    except (TypeError, ValueError):
        return default


def _parse_optional_int(raw: object) -> int | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _norm_team(text: str) -> str:
    return football_form_team_key((text or "").replace("(Corners)", ""))


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def load_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def fieldnames_for(rows: Iterable[Mapping[str, Any]], extras: Iterable[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row.keys():
            if key not in seen:
                ordered.append(key)
                seen.add(key)
    for key in extras:
        if key not in seen:
            ordered.append(key)
            seen.add(key)
    return ordered


def write_csv(path: Path, rows: list[dict[str, Any]], extras: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = fieldnames_for(rows, extras)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def match_date_for(row: Mapping[str, Any]) -> date | None:
    for field in ("kickoff_utc", "kickoff_iso", "kick_off", "match_date", "fixture_date", "date"):
        parsed = parse_isoish_date(str(row.get(field, "") or ""))
        if parsed is not None:
            return parsed
    return None


def result_for_fixture(results: Mapping[str, dict], row: Mapping[str, Any], *, club_matches=None) -> dict | None:
    match_date = match_date_for(row)
    home = str(row.get("home_team", "") or "").strip()
    away = str(row.get("away_team", "") or "").strip()
    if match_date is None or not home or not away:
        return None
    league = str(row.get("league") or "").strip().lower()
    return resolve_pending_fixture(results, match_date, home, away, league=league, club_matches=club_matches)


def settle_market(side: str, line: float, actual: float, odds: float) -> tuple[str, float]:
    side = (side or "").strip().lower()
    if actual == line:
        return "push", 0.0
    if side == "over":
        won = actual > line
    else:
        won = actual < line
    return ("won", odds - 1.0) if won else ("lost", -1.0)


def load_historical_corner_results() -> dict[str, dict]:
    results: dict[str, dict] = {}
    if not HISTORICAL_CORNERS_DIR.exists():
        return results
    for path in sorted(HISTORICAL_CORNERS_DIR.glob("*.csv")):
        if path.name == "all-historical-matches.csv":
            continue
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                match_date = parse_isoish_date(row.get("Date") or row.get("date") or "")
                home = str(row.get("HomeTeam") or row.get("home_team") or "").strip()
                away = str(row.get("AwayTeam") or row.get("away_team") or "").strip()
                home_corners = _parse_optional_int(row.get("HC") or row.get("actual_home_corners"))
                away_corners = _parse_optional_int(row.get("AC") or row.get("actual_away_corners"))
                if match_date is None or not home or not away or home_corners is None or away_corners is None:
                    continue
                key = build_fixture_key(match_date, home, away)
                results[key] = {
                    "home_team": _norm_team(home),
                    "away_team": _norm_team(away),
                    "home_corners": home_corners,
                    "away_corners": away_corners,
                    "total_corners": home_corners + away_corners,
                    "source": f"historical-corners:{path.name}",
                }
    return results


def merge_manual_corner_results(results: dict[str, dict], manual_results: Mapping[str, dict]) -> dict[str, dict]:
    merged = dict(results)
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


def settle_team_shots(rows: list[dict[str, Any]], results: Mapping[str, dict], *, exact_results=None, club_matches=None) -> int:
    settled = 0
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    for row in rows:
        result = str(row.get("result") or "").strip().lower()
        if result in SETTLED_RESULTS:
            continue
        row["result"] = "pending"
        fixture = exact_result(row,exact_results,datetime.now(timezone.utc)) if exact_results is not None else result_for_fixture(results, row, club_matches=club_matches)
        if not fixture:
            continue
        if fixture.get("home_shots") is None or fixture.get("away_shots") is None:
            continue

        venue = team_side(str(row.get("team") or ""), str(row.get("home_team") or ""),
                          str(row.get("away_team") or ""), league=str(row.get("league") or "").strip().lower(),
                          club_matches=club_matches if exact_results is None else None, normalize=_norm_team)
        if venue is None:
            continue
        actual = int(fixture[venue + "_shots"])

        line = _pf(row.get("line"))
        odds = _pf(row.get("book_price_at_publication"))
        if not math.isfinite(odds) or odds <= 1 or str(row.get("side") or "").lower() not in {"over", "under"}:
            continue
        market_result, pnl = settle_market(str(row.get("side") or ""), line, float(actual), odds)
        row["actual_team_shots"] = actual
        row["result"] = market_result
        row["pnl_units"] = round(pnl, 3)
        row["settled_at"] = now
        if exact_results is not None:
            row['settlement_source']=fixture.get('source','')+' | '+fixture.get('evidence_path','')
        settled += 1
    return settled


def settle_corners(rows: list[dict[str, Any]], results: Mapping[str, dict], *, exact_results=None, club_matches=None, review_ids=()) -> int:
    settled = 0
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    for row in rows:
        result = str(row.get("result") or "").strip().lower()
        if result in SETTLED_RESULTS:
            continue
        row["result"] = "pending"
        fixture = exact_result(row,exact_results,datetime.now(timezone.utc)) if exact_results is not None else result_for_fixture(results, row, club_matches=club_matches)
        if not fixture:
            continue
        if row.get("pick_id") in review_ids:
            continue
        total = fixture.get("total_corners")
        if total is None and fixture.get("home_corners") is not None and fixture.get("away_corners") is not None:
            total = int(fixture["home_corners"]) + int(fixture["away_corners"])
        if total is None:
            continue

        line = _pf(row.get("line"))
        odds = _pf(row.get("book_price_at_publication") or row.get("pinnacle_price_at_publication"))
        if not math.isfinite(odds) or odds <= 1 or str(row.get("side") or "").lower() not in {"over", "under"}:
            continue
        market_result, pnl = settle_market(str(row.get("side") or ""), line, float(total), odds)
        row["actual_total_corners"] = int(total)
        row["result"] = market_result
        row["pnl_units"] = round(pnl, 3)
        row["settled_at"] = now
        if exact_results is not None:
            row["settlement_source"] = fixture.get("source", "") + " | " + fixture.get("evidence_path", "")
        settled += 1
    return settled


def is_pending(row: Mapping[str, Any]) -> bool:
    return str(row.get("result") or "").strip().lower() in PENDING_RESULTS


def is_settled(row: Mapping[str, Any]) -> bool:
    return str(row.get("result") or "").strip().lower() in SETTLED_RESULTS


def main() -> None:
    parser = argparse.ArgumentParser(description="Settle team-shots/corners football-form research lanes")
    parser.add_argument("--team-shots", type=Path, default=DEFAULT_TEAM_SHOTS)
    parser.add_argument("--corners", type=Path, default=DEFAULT_CORNERS)
    parser.add_argument("--team-audit", type=Path, default=DEFAULT_TEAM_AUDIT)
    parser.add_argument("--corners-audit", type=Path, default=DEFAULT_CORNERS_AUDIT)
    parser.add_argument("--team-model", default="team-shots-v3-ema20-research")
    parser.add_argument("--corners-model", default="corners-v0-research")
    parser.add_argument("--snapshot-date", type=str, default=None)
    args = parser.parse_args()

    snapshot_results, source_freshness, snapshot_path, _payload = load_results_snapshot(args.snapshot_date)
    if snapshot_path is None:
        print("No results snapshot found; research rows will remain pending.")
    else:
        print(f"Loaded {len(snapshot_results)} snapshot result(s) from {_display(snapshot_path)}")

    manual_results = load_manual_settlement_results(OVERRIDES_PATH)
    team_results = {**snapshot_results, **manual_results}

    historical_corners = load_historical_corner_results()
    corner_results = {**historical_corners, **snapshot_results}
    corner_results = merge_manual_corner_results(corner_results, manual_results)
    if historical_corners:
        print(f"Loaded {len(historical_corners)} historical corner fallback result(s)")
    if manual_results:
        print(f"Loaded {len(manual_results)} manual settlement override result(s)")

    team_rows: list[dict[str, Any]] = [dict(row) for row in load_csv(args.team_shots)]
    corner_rows: list[dict[str, Any]] = [dict(row) for row in load_csv(args.corners)]

    # vNext lanes use league/date/orientation-exact evidence. Legacy callers retain
    # their existing path; historical settled rows are never rewritten.
    exact = count_result_index(ROOT,datetime.now(timezone.utc))
    team_exact = exact if args.team_model in {"team_shots_v4", "team-shots-v4-shadow"} else None
    corner_exact = exact if args.corners_model in {"corners_v3", "corners-v3-shadow"} else None
    club_matches = load_settlement_clubs(_payload) if team_exact is None or corner_exact is None else None
    team_settled = settle_team_shots(team_rows, team_results, exact_results=team_exact, club_matches=club_matches)
    review_ids = bookmaker_review_pick_ids(ROOT)
    corner_settled = settle_corners(corner_rows, corner_results, exact_results=corner_exact,
                                    club_matches=club_matches, review_ids=review_ids)
    if club_matches:
        club_matches.report()

    if team_rows:
        write_csv(args.team_shots, team_rows, extras=("actual_team_shots", "settled_at"))
    if corner_rows:
        write_csv(args.corners, corner_rows, extras=("actual_total_corners", "settled_at"))

    overrides = load_settlement_overrides(OVERRIDES_PATH)
    now_utc = datetime.now(timezone.utc)
    team_audit = build_settlement_audit(
        rows=team_rows,
        model=args.team_model,
        now_utc=now_utc,
        settled_this_run=team_settled,
        is_pending=is_pending,
        is_settled=is_settled,
        kickoff_fields=("kickoff_utc", "kickoff_iso", "kick_off"),
        date_fields=("match_date", "fixture_date", "date"),
        source_freshness=source_freshness,
        overrides=overrides,
    )
    corners_audit = build_settlement_audit(
        rows=corner_rows,
        model=args.corners_model,
        now_utc=now_utc,
        settled_this_run=corner_settled,
        is_pending=is_pending,
        is_settled=is_settled,
        kickoff_fields=("kickoff_utc", "kickoff_iso", "kick_off"),
        date_fields=("match_date", "fixture_date", "date"),
        source_freshness=source_freshness,
        overrides=overrides,
    )
    for audit, rows, exact_evidence, metric in (
        (team_audit, team_rows, team_exact, "shots"),
        (corners_audit, corner_rows, corner_exact, "corners"),
    ):
        if exact_evidence is None:
            continue
        waiting = waiting_count_results(rows, exact_evidence, now_utc, metric, review_ids=review_ids)
        audit["waiting_for_result"] = waiting
        if waiting:
            detail = ", ".join(f"{count} {reason}" for reason, count in waiting.items())
            print(f"{audit['model']} has {sum(waiting.values())} overdue open selection(s) ({detail})")

    write_audit(args.team_audit, team_audit)
    write_audit(args.corners_audit, corners_audit)

    print(f"Team-shots research: settled {team_settled}, total rows {len(team_rows)}")
    print(f"Corners research: settled {corner_settled}, total rows {len(corner_rows)}")
    print(f"Wrote {_display(args.team_audit)}")
    print(f"Wrote {_display(args.corners_audit)}")


if __name__ == "__main__":
    main()
