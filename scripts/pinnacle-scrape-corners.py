#!/usr/bin/env python3
"""
Scrape Pinnacle corners O/U odds for Big 5 leagues.

Uses the same Pinnacle guest API as pinnacle-scrape-odds.py (tennis).
Appends new snapshots to data/corners-ou/pinnacle-corners-odds.csv.

Market detection: full-match totals must belong to an explicitly labelled
Corners child event with the same parent fixture and kickoff. Line size alone
cannot distinguish a corners total from an alternative goals total.

Run this before/after placing corners bets to build a CLV log.
Each actual capture is retained, including confirmations of unchanged prices.
Existing schedule windows bound requests; legacy bucket arguments do not discard
fresh confirmations needed for cross-book comparison and closing prices.

Usage:
  python scripts/pinnacle-scrape-corners.py
  python scripts/pinnacle-scrape-corners.py --leagues epl,serie-a
  python scripts/pinnacle-scrape-corners.py --dry-run
  python scripts/pinnacle-scrape-corners.py --verbose
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List
import urllib.request
import urllib.error

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "data" / "corners-ou" / "pinnacle-corners-odds.csv"

PINNACLE_API_BASE = "https://guest.api.arcadia.pinnacle.com/0.1"
import pinnacle_key  # never write the key here: the repo is public
PINNACLE_API_KEY = pinnacle_key.read_key()
_HEADERS = {
    "X-API-Key": PINNACLE_API_KEY,
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0",
}

# Big 5 league IDs - verified against live API 2026-04-09
LEAGUES: Dict[str, int] = {
    "epl":        1980,   # England - Premier League
    "la-liga":    2196,   # Spain - La Liga
    "serie-a":    2436,   # Italy - Serie A
    "bundesliga": 1842,   # Germany - Bundesliga
    "ligue-1":    2036,   # France - Ligue 1
}

# Corners lines only: goals totals are always <= 6.5, corners >= 7.0
CORNERS_LINE_MIN = 7.0

OUTPUT_FIELDS = [
    "captured_at", "league", "match_date", "kickoff_iso",
    "home_team", "away_team",
    "line", "side", "odds_decimal", "odds_american",
]


def _get(path: str, retries: int = 3) -> list | dict:
    url = f"{PINNACLE_API_BASE}/{path.lstrip('/')}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = 2 ** attempt
                print(f"    [rate-limit] sleeping {wait}s")
                time.sleep(wait)
            else:
                raise
    raise RuntimeError(f"Failed after {retries} retries: {url}")


def _american_to_decimal(american: float) -> float:
    if american > 0:
        return round(american / 100 + 1, 4)
    return round(100 / abs(american) + 1, 4)


def _parse_iso_datetime(text: str) -> datetime | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _scrape_league(
    league_key: str,
    league_id: int,
    captured_at: str,
    verbose: bool,
    kickoff_within_minutes: int = 0,
    failed_leagues: list[str] | None = None,
) -> List[Dict]:
    rows: List[Dict] = []
    try:
        matchups = _get(f"leagues/{league_id}/matchups?withSpecials=false&brandId=0")
    except Exception as e:
        print(f"  [{league_key}] WARN: could not fetch matchups: {e}")
        if failed_leagues is not None:
            failed_leagues.append(league_key)
        return rows

    regular = [m for m in matchups if m.get("type") != "special"]
    corners_by_parent = {}
    for child in matchups:
        parent = child.get('parent') or {}
        if child.get('units') != 'Corners' or not parent or child.get('parentId') != parent.get('id'):
            continue
        if child.get('startTime') != parent.get('startTime'):
            continue
        parent_teams = {p.get('alignment'): p.get('name') for p in parent.get('participants', [])}
        child_teams = {p.get('alignment'): str(p.get('name') or '').removesuffix(' (Corners)') for p in child.get('participants', [])}
        if not all(parent_teams.get(side) and parent_teams[side] == child_teams.get(side) for side in ('home','away')):
            continue
        corners_by_parent.setdefault((parent['id'],parent['startTime']),set()).add(child['id'])
    print(f"  {league_key}: {len(regular)} matches")

    for match in regular:
        participants = match.get("participants", [])
        home = next((p["name"] for p in participants if p.get("alignment") == "home"), "")
        away = next((p["name"] for p in participants if p.get("alignment") == "away"), "")
        if not home or not away:
            continue
        # The guest feed also exposes synthetic participant variants such as
        # "Arsenal (Corners)". They duplicate the real fixture and must not be
        # treated as a second match when the CLV ledger is keyed by team names.
        if any(
            suffix in participant
            for participant in (home, away)
            for suffix in ("(Bookings)", "(Corners)")
        ):
            continue

        kickoff_iso = match.get("startTime", "")
        match_date = kickoff_iso[:10] if kickoff_iso else ""
        matchup_id = match.get("id")
        kickoff_dt = _parse_iso_datetime(kickoff_iso)
        captured_dt = _parse_iso_datetime(captured_at)
        if kickoff_dt is not None and captured_dt is not None and captured_dt >= kickoff_dt:
            if verbose:
                print(f"    [{home} v {away}] skip already started ({kickoff_iso})")
            continue
        if kickoff_within_minutes > 0:
            if kickoff_dt is None or captured_dt is None:
                continue
            minutes_to_kickoff = (kickoff_dt - captured_dt).total_seconds() / 60.0
            if not 0.0 < minutes_to_kickoff <= float(kickoff_within_minutes):
                continue

        try:
            markets = _get(f"matchups/{matchup_id}/markets/related/straight")
        except Exception as e:
            if verbose:
                print(f"    [{home} v {away}] WARN: {e}")
            continue

        for mkt in markets:
            if mkt.get('matchupId') not in corners_by_parent.get((matchup_id,kickoff_iso),set()):
                continue
            if mkt.get("type") != "total":
                continue
            if mkt.get("period") != 0:
                continue
            if mkt.get("status") != "open":
                continue

            # Key format: s;0;ou;{line}
            parts = mkt.get("key", "").split(";")
            if len(parts) < 4:
                continue
            try:
                line = float(parts[3])
            except ValueError:
                continue

            if line < CORNERS_LINE_MIN:
                continue

            for price in mkt.get("prices", []):
                side = price.get("designation", "")  # "over" or "under"
                american = price.get("price")
                if not side or american is None:
                    continue

                rows.append({
                    "captured_at": captured_at,
                    "league": league_key,
                    "match_date": match_date,
                    "kickoff_iso": kickoff_iso,
                    "home_team": home,
                    "away_team": away,
                    "line": line,
                    "side": side,
                    "odds_decimal": _american_to_decimal(float(american)),
                    "odds_american": int(american),
                })

        time.sleep(0.1)  # be gentle between matchup requests

    return rows


def _capture_bucket(captured_at: str, bucket_hours: int = 6) -> str:
    if bucket_hours == 0:
        return captured_at
    parsed = _parse_iso_datetime(captured_at)
    if parsed is None:
        return captured_at[:10]
    bucket = (parsed.hour // bucket_hours) * bucket_hours
    return f"{parsed:%Y-%m-%d}T{bucket:02d}"


def _load_existing_keys(path: Path, bucket_hours: int = 6) -> set:
    """Return set of (match, line, side, capture bucket) keys already stored."""
    keys: set = set()
    if not path.exists():
        return keys
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            keys.add((
                row.get("match_date", ""),
                (row.get("home_team") or "").lower(),
                (row.get("away_team") or "").lower(),
                str(row.get("line", "")),
                (row.get("side") or "").lower(),
                _capture_bucket(row.get("captured_at") or "", bucket_hours),
            ))
    return keys


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape Pinnacle corners O/U odds (Big 5)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--leagues", default="", help="Comma-separated leagues to scrape (default all Big 5)")
    parser.add_argument("--dry-run", action="store_true", help="Fetch but do not write")
    parser.add_argument("--verbose", "-v", action="store_true")
    # Retain every actual confirmation, including unchanged prices. A six-hour
    # bucket discarded the new timestamp and made the comparison look stale.
    parser.add_argument("--bucket-hours", type=int, default=0, choices=(0, 1, 2, 3, 4, 6, 8, 12, 24))
    parser.add_argument(
        "--kickoff-within-minutes",
        type=int,
        default=0,
        help="Only request detailed markets for fixtures starting within this many minutes (0 disables).",
    )
    args = parser.parse_args()

    print("=" * 50)
    print("  Pinnacle Corners Odds Scraper")
    print("=" * 50)

    captured_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Legacy callers still pass --bucket-hours. Retain their request schedule,
    # but preserve every actual confirmation for cross-book freshness checks.
    capture_bucket = _capture_bucket(captured_at, 0)

    existing_keys = _load_existing_keys(args.output, 0)
    print(f"  Existing snapshots: {len(existing_keys)}")
    print(f"  Capture time:       {captured_at}\n")

    requested_leagues = [league.strip() for league in args.leagues.split(",") if league.strip()]
    leagues_to_scrape = LEAGUES
    if requested_leagues:
        leagues_to_scrape = {league: LEAGUES[league] for league in requested_leagues if league in LEAGUES}
        unknown = [league for league in requested_leagues if league not in LEAGUES]
        if unknown:
            print(f"  [warn] unknown leagues skipped: {', '.join(unknown)}")
        if not leagues_to_scrape:
            raise SystemExit("No valid leagues requested.")

    all_new: List[Dict] = []
    failed_leagues: list[str] = []
    for league_key, league_id in leagues_to_scrape.items():
        rows = _scrape_league(
            league_key,
            league_id,
            captured_at,
            args.verbose,
            args.kickoff_within_minutes,
            failed_leagues,
        )
        for row in rows:
            k = (
                row["match_date"],
                row["home_team"].lower(),
                row["away_team"].lower(),
                str(row["line"]),
                row["side"].lower(),
                capture_bucket,
            )
            if k not in existing_keys:
                all_new.append(row)
                existing_keys.add(k)
        time.sleep(0.3)

    if len(failed_leagues) == len(leagues_to_scrape):
        raise SystemExit(
            "All requested Pinnacle league matchup fetches failed: "
            + ", ".join(failed_leagues)
        )
    if failed_leagues:
        print(f"  [warn] failed leagues: {', '.join(failed_leagues)}")

    print(f"\n  New rows: {len(all_new)}")

    if not all_new:
        print("  Nothing new to write.")
        return

    if args.dry_run:
        print("  [dry-run] sample:")
        for row in all_new[:4]:
            print(f"    {row['match_date']}  {row['home_team']} v {row['away_team']}"
                  f"  {row['side']:5s} {row['line']}  {row['odds_decimal']}")
        return

    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_header = not args.output.exists()
    with open(args.output, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_FIELDS, lineterminator="\n")
        if write_header:
            writer.writeheader()
        writer.writerows(all_new)

    print(f"  Written -> {args.output}")
    print("=" * 50)


if __name__ == "__main__":
    main()
