#!/usr/bin/env python3
"""
Fetch FotMob league lineups and write them in the JSON shape expected by the
goalscorer pipeline and monitor.

Lineups are read from the match page's embedded Next.js payload:
  props.pageProps.content.lineup

Important detail:
  - lineupType == "predicted"   -> expected / probable XI
  - lineupType == "standard"    -> confirmed XI

Both are saved for display. Only confirmed XIs should affect starter-state
logic in the pricing pipeline.
"""

from __future__ import annotations

import argparse
import sys
import os
import csv
import json
import re
import runpy
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "goalscorer" / "confirmed-lineups.json"
DEFAULT_PLAYER_LOG = ROOT / "data" / "goalscorer" / "serie-a-player-match-logs-2025-2026.csv"
SERIE_A_LEAGUE_ID = 55
LEAGUE_LABELS = {
    47: "Premier League",
    53: "Ligue 1",
    54: "Bundesliga",
    55: "Serie A",
    87: "La Liga",
}
MATCHES_URL = "https://www.fotmob.com/api/data/matches"
MATCH_URL = "https://www.fotmob.com/api/data/match"
WEB_BASE = "https://www.fotmob.com"
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>')
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-GB,en;q=0.9",
    "Referer": "https://www.fotmob.com/",
}

ROLE_GROUPS = {
    0: "GK",
    1: "DEF",
    2: "DMC",
    3: "MID",
    4: "AM",
    5: "FW",
}


def _today_fotmob_date() -> str:
    return datetime.now(ZoneInfo("Europe/London")).strftime("%Y%m%d")


def _fotmob_date_window(start_date: str, days_ahead: int) -> List[str]:
    base = datetime.strptime(start_date, "%Y%m%d").replace(tzinfo=ZoneInfo("Europe/London"))
    return [
        (base + timedelta(days=offset)).strftime("%Y%m%d")
        for offset in range(max(days_ahead, 0) + 1)
    ]


def _team_key_func():
    model_mod = runpy.run_path(str(ROOT / "scripts" / "goalscorer-model.py"), run_name="goalscorer_model")
    return model_mod["_team_key"]


def _load_understat_rosters(csv_path: Path, team_key_func) -> Dict[str, List[str]]:
    roster_by_team: Dict[str, List[str]] = defaultdict(list)
    seen = set()
    with csv_path.open("r", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            team = (row.get("team") or "").strip()
            player_name = (row.get("player_name") or "").strip()
            if not team or not player_name:
                continue
            key = (team_key_func(team), player_name)
            if key in seen:
                continue
            seen.add(key)
            roster_by_team[key[0]].append(player_name)
    return roster_by_team


def _fetch_json(url: str, params: dict) -> dict:
    response = requests.get(url, params=params, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response.json()


def _fetch_text(url: str) -> str:
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    response.encoding = "utf-8"
    return response.text


def _normalize_utc_iso(*values: object) -> str:
    """Return a stable UTC ISO timestamp from FotMob's mixed time fields."""
    for value in values:
        raw = str(value or "").strip()
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
            "+00:00",
            "Z",
        )
    return ""


def _extract_next_payload(html_text: str) -> dict:
    match = NEXT_DATA_RE.search(html_text)
    if not match:
        raise ValueError("Could not find __NEXT_DATA__ payload on FotMob page")
    return json.loads(match.group(1))


def _resolve_player_name(raw_name: str, team_name: str, roster_by_team: Dict[str, List[str]], team_key_func) -> str:
    return str(raw_name or "").strip()


def _resolve_player_names(players: List[dict], team_name: str, roster_by_team: Dict[str, List[str]], team_key_func) -> List[str]:
    resolved: List[str] = []
    for player in players:
        raw_name = str(player.get("name") or "").strip()
        if not raw_name:
            continue
        resolved.append(_resolve_player_name(raw_name, team_name, roster_by_team, team_key_func))
    return resolved


def _substitute_entries(players: List[dict]) -> List[dict]:
    """Keep squad identities/roles already present in the fetched payload."""
    groups = {0: "GK", 1: "DEF", 2: "MID", 3: "FW"}
    entries = []
    for player in players:
        position = player.get("usualPlayingPositionId")
        group = groups.get(position, "") if type(position) is int else ""
        if player.get("name"):
            entries.append({"name": player["name"], "player_id": str(player.get("id") or ""), "role_group": group})
    return entries


def _parse_formation_lines(formation: str, starter_count: int) -> List[int]:
    if not formation:
        return []
    try:
        line_sizes = [int(part) for part in str(formation).split("-") if part.strip()]
    except ValueError:
        return []
    if sum(line_sizes) != max(starter_count - 1, 0):
        return []
    return line_sizes


def _line_role_score(line_sizes: List[int], line_index: int) -> int:
    total_lines = len(line_sizes)
    if total_lines <= 0:
        return 0
    if line_index == 0:
        return 1
    if line_index == total_lines - 1:
        return 5
    if total_lines == 4:
        if line_index == 1:
            return 2 if line_sizes[line_index] <= 2 else 3
        return 4
    if total_lines >= 5:
        if line_index == 1:
            return 2
        if line_index >= total_lines - 2:
            return 4
        return 3
    return 3


def _build_starter_entries(players: List[dict], team_name: str, roster_by_team: Dict[str, List[str]], team_key_func, formation: str) -> List[dict]:
    entries: List[dict] = []
    if not players:
        return entries

    resolved_names = [
        _resolve_player_name(str(player.get("name") or "").strip(), team_name, roster_by_team, team_key_func)
        for player in players
        if str(player.get("name") or "").strip()
    ]
    if not resolved_names:
        return entries

    entries.append(
        {
            "name": resolved_names[0],
            "line_index": -1,
            "line_size": 1,
            "role_score": 0,
            "role_group": ROLE_GROUPS[0],
            "formation": formation,
            "position_id": players[0].get("positionId", ""),
        }
    )

    outfield_players = players[1:]
    outfield_names = resolved_names[1:]
    line_sizes = _parse_formation_lines(formation, len(players))
    if not line_sizes:
        for raw_player, resolved_name in zip(outfield_players, outfield_names):
            entries.append(
                {
                    "name": resolved_name,
                    "line_index": -1,
                    "line_size": 0,
                    "role_score": 0,
                    "role_group": "",
                    "formation": formation,
                    "position_id": raw_player.get("positionId", ""),
                }
            )
        return entries

    cursor = 0
    for line_index, line_size in enumerate(line_sizes):
        role_score = _line_role_score(line_sizes, line_index)
        role_group = ROLE_GROUPS.get(role_score, "")
        for _ in range(line_size):
            if cursor >= len(outfield_players):
                break
            raw_player = outfield_players[cursor]
            resolved_name = outfield_names[cursor]
            entries.append(
                {
                    "name": resolved_name,
                    "line_index": line_index,
                    "line_size": line_size,
                    "role_score": role_score,
                    "role_group": role_group,
                    "formation": formation,
                    "position_id": raw_player.get("positionId", ""),
                }
            )
            cursor += 1

    return entries


def fetch_confirmed_lineups(date_str: str, league_id: int, roster_by_team: Dict[str, List[str]], team_key_func) -> tuple[List[dict], dict]:
    matches_payload = _fetch_json(
        MATCHES_URL,
        {"date": date_str, "timezone": "Europe/London", "ccode3": "GBR"},
    )
    leagues = matches_payload.get("leagues", [])
    serie_matches = [match for league in leagues if league.get("id") == league_id for match in league.get("matches", [])]

    fixtures: List[dict] = []
    stats = {
        "league_matches": len(serie_matches),
        "page_fetches": 0,
        "page_fetch_errors": 0,
        "confirmed_fixtures": 0,
        "predicted_fixtures": 0,
        "missing_lineup_payload": 0,
    }

    for match in serie_matches:
        match_id = match.get("id")
        if not match_id:
            continue

        try:
            match_payload = _fetch_json(MATCH_URL, {"id": match_id})
        except Exception as exc:
            stats["page_fetch_errors"] += 1
            home = str(match.get("home", {}).get("name") or "").strip()
            away = str(match.get("away", {}).get("name") or "").strip()
            print(f"  WARNING: skipped FotMob match payload for {home} vs {away} ({match_id}): {exc}")
            continue

        page_url = str(match_payload.get("pageUrl") or "").strip()
        if not page_url:
            continue

        try:
            page_payload = _extract_next_payload(_fetch_text(f"{WEB_BASE}{page_url}"))
        except Exception as exc:
            stats["page_fetch_errors"] += 1
            home = str(match.get("home", {}).get("name") or "").strip()
            away = str(match.get("away", {}).get("name") or "").strip()
            print(f"  WARNING: skipped FotMob lineup page for {home} vs {away} ({match_id}): {exc}")
            continue

        stats["page_fetches"] += 1
        page_props = page_payload.get("props", {}).get("pageProps", {})
        lineup = page_props.get("content", {}).get("lineup")
        general = page_props.get("general", {})
        if not isinstance(lineup, dict):
            stats["missing_lineup_payload"] += 1
            continue

        lineup_type = str(lineup.get("lineupType") or "").strip().lower()
        if lineup_type not in {"standard", "predicted"}:
            continue

        home_team = str(general.get("homeTeam", {}).get("name") or lineup.get("homeTeam", {}).get("name") or match.get("home", {}).get("name") or "").strip()
        away_team = str(general.get("awayTeam", {}).get("name") or lineup.get("awayTeam", {}).get("name") or match.get("away", {}).get("name") or "").strip()
        status = match.get("status", {}) if isinstance(match.get("status"), dict) else {}
        kickoff_utc = _normalize_utc_iso(
            general.get("matchTimeUTCDate"),
            status.get("utcTime"),
            status.get("timeUTCDate"),
            match.get("timeUTCDate"),
        )
        match_date = (
            kickoff_utc[:10]
            or str(general.get("matchTimeUTCDate") or status.get("utcTime") or "").strip()[:10]
        )
        home_formation = str(lineup.get("homeTeam", {}).get("formation") or lineup.get("formation") or "").strip()
        away_formation = str(lineup.get("awayTeam", {}).get("formation") or lineup.get("formation") or "").strip()
        home_starter_entries = _build_starter_entries(
            lineup.get("homeTeam", {}).get("starters", []),
            home_team,
            roster_by_team,
            team_key_func,
            home_formation,
        )
        away_starter_entries = _build_starter_entries(
            lineup.get("awayTeam", {}).get("starters", []),
            away_team,
            roster_by_team,
            team_key_func,
            away_formation,
        )
        for side, entries in (("home", home_starter_entries), ("away", away_starter_entries)):
            raw = lineup.get(side + "Team", {}).get("starters", [])
            for entry, player in zip(entries, raw):
                entry["player_id"] = player.get("id")
                entry["shirt_number"] = player.get("shirtNumber")
        home_players = [entry["name"] for entry in home_starter_entries]
        away_players = [entry["name"] for entry in away_starter_entries]
        home_subs = _resolve_player_names(lineup.get("homeTeam", {}).get("subs", []), home_team, roster_by_team, team_key_func)
        away_subs = _resolve_player_names(lineup.get("awayTeam", {}).get("subs", []), away_team, roster_by_team, team_key_func)
        home_unavailable = _resolve_player_names(lineup.get("homeTeam", {}).get("unavailable", []), home_team, roster_by_team, team_key_func)
        away_unavailable = _resolve_player_names(lineup.get("awayTeam", {}).get("unavailable", []), away_team, roster_by_team, team_key_func)
        if len(home_players) != 11 or len(away_players) != 11:
            stats["missing_lineup_payload"] += 1
            continue

        fixtures.append(
            {
                "fotmob_match_id": int(match_id),
                "fotmob_page_url": page_url,
                "home_fotmob_team_id": int(general.get("homeTeam", {}).get("id") or match.get("home", {}).get("id") or 0),
                "away_fotmob_team_id": int(general.get("awayTeam", {}).get("id") or match.get("away", {}).get("id") or 0),
                "match_date": match_date,
                "kickoff_utc": kickoff_utc,
                "home_team": home_team,
                "away_team": away_team,
                "home_status": "Confirmed Lineup" if lineup_type == "standard" else "FotMob Expected XI",
                "away_status": "Confirmed Lineup" if lineup_type == "standard" else "FotMob Expected XI",
                "lineup_type": lineup_type,
                "home_formation": home_formation,
                "away_formation": away_formation,
                "home_players": home_players,
                "away_players": away_players,
                "home_starters": home_starter_entries,
                "away_starters": away_starter_entries,
                "home_subs": home_subs,
                "home_substitute_entries": _substitute_entries(lineup.get("homeTeam", {}).get("subs", [])),
                "away_subs": away_subs,
                "away_substitute_entries": _substitute_entries(lineup.get("awayTeam", {}).get("subs", [])),
                "home_unavailable": home_unavailable,
                "away_unavailable": away_unavailable,
            }
        )
        if lineup_type == "standard":
            stats["confirmed_fixtures"] += 1
        else:
            stats["predicted_fixtures"] += 1

    supplied = {f["fotmob_match_id"] for f in fixtures}
    for match in serie_matches:
        if not match.get("id") or int(match["id"]) in supplied:
            continue
        status = match.get("status") or {}
        kickoff = _normalize_utc_iso(status.get("utcTime"), status.get("timeUTCDate"), match.get("timeUTCDate"))
        if not kickoff:
            continue
        fixtures.append(dict(fotmob_match_id=int(match["id"]), match_date=kickoff[:10], kickoff_utc=kickoff,
            home_team=str(match.get("home", {}).get("name") or ""), away_team=str(match.get("away", {}).get("name") or ""),
            home_status="Lineup Pending", away_status="Lineup Pending",
            lineup_type="pending", home_players=[], away_players=[], home_starters=[], away_starters=[], home_subs=[], away_subs=[]))
    fixtures.sort(key=lambda item: (item["match_date"], item["home_team"], item["away_team"]))
    return fixtures, stats


def write_output(path: Path, fixtures: List[dict]) -> None:
    from fair_odds_board import fingerprint, fixture_key, read_json
    old = {fixture_key(f): f for f in read_json(path).get("fixtures", [])}
    stamp = datetime.now(timezone.utc).isoformat()
    for f in fixtures:
        previous = old.get(fixture_key(f), {})
        if f != previous:
            f["observed_at"] = stamp
        f["changed_at"] = previous.get("changed_at") if fingerprint(f) == fingerprint(previous) and previous.get("changed_at") else stamp
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump({"fixtures": fixtures}, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _fixture_key(fixture: dict) -> tuple[str, str, str]:
    return (
        str(fixture.get("match_date") or ""),
        str(fixture.get("home_team") or ""),
        str(fixture.get("away_team") or ""),
    )


def _read_existing_fixtures(path: Path) -> List[dict]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"  WARNING: could not read existing lineup file for merge guard: {exc}")
        return []
    fixtures = payload.get("fixtures", [])
    return fixtures if isinstance(fixtures, list) else []


def _preserve_future_fixtures(
    path: Path,
    fixtures: List[dict],
    start_date: str,
    fetched_end_date: str,
    preserve_missing_with_errors: bool = False,
) -> tuple[List[dict], int]:
    """Keep future expected XIs if a narrow or degraded refresh misses them."""
    existing = _read_existing_fixtures(path)
    if not existing:
        return fixtures, 0

    try:
        start = datetime.strptime(start_date, "%Y%m%d").date()
        fetched_end = datetime.strptime(fetched_end_date, "%Y%m%d").date()
    except ValueError:
        return fixtures, 0

    preserve_until = start + timedelta(days=3)
    seen_keys = {_fixture_key(fixture) for fixture in fixtures}
    merged = list(fixtures)
    preserved = 0

    for fixture in existing:
        fixture_date_raw = str(fixture.get("match_date") or "").strip()[:10]
        if not fixture_date_raw:
            continue
        try:
            fixture_date = datetime.strptime(fixture_date_raw, "%Y-%m-%d").date()
        except ValueError:
            continue
        if fixture_date < start or fixture_date > preserve_until:
            continue
        if fixture_date <= fetched_end and not preserve_missing_with_errors:
            continue
        key = _fixture_key(fixture)
        if key in seen_keys:
            continue
        merged.append(fixture)
        seen_keys.add(key)
        preserved += 1

    merged.sort(key=lambda item: (item.get("match_date", ""), item.get("home_team", ""), item.get("away_team", "")))
    return merged, preserved


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch FotMob league lineups")
    parser.add_argument("--date", default=_today_fotmob_date(), help="FotMob date in YYYYMMDD format")
    parser.add_argument("--days-ahead", type=int, default=0, help="Also fetch subsequent FotMob dates up to this many days ahead")
    parser.add_argument("--league-id", type=int, default=SERIE_A_LEAGUE_ID, help="FotMob league id")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="Output JSON path")
    parser.add_argument("--player-log", default=str(DEFAULT_PLAYER_LOG), help="Current Understat-style player log for name matching")
    args = parser.parse_args()

    team_key_func = _team_key_func()
    roster_by_team = _load_understat_rosters(Path(args.player_log), team_key_func)
    if os.environ.get("FOOTBALL_SHARED_FEED") == "1":
        from football_feed_fixtures import fixture_output
        fixture_output(sys.modules[__name__], args, roster_by_team, team_key_func)
        return

    print("\n" + "=" * 64)
    print("  IL MARGINE - FotMob Confirmed Lineups")
    print("=" * 64)
    date_window = _fotmob_date_window(args.date, args.days_ahead)
    print(
        "  Date Window:          "
        f"{date_window[0]}{' -> ' + date_window[-1] if len(date_window) > 1 else ''}"
    )
    print(f"  League:               {LEAGUE_LABELS.get(args.league_id, 'League ' + str(args.league_id))}")
    print(f"  League ID:            {args.league_id}")

    fixtures: List[dict] = []
    stats = {
        "league_matches": 0,
        "page_fetches": 0,
        "page_fetch_errors": 0,
        "confirmed_fixtures": 0,
        "predicted_fixtures": 0,
        "missing_lineup_payload": 0,
    }
    seen_keys = set()
    for date_str in date_window:
        daily_fixtures, daily_stats = fetch_confirmed_lineups(date_str, args.league_id, roster_by_team, team_key_func)
        stats = {key: stats[key] + daily_stats.get(key, 0) for key in stats}
        for fixture in daily_fixtures:
            key = (fixture.get("match_date", ""), fixture.get("home_team", ""), fixture.get("away_team", ""))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            fixtures.append(fixture)

    fixtures.sort(key=lambda item: (item["match_date"], item["home_team"], item["away_team"]))
    fixtures, preserved_fixtures = _preserve_future_fixtures(
        Path(args.out),
        fixtures,
        date_window[0],
        date_window[-1],
        stats["page_fetch_errors"] > 0,
    )
    write_output(Path(args.out), fixtures)

    print(f"  League fixtures:      {stats['league_matches']:,}")
    print(f"  Page fetches:         {stats['page_fetches']:,}")
    print(f"  Page fetch errors:    {stats['page_fetch_errors']:,}")
    print(f"  Confirmed lineups:    {stats['confirmed_fixtures']:,}")
    print(f"  Expected XIs:         {stats['predicted_fixtures']:,}")
    if preserved_fixtures:
        print(f"  Preserved future XIs: {preserved_fixtures:,}")
    print(f"  Missing payload:      {stats['missing_lineup_payload']:,}")
    print(f"  Saved:                {args.out}")
    print("\n  Done.\n")


if __name__ == "__main__":
    main()
