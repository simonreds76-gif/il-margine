#!/usr/bin/env python3
"""
Compare live or future ATGS odds against a pre-match goalscorer model projection.

Unlike `goalscorer-compare-odds.py`, this does not rely on settled historical
model rows. It rebuilds player/team histories from the historical logs, then
prices each odds row using only data available before that match date.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import runpy
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from typing import Dict, Iterable, List

import requests

from goalscorer_penalty_utils import (
    best_name_match,
    load_penalty_hierarchy,
    penalty_role_for_player,
    penalty_transfer_info,
    player_match_score as shared_player_match_score,
)

from player_name_matching import fold_name_text


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ["data/goalscorer/serie-a-player-match-logs-*.csv"]
DEFAULT_ODDS = "data/goalscorer/goalscorer-odds-history.csv"
DEFAULT_OUT_DIR = "data/goalscorer"
DEFAULT_PENALTY_HIERARCHY = "data/goalscorer/serie-a-penalty-takers.json"
DEFAULT_PENALTY_BASELINE_EVIDENCE = "data/goalscorer/penalty-baseline-evidence.json"
DEFAULT_PENALTY_BASELINE_OVERRIDES = "data/goalscorer/penalty-baseline-overrides.json"
UNDERSTAT_LEAGUE_URL = "https://understat.com/getLeagueData/{league_slug}/{season_start}"
UNDERSTAT_LEAGUE_SLUGS = {
    "serie-a": "Serie_A",
    "epl": "EPL",
    "la-liga": "La_liga",
    "bundesliga": "Bundesliga",
    "ligue-1": "Ligue_1",
}

LEAGUE_COMPETITION_VARIANTS = {
    "serie-a": {"italy serie a", "serie a"},
    "epl": {"england premier league", "premier league"},
    "la-liga": {
        "spain la liga",
        "la liga",
        "laliga",
        "laliga ea sports",
        "spain laliga",
        "spain la liga ea sports",
        "spain primera division",
        "primera division",
    },
    "bundesliga": {"germany bundesliga", "bundesliga"},
    "ligue-1": {"france ligue 1", "ligue 1", "ligue 1 mcdonalds"},
}
MIN_PUBLIC_HISTORY_MINUTES = 500.0
CONFIRMED_STARTER_MINUTES = 85.0
CONFIRMED_BENCH_MINUTES = 14.0
EXPECTED_STARTER_MINUTES = 78.0
EXPECTED_BENCH_MINUTES = 18.0
STACKED_RECENT_WINDOW = 8
STACKED_FIXTURE_WINDOW = 3
USUAL_POSITION_WINDOW = 10
USUAL_POSITION_SHARE_MIN = 0.80
ROLE_ADJUSTMENT_MIN_USUAL_MATCHES = 5
ROLE_ADJUSTMENT_CONFIDENCE_FLOOR = 0.50
ROLE_ADJUSTMENT_MAX_FACTOR = 1.15
ROLE_ADJUSTMENT_MIN_FACTOR = 0.85
ROLE_ADJUSTMENT_STEP = 0.05
PUBLIC_ATTACKING_POSITIONS = {"FW", "FWR", "FWL", "AMC", "AMR", "AML"}
PUBLIC_MIN_HISTORY_MINUTES = 600.0
PUBLIC_MIN_BEST_ODDS = 1.60
PUBLIC_MAX_BEST_ODDS = 7.00
PUBLIC_MAX_FAIR_ODDS = 6.00
PUBLIC_MIN_EXPECTED_MINUTES = 70.0
PUBLIC_MAX_PENALTY_DEPENDENCE_SHARE = 0.40
PUBLIC_PENALTY_DEPENDENT_MAX_ODDS = 4.50
PUBLIC_SURFACE_MIN_EV = 0.08
PUBLIC_CORE_MIN_EV = 0.10
PUBLIC_EXTENDED_MIN_EV = 0.12
SHADOW_TRACK_MIN_EV = 0.05
SHADOW_MAX_FAIR_ODDS = 20.0
SHADOW_MIN_EXPECTED_MINUTES = 60.0
STALE_HISTORY_DAYS = 365
STARTER_FALLBACK_SHARE_POOL = 0.02

POSITION_SCORES = {
    "GK": 0,
    "DC": 1,
    "DL": 1,
    "DR": 1,
    "DML": 2,
    "DMR": 2,
    "DMC": 2,
    "MC": 3,
    "ML": 3,
    "MR": 3,
    "AMC": 4,
    "AML": 4,
    "AMR": 4,
    "FW": 5,
    "FWL": 5,
    "FWR": 5,
}

POSITION_GROUP_LABELS = {
    0: "GK",
    1: "DEF",
    2: "DMC",
    3: "MID",
    4: "AM",
    5: "FW",
}

# Fallback defaults before the live compare syncs the full model config in main().
LEAGUE_AVG = {
    "team_xga_per_match": 1.30,
    "penalty_conversion": 0.77,
}

TRUST_TIER_CONFIRMED = "T1"
TRUST_TIER_PROVISIONAL = "T2"
TRUST_TIER_QUARANTINED = "T3"


def _norm_text(value: str) -> str:
    value = fold_name_text(value)
    normalized = html.unescape((value or "").strip().lower())
    normalized = unicodedata.normalize("NFD", normalized)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-z0-9]+", " ", normalized)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_float(value: str, default: float = 0.0) -> float:
    text = str(value or "").replace(",", "").strip()
    if not text:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def _coarse_position_text(position: str) -> str:
    return (position or "").split(",")[0].strip()


def _np_goals(goals: int, penalties_scored: int) -> int:
    return max(int(goals or 0) - int(penalties_scored or 0), 0)


def _player_match_score(query_key: str, candidate_key: str) -> int:
    return shared_player_match_score(query_key, candidate_key)


def _fixture_season_start(match_date_str: str) -> str:
    match_date = datetime.strptime(match_date_str[:10], "%Y-%m-%d").date()
    return str(match_date.year if match_date.month >= 7 else match_date.year - 1)


def _load_understat_rosters(
    season_starts: Iterable[str],
    team_key_func,
    league_slug: str,
) -> tuple[Dict[str, List[dict]], Dict[str, List[dict]]]:
    roster_by_player_key: Dict[str, List[dict]] = defaultdict(list)
    roster_by_team_key: Dict[str, List[dict]] = defaultdict(list)
    headers = {
        "User-Agent": "Mozilla/5.0",
        "X-Requested-With": "XMLHttpRequest",
    }

    for season_start in sorted(set(season_starts)):
        if not season_start:
            continue
        try:
            response = requests.get(
                UNDERSTAT_LEAGUE_URL.format(league_slug=league_slug, season_start=season_start),
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            print(f"  Warning: failed to load Understat roster for {season_start}: {exc}")
            continue

        for player in payload.get("players", []):
            player_name = str(player.get("player_name") or "").strip()
            player_key = _norm_text(player_name)
            if not player_key:
                continue

            team_keys: List[str] = []
            for team_name in str(player.get("team_title") or "").split(","):
                team_key = team_key_func(team_name.strip())
                if team_key and team_key not in team_keys:
                    team_keys.append(team_key)
            if not team_keys:
                continue

            entry = {
                "player_id": str(player.get("id") or ""),
                "player_name": player_name,
                "player_key": player_key,
                "team": str(player.get("team_title") or "").strip(),
                "team_key": team_keys[-1],
                "team_keys": team_keys,
                "position": str(player.get("position") or "").strip(),
                "match_date": f"{season_start}-07-01",
                "games": _parse_float(player.get("games"), 0.0),
                "minutes": _parse_float(player.get("time"), 0.0),
                "source": "live_roster",
            }
            roster_by_player_key[player_key].append(entry)
            for team_key in team_keys:
                roster_by_team_key[team_key].append(entry)

    return roster_by_player_key, roster_by_team_key


def _resolve_player_meta(
    odds_player_name: str,
    home_key: str,
    away_key: str,
    latest_player_meta: Dict[str, dict],
    players_by_team_key: Dict[str, List[dict]],
    roster_by_player_key: Dict[str, List[dict]],
    roster_by_team_key: Dict[str, List[dict]],
) -> dict | None:
    query_key = _norm_text(odds_player_name)
    exact = latest_player_meta.get(query_key)
    if exact is not None and exact["team_key"] in {home_key, away_key}:
        return exact

    def best_candidate(candidates: List[dict], sort_field: str) -> dict | None:
        scored = []
        for candidate in candidates:
            score = _player_match_score(query_key, candidate["player_key"])
            if score > 0:
                scored.append((score, candidate.get(sort_field, ""), candidate))

        if not scored:
            return None

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        best_score, _, best_candidate = scored[0]
        if len(scored) > 1 and scored[1][0] == best_score and scored[1][2]["player_key"] != best_candidate["player_key"]:
            return None
        if best_score >= 68:
            return best_candidate
        return None

    history_candidates = players_by_team_key.get(home_key, []) + players_by_team_key.get(away_key, [])
    best_history = best_candidate(history_candidates, "match_date")
    if best_history is not None:
        return best_history

    roster_exact = [
        candidate
        for candidate in roster_by_player_key.get(query_key, [])
        if home_key in candidate["team_keys"] or away_key in candidate["team_keys"]
    ]
    if len(roster_exact) == 1:
        return roster_exact[0]

    roster_candidates = roster_by_team_key.get(home_key, []) + roster_by_team_key.get(away_key, [])
    best_roster = best_candidate(roster_candidates, "minutes")
    if best_roster is not None:
        return best_roster

    # An exact historical name from a different club is not evidence that the
    # player belongs to either side in this fixture.
    return None


def _load_csv(path: str) -> List[dict]:
    if not os.path.exists(path):
        raise SystemExit(f"File not found: {path}")
    with open(path, "r", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def load_odds_rows(path: str, bookmaker_filter: str = "", league: str = "serie-a") -> List[dict]:
    rows = _load_csv(path)
    bookmaker_norm = _norm_text(bookmaker_filter) if bookmaker_filter else ""
    league_variants = LEAGUE_COMPETITION_VARIANTS.get(league, set())
    loaded: List[dict] = []
    for row in rows:
        bookmaker = (row.get("bookmaker") or "").strip()
        if bookmaker_norm and _norm_text(bookmaker) != bookmaker_norm:
            continue
        market = (row.get("market") or "").strip().upper()
        if market and market != "ATGS":
            continue
        match_date = (row.get("match_date") or "").strip()
        home_team = (row.get("home_team") or "").strip()
        away_team = (row.get("away_team") or "").strip()
        player_name = (row.get("player_name") or "").strip()
        competition = (row.get("competition") or "").strip()
        if league_variants and _norm_text(competition) not in league_variants:
            continue
        if not match_date or not home_team or not away_team or not player_name:
            continue
        loaded.append(
            {
                "captured_at": (row.get("captured_at") or "").strip(),
                "match_date": match_date,
                "bookmaker": bookmaker,
                "competition": competition,
                "home_team": home_team,
                "away_team": away_team,
                "player_name": player_name,
                "player_key": _norm_text(player_name),
                "player_team": (row.get("player_team") or "").strip(),
                "odds_decimal": _parse_float(row.get("odds_decimal")),
                "implied_prob": _parse_float(row.get("implied_prob")),
                "source": (row.get("source") or "").strip(),
                "notes": (row.get("notes") or "").strip(),
            }
        )
    loaded.sort(key=lambda row: (row["match_date"], row["captured_at"], row["bookmaker"], row["player_name"]))
    return loaded


def latest_rows_per_market(rows: List[dict]) -> List[dict]:
    latest: Dict[tuple[str, str, str, str, str], dict] = {}
    for row in rows:
        key = (
            row["match_date"],
            row["bookmaker"],
            row["player_key"],
            _norm_text(row["home_team"]),
            _norm_text(row["away_team"]),
        )
        current = latest.get(key)
        if current is None or row["captured_at"] > current["captured_at"]:
            latest[key] = row
    return sorted(latest.values(), key=lambda row: (row["match_date"], row["bookmaker"], row["player_name"]))


def _classify_confidence(
    resolver_source: str,
    method: str,
    history_minutes: float,
    ev: float,
    min_ev: float,
    lineup_state: str,
) -> tuple[str, str, str]:
    reasons: List[str] = []

    if lineup_state in {"not_in_squad", "expected_out"}:
        reasons.append("not_in_squad" if lineup_state == "not_in_squad" else "expected_out")
        return "low", "suppress", ",".join(reasons)

    if lineup_state in {"bench", "expected_bench"}:
        reasons.append("confirmed_bench" if lineup_state == "bench" else "expected_bench")
        return "low", "suppress", ",".join(reasons)

    if method != "model":
        reasons.append("fallback_method")
        return "low", "suppress", ",".join(reasons)

    if history_minutes < MIN_PUBLIC_HISTORY_MINUTES:
        reasons.append("history_lt_500")
        return "low", "suppress", ",".join(reasons)

    if lineup_state == "expected_starter":
        reasons.append("expected_xi")
        action = "surface_with_caveat" if ev >= min_ev else "monitor"
        if resolver_source == "live_roster":
            reasons.insert(0, "live_roster_resolver")
        else:
            reasons.insert(0, "history_resolver")
        return "medium", action, ",".join(reasons)

    if resolver_source == "live_roster":
        reasons.append("live_roster_resolver")
        action = "surface_with_caveat" if ev >= min_ev else "monitor"
        if lineup_state == "starter":
            reasons.append("confirmed_starter")
        return "medium", action, ",".join(reasons)

    reasons.append("history_resolver")
    if lineup_state == "starter":
        reasons.append("confirmed_starter")
        action = "surface" if ev >= min_ev else "monitor"
        return "high", action, ",".join(reasons)

    reasons.append("no_xi_yet")
    action = "surface_with_caveat" if ev >= min_ev else "monitor"
    return "medium", action, ",".join(reasons)


def _public_publish_gate(
    position: str,
    best_odds: float,
    fair_odds: float,
    expected_minutes: float,
    history_minutes: float,
    penalty_dependency_share: float,
) -> str:
    coarse_position = _coarse_position_text(position)

    if best_odds < PUBLIC_MIN_BEST_ODDS:
        return "odds_below_public_floor"
    if best_odds > PUBLIC_MAX_BEST_ODDS:
        return "odds_above_public_cap"
    if expected_minutes < PUBLIC_MIN_EXPECTED_MINUTES:
        return "minutes_lt_70"
    if history_minutes < PUBLIC_MIN_HISTORY_MINUTES:
        return "history_lt_600"
    if fair_odds > PUBLIC_MAX_FAIR_ODDS:
        return "fair_odds_above_public_cap"
    if coarse_position not in PUBLIC_ATTACKING_POSITIONS:
        return "non_attacking_role"
    if penalty_dependency_share > PUBLIC_MAX_PENALTY_DEPENDENCE_SHARE and best_odds > PUBLIC_PENALTY_DEPENDENT_MAX_ODDS:
        return "penalty_dependent_too_long"
    return ""


def _penalty_dependency_share(total_lambda: float, penalty_lambda: float) -> float:
    total = max(float(total_lambda or 0.0), 0.0)
    if total <= 0.0:
        return 0.0
    return max(0.0, min(1.0, float(penalty_lambda or 0.0) / total))


def _recommended_public_stake(best_odds: float, ev: float, penalty_dependency_share: float) -> tuple[float, str, str]:
    units = 0.0
    band = ""
    label = ""

    if PUBLIC_MIN_BEST_ODDS <= best_odds <= 3.50 and ev >= PUBLIC_CORE_MIN_EV:
        units = 1.25
        band = "core"
        label = "1.25u Core"
    elif PUBLIC_MIN_BEST_ODDS <= best_odds <= 5.00 and ev >= PUBLIC_SURFACE_MIN_EV:
        units = 1.00
        band = "standard"
        label = "1.00u Standard"
    elif 5.00 < best_odds <= PUBLIC_MAX_BEST_ODDS and ev >= PUBLIC_EXTENDED_MIN_EV:
        units = 0.50
        band = "extended"
        label = "0.50u Extended"

    if units <= 0.0:
        return 0.0, "", ""

    if penalty_dependency_share > PUBLIC_MAX_PENALTY_DEPENDENCE_SHARE:
        if band == "core":
            return 1.00, "standard", "1.00u Standard"
        if band == "standard":
            return 0.50, "extended", "0.50u Extended"

    return units, band, label


def _stacked_signal_features(player_history, opponent_summary: dict | None) -> dict:
    history_rows = list(player_history.matches)
    recent = history_rows[-STACKED_RECENT_WINDOW:]
    recent_minutes = float(sum(match.get("minutes", 0.0) or 0.0 for match in recent))
    recent_npxg = float(sum(match.get("npxg", 0.0) or 0.0 for match in recent))
    recent_np_goals = float(sum(match.get("np_goals", 0.0) or 0.0 for match in recent))
    recent_npxg_per90 = (recent_npxg / (recent_minutes / 90.0)) if recent_minutes > 0 else 0.0
    finishing_luck = recent_np_goals - recent_npxg

    last_fixture_block = history_rows[-STACKED_FIXTURE_WINDOW:]
    last_fixture_xga = [match.get("opp_xga_pre") for match in last_fixture_block if match.get("opp_xga_pre") is not None]
    last_fixture_avg_xga = (sum(last_fixture_xga) / len(last_fixture_xga)) if last_fixture_xga else None
    next_opponent_xga = (
        opponent_summary["xga_per_match"]
        if opponent_summary is not None
        else LEAGUE_AVG["team_xga_per_match"]
    )
    fixture_swing = (
        next_opponent_xga / last_fixture_avg_xga
        if last_fixture_avg_xga and last_fixture_avg_xga > 0
        else None
    )

    return {
        "recent_matches_8": len(recent),
        "recent_npxg_8": recent_npxg,
        "recent_np_goals_8": recent_np_goals,
        "recent_npxg_per90_8": recent_npxg_per90,
        "finishing_luck_8": finishing_luck,
        "last_fixture_avg_xga_3": last_fixture_avg_xga,
        "next_opponent_xga": next_opponent_xga,
        "fixture_swing_3": fixture_swing,
    }


def _write_csv(path: str, rows: List[dict]) -> None:
    if rows:
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    else:
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["no_rows"])


def _write_json(path: str, payload: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def _coerce_lineup_names(values) -> List[str]:
    if not isinstance(values, list):
        return []

    names: List[str] = []
    for item in values:
        if isinstance(item, str):
            name = item.strip()
        elif isinstance(item, dict):
            name = str(
                item.get("name")
                or item.get("player_name")
                or item.get("player")
                or item.get("title")
                or ""
            ).strip()
        else:
            name = ""
        if name:
            names.append(name)
    return names


def _coerce_starter_entries(values) -> List[dict]:
    if not isinstance(values, list):
        return []

    entries: List[dict] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("player_name") or item.get("player") or "").strip()
        if not name:
            continue
        entries.append(
            {
                "name": name,
                "line_index": int(item["line_index"]) if item.get("line_index") is not None else -1,
                "line_size": int(item.get("line_size", 0) or 0),
                "role_score": int(item.get("role_score", 0) or 0),
                "role_group": str(item.get("role_group") or "").strip(),
                "formation": str(item.get("formation") or "").strip(),
                "position_id": item.get("position_id", ""),
                "player_id": item.get("player_id"),
                "lineup_player_key": item.get("lineup_player_key"),
            }
        )
    return entries


def load_confirmed_lineup_map(path: str, team_key_func) -> Dict[tuple[str, str, str], dict]:
    if not path:
        return {}
    if not os.path.exists(path):
        raise SystemExit(f"Lineup file not found: {path}")

    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)

    fixtures = payload if isinstance(payload, list) else payload.get("fixtures", [])
    loaded: Dict[tuple[str, str, str], dict] = {}
    for fixture in fixtures:
        if not isinstance(fixture, dict):
            continue

        home_team = str(fixture.get("home_team") or fixture.get("homeTeam") or "").strip()
        away_team = str(fixture.get("away_team") or fixture.get("awayTeam") or "").strip()
        if not home_team or not away_team:
            continue

        match_date = str(fixture.get("match_date") or fixture.get("matchDate") or "").strip()
        home_players = _coerce_lineup_names(
            fixture.get("home_players")
            or fixture.get("home_lineup")
            or fixture.get("confirmed_home")
            or fixture.get("home")
            or []
        )
        away_players = _coerce_lineup_names(
            fixture.get("away_players")
            or fixture.get("away_lineup")
            or fixture.get("confirmed_away")
            or fixture.get("away")
            or []
        )
        if not home_players and not away_players:
            continue

        key = (match_date, team_key_func(home_team), team_key_func(away_team))
        loaded[key] = {
            "match_date": match_date,
            "kickoff_utc": fixture.get("kickoff_utc", ""),
            "home_team": home_team,
            "away_team": away_team,
            "lineup_type": str(fixture.get("lineup_type") or fixture.get("lineupType") or "").strip(),
            "home_formation": str(fixture.get("home_formation") or fixture.get("homeFormation") or "").strip(),
            "away_formation": str(fixture.get("away_formation") or fixture.get("awayFormation") or "").strip(),
            "home_players": home_players,
            "away_players": away_players,
            "home_starters": _coerce_starter_entries(fixture.get("home_starters") or fixture.get("homeStarters") or []),
            "away_starters": _coerce_starter_entries(fixture.get("away_starters") or fixture.get("awayStarters") or []),
            "home_substitute_entries": fixture.get("home_substitute_entries") or [],
            "home_subs": _coerce_lineup_names(fixture.get("home_subs") or fixture.get("homeSubs") or []),
            "away_substitute_entries": fixture.get("away_substitute_entries") or [],
            "away_subs": _coerce_lineup_names(fixture.get("away_subs") or fixture.get("awaySubs") or []),
            "home_unavailable": _coerce_lineup_names(fixture.get("home_unavailable") or fixture.get("homeUnavailable") or []),
            "away_unavailable": _coerce_lineup_names(fixture.get("away_unavailable") or fixture.get("awayUnavailable") or []),
            "home_status": str(fixture.get("home_status") or fixture.get("status") or "Confirmed Lineup").strip(),
            "away_status": str(fixture.get("away_status") or fixture.get("status") or "Confirmed Lineup").strip(),
        }
        if match_date:
            loaded.setdefault(("", team_key_func(home_team), team_key_func(away_team)), loaded[key])
    return loaded


def load_penalty_baseline_evidence(path: str, team_key_func) -> Dict[str, Dict[str, dict]]:
    if not path or not os.path.exists(path):
        return {}

    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)

    rows = payload.get("rows", []) if isinstance(payload, dict) else []
    loaded: Dict[str, Dict[str, dict]] = defaultdict(dict)
    for row in rows:
        if not isinstance(row, dict):
            continue
        team = str(row.get("team") or "").strip()
        player_name = str(row.get("player_name") or "").strip()
        if not team or not player_name:
            continue
        team_key = str(row.get("team_key") or team_key_func(team)).strip()
        # Rebuild a comparison key from the preserved display name; older
        # persisted keys may already have dropped Ø/Ł and cannot be repaired.
        player_key = _norm_text(player_name)
        if not team_key or not player_key:
            continue
        loaded[team_key][player_key] = {
            "share": float(row.get("observed_share") or 0.0),
            "sample": float(row.get("observed_sample") or 0.0),
            "source": str(row.get("evidence_source") or "review_events").strip(),
            "event_count": int(row.get("event_count") or 0),
            "player_penalties": float(row.get("observed_player_penalties") or 0.0),
            "team_penalties": float(row.get("observed_team_penalties") or 0.0),
        }
    return loaded


def load_penalty_baseline_overrides(path: str, team_key_func) -> Dict[str, List[dict]]:
    if not path or not os.path.exists(path):
        return {}

    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)

    loaded: Dict[str, List[dict]] = defaultdict(list)
    teams_payload = payload.get("teams", payload) if isinstance(payload, dict) else {}
    for raw_team, entries in teams_payload.items():
        team_key = team_key_func(str(raw_team or "").strip())
        if not team_key:
            continue
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            player_name = str(entry.get("player_name") or entry.get("player") or "").strip()
            if not player_name:
                continue
            loaded[team_key].append(
                {
                    "player_name": player_name,
                    "player_key": _norm_text(player_name),
                    "share": float(entry.get("observed_share") or entry.get("share") or 0.0),
                    "sample": float(entry.get("observed_sample") or entry.get("sample") or 0.0),
                    "source": str(entry.get("source") or "manual_override").strip(),
                    "note": str(entry.get("note") or "").strip(),
                    "when_role": str(entry.get("when_role") or "").strip().lower(),
                    "when_active_slot": str(entry.get("when_active_slot") or "").strip().lower(),
                    "when_lineup_state": str(entry.get("when_lineup_state") or "").strip().lower(),
                }
            )
    return loaded


def _select_penalty_baseline_override(
    overrides_by_team: Dict[str, List[dict]],
    *,
    team_key: str,
    player_name: str,
    penalty_role: str,
    active_slot: str,
    lineup_state: str,
) -> dict:
    entries = overrides_by_team.get(team_key, [])
    if not entries:
        return {}

    matched_name = best_name_match(player_name, [entry.get("player_name", "") for entry in entries])
    if not matched_name:
        return {}

    for entry in entries:
        if entry.get("player_name") != matched_name:
            continue
        when_role = str(entry.get("when_role") or "").strip().lower()
        when_active_slot = str(entry.get("when_active_slot") or "").strip().lower()
        when_lineup_state = str(entry.get("when_lineup_state") or "").strip().lower()
        if when_role and when_role != (penalty_role or "").strip().lower():
            continue
        if when_active_slot and when_active_slot != (active_slot or "").strip().lower():
            continue
        if when_lineup_state and when_lineup_state != (lineup_state or "").strip().lower():
            continue
        return entry
    return {}


def _lineup_match_name(player_name: str, names: List[str]) -> str:
    return best_name_match(player_name, names) or ""


def _is_confirmed_lineup(fixture_lineup: dict | None) -> bool:
    if fixture_lineup is None:
        return False
    return str(fixture_lineup.get("lineup_type") or "").strip().lower() == "standard"


def _is_expected_lineup(fixture_lineup: dict | None) -> bool:
    if fixture_lineup is None:
        return False
    return str(fixture_lineup.get("lineup_type") or "").strip().lower() == "predicted"


def _lineup_input_label(fixture_lineup: dict | None) -> str:
    if _is_confirmed_lineup(fixture_lineup):
        return "confirmed_xi"
    if _is_expected_lineup(fixture_lineup):
        return "expected_xi"
    return "none"


def _canonical_lineup_source(fixture_lineup: dict | None) -> str:
    if _is_confirmed_lineup(fixture_lineup):
        return "fotmob_confirmed"
    if _is_expected_lineup(fixture_lineup):
        return "fotmob_expected"
    return "none"


def _canonical_lineup_status(lineup_state: str) -> str:
    mapping = {
        "starter": "confirmed_starter",
        "bench": "confirmed_bench",
        "expected_starter": "expected_starter",
        "expected_bench": "expected_bench",
        "not_in_squad": "not_in_squad",
        "expected_out": "expected_out",
        "unknown": "unknown",
    }
    return mapping.get((lineup_state or "").strip().lower(), "unknown")


def _known_team_keys_for_player(
    player_name: str,
    latest_player_meta: Dict[str, dict],
    roster_by_player_key: Dict[str, List[dict]],
) -> set[str]:
    player_key = _norm_text(player_name)
    if not player_key:
        return set()

    team_keys: set[str] = set()
    exact = latest_player_meta.get(player_key)
    if exact is not None:
        exact_team_key = str(exact.get("team_key") or "").strip()
        if exact_team_key:
            team_keys.add(exact_team_key)
        for team_key in exact.get("team_keys", []) or []:
            if team_key:
                team_keys.add(str(team_key).strip())

    for entry in roster_by_player_key.get(player_key, []):
        team_key = str(entry.get("team_key") or "").strip()
        if team_key:
            team_keys.add(team_key)
        for extra_team_key in entry.get("team_keys", []) or []:
            if extra_team_key:
                team_keys.add(str(extra_team_key).strip())
    return {team_key for team_key in team_keys if team_key}


def _player_plausibility(
    player_name: str,
    fixture_team_key: str,
    latest_player_meta: Dict[str, dict],
    roster_by_player_key: Dict[str, List[dict]],
    players_by_team_key: Dict[str, List[dict]],
    roster_by_team_key: Dict[str, List[dict]],
) -> dict:
    known_team_keys = sorted(_known_team_keys_for_player(player_name, latest_player_meta, roster_by_player_key))
    team_candidates = [
        candidate.get("player_name", "")
        for candidate in players_by_team_key.get(fixture_team_key, [])
    ] + [
        candidate.get("player_name", "")
        for candidate in roster_by_team_key.get(fixture_team_key, [])
    ]
    if best_name_match(player_name, [name for name in team_candidates if name]) is not None:
        return {
            "status": "plausible",
            "score": 0.0,
            "flag": "",
            "known_team_keys": sorted(set(known_team_keys or [fixture_team_key])),
        }
    if not known_team_keys:
        return {
            "status": "untracked",
            "score": 0.0,
            "flag": "",
            "known_team_keys": [],
            "caps_trust_tier": "",
        }
    if fixture_team_key in known_team_keys:
        return {
            "status": "plausible",
            "score": 0.0,
            "flag": "",
            "known_team_keys": known_team_keys,
            "caps_trust_tier": "",
        }
    return {
        "status": "transfer_unverified",
        "score": 0.0,
        "flag": "",
        "known_team_keys": known_team_keys,
        "caps_trust_tier": "",
    }


def _build_matchday_player_fixtures(
    lineup_map: Dict[tuple[str, str, str], dict],
) -> Dict[str, Dict[str, set[str]]]:
    matchday_players: Dict[str, Dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    seen_fixtures: set[str] = set()
    for (match_date, home_key, away_key), fixture in lineup_map.items():
        if not match_date:
            continue
        fixture_id = f"{match_date}|{home_key}|{away_key}"
        if fixture_id in seen_fixtures:
            continue
        seen_fixtures.add(fixture_id)

        for raw_name in fixture.get("home_players", []) + fixture.get("away_players", []):
            player_key = _norm_text(raw_name)
            if player_key:
                matchday_players[match_date][player_key].add(fixture_id)
    return matchday_players


def _compute_fixture_health(
    *,
    fixture_lineup: dict | None,
    match_date: str,
    home_key: str,
    away_key: str,
    latest_player_meta: Dict[str, dict],
    roster_by_player_key: Dict[str, List[dict]],
    players_by_team_key: Dict[str, List[dict]],
    roster_by_team_key: Dict[str, List[dict]],
    matchday_player_fixtures: Dict[str, Dict[str, set[str]]],
) -> dict:
    if fixture_lineup is None:
        return {
            "lineup_input": "none",
            "corruption_score": 1.0,
            "corruption_flags": ["no_lineup_payload"],
            "trust_tier": TRUST_TIER_PROVISIONAL,
            "home_player_checks": [],
            "away_player_checks": [],
        }

    corruption_score = 0.0
    corruption_flags: List[str] = []
    caps_trust_tier = ""
    home_player_checks: List[dict] = []
    away_player_checks: List[dict] = []

    def inspect_side(side: str, team_key: str, starter_entries: List[dict], starter_names: List[str], collector: List[dict]) -> None:
        nonlocal corruption_score
        nonlocal caps_trust_tier

        if len(starter_names) != 11:
            corruption_score += 3.0
            corruption_flags.append(f"{side}_starter_count:{len(starter_names)}")

        normalized_names = [_norm_text(name) for name in starter_names if _norm_text(name)]
        if len(set(normalized_names)) != len(normalized_names):
            corruption_score += 3.0
            corruption_flags.append(f"{side}_duplicate_starters")

        gk_count = sum(
            1
            for entry in starter_entries
            if str(entry.get("role_group") or "").strip().upper() == "GK"
            or str(entry.get("position_id") or "").strip() == "11"
        )
        if starter_entries and gk_count != 1:
            corruption_score += 3.0
            corruption_flags.append(f"{side}_gk_count:{gk_count}")

        for idx, player_name in enumerate(starter_names):
            starter_entry = starter_entries[idx] if idx < len(starter_entries) else {}
            is_goalkeeper = (
                idx == 0
                or str(starter_entry.get("role_group") or "").strip().upper() == "GK"
                or str(starter_entry.get("position_id") or "").strip() == "11"
            )
            plausibility = _player_plausibility(
                player_name,
                team_key,
                latest_player_meta,
                roster_by_player_key,
                players_by_team_key,
                roster_by_team_key,
            )
            player_key = _norm_text(player_name)
            fixture_ids = matchday_player_fixtures.get(match_date, {}).get(player_key, set())
            cross_fixture_flag = ""
            cross_fixture_score = 0.0
            if player_key and len(fixture_ids) > 1:
                cross_fixture_score = 2.0
                cross_fixture_flag = f"cross_fixture:{player_name}:{len(fixture_ids)}"

            base_score = float(plausibility["score"])
            base_flag = plausibility["flag"]
            if is_goalkeeper and plausibility["status"] == "untracked":
                base_score = 0.0
                base_flag = ""

            total_score = base_score + cross_fixture_score
            if base_flag:
                corruption_flags.append(plausibility["flag"])
            if cross_fixture_flag:
                corruption_flags.append(cross_fixture_flag)
            corruption_score += total_score
            collector.append(
                {
                    "name": player_name,
                    "status": plausibility["status"] if not cross_fixture_flag else "cross_fixture",
                    "known_team_keys": plausibility["known_team_keys"],
                    "score": round(total_score, 2),
                    "flags": [flag for flag in [base_flag, cross_fixture_flag] if flag],
                }
            )

    inspect_side(
        "home",
        home_key,
        fixture_lineup.get("home_starters", []),
        fixture_lineup.get("home_players", []),
        home_player_checks,
    )
    inspect_side(
        "away",
        away_key,
        fixture_lineup.get("away_starters", []),
        fixture_lineup.get("away_players", []),
        away_player_checks,
    )

    unique_flags = list(dict.fromkeys(flag for flag in corruption_flags if flag))
    lineup_input = _lineup_input_label(fixture_lineup)
    if corruption_score >= 3.0:
        trust_tier = TRUST_TIER_QUARANTINED
    elif lineup_input == "confirmed_xi" and corruption_score <= 1.0 and caps_trust_tier != TRUST_TIER_PROVISIONAL:
        trust_tier = TRUST_TIER_CONFIRMED
    else:
        trust_tier = TRUST_TIER_PROVISIONAL

    return {
        "lineup_input": lineup_input,
        "corruption_score": round(corruption_score, 2),
        "corruption_flags": unique_flags,
        "trust_tier": trust_tier,
        "home_player_checks": home_player_checks,
        "away_player_checks": away_player_checks,
    }


def _resolve_lineup_state(player_name: str, fixture_lineup: dict | None, is_home: bool) -> tuple[str, str]:
    if fixture_lineup is None:
        return "unknown", ""

    starter_names = fixture_lineup.get("home_players" if is_home else "away_players", [])
    bench_names = fixture_lineup.get("home_subs" if is_home else "away_subs", [])
    unavailable_names = fixture_lineup.get("home_unavailable" if is_home else "away_unavailable", [])

    starter_match = _lineup_match_name(player_name, starter_names)
    if starter_match:
        return ("starter" if _is_confirmed_lineup(fixture_lineup) else "expected_starter"), starter_match

    bench_match = _lineup_match_name(player_name, bench_names)
    if bench_match:
        return ("bench" if _is_confirmed_lineup(fixture_lineup) else "expected_bench"), bench_match

    unavailable_match = _lineup_match_name(player_name, unavailable_names)
    if unavailable_match:
        return ("not_in_squad" if _is_confirmed_lineup(fixture_lineup) else "expected_out"), unavailable_match

    return "unknown", ""


def _resolve_lineup_side(player_name: str, fixture_lineup: dict | None) -> tuple[bool | None, str]:
    if fixture_lineup is None:
        return None, ""

    home_candidates = (
        fixture_lineup.get("home_players", [])
        + fixture_lineup.get("home_subs", [])
        + fixture_lineup.get("home_unavailable", [])
    )
    away_candidates = (
        fixture_lineup.get("away_players", [])
        + fixture_lineup.get("away_subs", [])
        + fixture_lineup.get("away_unavailable", [])
    )

    home_match = _lineup_match_name(player_name, home_candidates)
    away_match = _lineup_match_name(player_name, away_candidates)

    if home_match and not away_match:
        return True, home_match
    if away_match and not home_match:
        return False, away_match
    return None, ""


def _team_pen_rate(team_summary: Optional[dict], shrink_func, shrink_matches: float) -> float:
    team_pen_rate = LEAGUE_AVG["penalties_per_match"]
    if team_summary is None:
        return team_pen_rate
    return shrink_func(
        team_summary.get("penalties_per_match", 0.0),
        team_summary.get("n_matches", 0.0),
        LEAGUE_AVG["penalties_per_match"],
        shrink_matches,
    )


def _penalty_share_prior(
    role: str,
    active_slot: str,
    lineup_state: str,
    *,
    penalty_transfer: bool = False,
) -> tuple[float, float]:
    role_key = (role or "").strip().lower()
    active_key = (active_slot or "").strip().lower()
    lineup_key = (lineup_state or "").strip().lower()
    if role_key not in {"primary", "secondary", "tertiary"}:
        return 0.0, 0.0

    if lineup_key not in {"starter", "expected_starter", "unknown"}:
        return 0.0, 0.0

    if active_key:
        if role_key != active_key:
            return 0.0, 0.0
        if penalty_transfer:
            # A promoted active taker should be priced much closer to a true
            # first taker than to the player's original slot in the hierarchy.
            transfer_confirmed = {
                "secondary": (0.80, 16.0),
                "tertiary": (0.72, 14.0),
            }
            transfer_expected = {
                "secondary": (0.74, 12.0),
                "tertiary": (0.66, 10.0),
            }
            transfer_map = transfer_expected if lineup_key == "expected_starter" else transfer_confirmed
            if role_key in transfer_map:
                return transfer_map[role_key]
        confirmed_active = {
            "primary": 0.80,
            "secondary": 0.60,
            "tertiary": 0.40,
        }
        expected_active = {
            "primary": 0.74,
            "secondary": 0.50,
            "tertiary": 0.36,
        }
        prior_map = expected_active if lineup_key == "expected_starter" else confirmed_active
        prior_share = prior_map.get(role_key, 0.0)
        prior_sample = 6.0 if lineup_key == "expected_starter" else 8.0
        return prior_share, prior_sample

    fallback = {
        "primary": 0.42,
        "secondary": 0.15,
        "tertiary": 0.06,
    }
    fallback_expected = {
        "primary": 0.36,
        "secondary": 0.12,
        "tertiary": 0.05,
    }
    prior_map = fallback_expected if lineup_key == "expected_starter" else fallback
    prior_share = prior_map.get(role_key, 0.0)
    prior_sample = 2.0 if lineup_key == "expected_starter" else 3.0
    return prior_share, prior_sample


def _compute_public_action(
    signal_confidence: str,
    lineup_status: str,
    ev: float,
    fair_odds: float,
    expected_minutes: float,
    gate_reason: str,
    min_ev: float,
) -> str:
    if (signal_confidence or "").strip().lower() == "low":
        return "no_action"
    if lineup_status != "confirmed_starter":
        return "no_action"
    if ev < min_ev:
        return "no_action"
    if fair_odds > PUBLIC_MAX_FAIR_ODDS:
        return "no_action"
    if expected_minutes < PUBLIC_MIN_EXPECTED_MINUTES:
        return "no_action"
    if gate_reason:
        return "no_action"
    return "surface"


def _compute_shadow_action(
    signal_confidence: str,
    lineup_status: str,
    ev: float,
    fair_odds: float,
    expected_minutes: float,
    min_ev: float,
) -> str:
    if (signal_confidence or "").strip().lower() == "low":
        return "no_action"
    if lineup_status not in {"confirmed_starter", "expected_starter"}:
        return "no_action"
    if ev < min_ev:
        return "no_action"
    if fair_odds > SHADOW_MAX_FAIR_ODDS:
        return "no_action"
    if expected_minutes < SHADOW_MIN_EXPECTED_MINUTES:
        return "no_action"
    return "shadow_track"


def _resolve_starter_entry(player_name: str, fixture_lineup: dict | None, is_home: bool) -> dict | None:
    if fixture_lineup is None:
        return None
    starter_entries = fixture_lineup.get("home_starters" if is_home else "away_starters", [])
    if not starter_entries:
        return None
    matched_name = _lineup_match_name(player_name, [entry.get("name", "") for entry in starter_entries])
    if not matched_name:
        return None
    for entry in starter_entries:
        if entry.get("name") == matched_name:
            return entry
    return None


def _usual_position_summary(player_history) -> dict:
    recent = list(player_history.matches)[-USUAL_POSITION_WINDOW:]
    valid_positions = []
    for match in recent:
        position = _coarse_position_text(match.get("position", ""))
        score = POSITION_SCORES.get(position)
        if score is None:
            continue
        valid_positions.append((position, score))

    if not valid_positions:
        return {
            "usual_position": "",
            "usual_position_score": None,
            "usual_position_share": 0.0,
            "usual_position_matches": 0,
        }

    counts: Dict[str, int] = defaultdict(int)
    for position, _ in valid_positions:
        counts[position] += 1

    usual_position = sorted(counts.items(), key=lambda item: (item[1], item[0]), reverse=True)[0][0]
    return {
        "usual_position": usual_position,
        "usual_position_score": POSITION_SCORES.get(usual_position),
        "usual_position_share": counts[usual_position] / len(valid_positions),
        "usual_position_matches": len(valid_positions),
    }


def _position_upgrade_summary(player_name: str, player_history, fixture_lineup: dict | None, is_home: bool) -> dict:
    starter_entry = _resolve_starter_entry(player_name, fixture_lineup, is_home)
    usual = _usual_position_summary(player_history)
    today_score = starter_entry.get("role_score") if starter_entry is not None else None
    today_group = starter_entry.get("role_group", "") if starter_entry is not None else ""
    formation = starter_entry.get("formation", "") if starter_entry is not None else ""
    usual_score = usual["usual_position_score"]
    upgrade_score = (
        int(today_score) - int(usual_score)
        if today_score is not None and usual_score is not None
        else None
    )
    position_upgrade = bool(
        starter_entry is not None
        and upgrade_score is not None
        and upgrade_score >= 2
        and usual["usual_position_share"] >= USUAL_POSITION_SHARE_MIN
    )
    return {
        "usual_position": usual["usual_position"],
        "usual_position_score": usual_score if usual_score is not None else "",
        "usual_position_share": usual["usual_position_share"],
        "usual_position_matches": usual["usual_position_matches"],
        "today_position_group": today_group,
        "today_position_score": today_score if today_score is not None else "",
        "today_formation": formation,
        "position_change_score": upgrade_score if upgrade_score is not None else "",
        "position_upgrade": int(position_upgrade),
    }


def _confirmed_role_adjustment(position_signal: dict, lineup_status: str) -> tuple[float, str]:
    """Return a capped non-penalty lambda multiplier from official XI role changes."""
    if lineup_status != "confirmed_starter":
        return 1.0, ""

    try:
        delta = int(position_signal.get("position_change_score"))
    except (TypeError, ValueError):
        return 1.0, ""

    if delta == 0:
        return 1.0, ""

    try:
        usual_matches = int(position_signal.get("usual_position_matches") or 0)
        usual_share = float(position_signal.get("usual_position_share") or 0.0)
    except (TypeError, ValueError):
        return 1.0, ""

    if usual_matches < ROLE_ADJUSTMENT_MIN_USUAL_MATCHES:
        return 1.0, ""

    capped_delta = max(-3, min(3, delta))
    raw_adjustment = capped_delta * ROLE_ADJUSTMENT_STEP
    confidence_weight = min(
        1.0,
        max(ROLE_ADJUSTMENT_CONFIDENCE_FLOOR, usual_share / USUAL_POSITION_SHARE_MIN),
    )
    factor = 1.0 + (raw_adjustment * confidence_weight)
    factor = max(ROLE_ADJUSTMENT_MIN_FACTOR, min(ROLE_ADJUSTMENT_MAX_FACTOR, factor))

    if abs(factor - 1.0) < 0.001:
        return 1.0, ""

    reason = (
        f"confirmed_role_delta={delta:+d};"
        f"usual={position_signal.get('usual_position', '')};"
        f"today={position_signal.get('today_position_group', '')};"
        f"weight={confidence_weight:.2f}"
    )
    return factor, reason


def _build_team_penalty_context(
    *,
    league_key: str,
    compared_at: str,
    match_date: str,
    home_team: str,
    away_team: str,
    team_name: str,
    team_key: str,
    opponent_name: str,
    opponent_key: str,
    is_home: bool,
    fixture_lineup: dict | None,
    hierarchy_entry: dict | None,
    team_penalty_event: dict | None,
    fixture_health: dict,
) -> dict:
    team_penalty_event = team_penalty_event or {}
    starter_names = fixture_lineup.get("home_players" if is_home else "away_players", []) if fixture_lineup else []
    bench_names = fixture_lineup.get("home_subs" if is_home else "away_subs", []) if fixture_lineup else []
    unavailable_names = fixture_lineup.get("home_unavailable" if is_home else "away_unavailable", []) if fixture_lineup else []

    def slot_state(slot: str) -> tuple[str, str]:
        slot_name = (hierarchy_entry or {}).get(slot, "")
        if not slot_name:
            return "", ""
        raw_state, matched_name = _resolve_lineup_state(slot_name, fixture_lineup, is_home)
        return _canonical_lineup_status(raw_state), matched_name

    primary_status, primary_match = slot_state("primary")
    secondary_status, secondary_match = slot_state("secondary")
    tertiary_status, tertiary_match = slot_state("tertiary")

    return {
        "league": league_key,
        "compared_at": compared_at,
        "match_date": match_date,
        "home_team": home_team,
        "away_team": away_team,
        "team": team_name,
        "team_key": team_key,
        "opponent": opponent_name,
        "opponent_key": opponent_key,
        "is_home": int(is_home),
        "lineup_input": _lineup_input_label(fixture_lineup),
        "trust_tier": fixture_health.get("trust_tier", TRUST_TIER_PROVISIONAL),
        "fixture_corruption_score": fixture_health.get("corruption_score", 0.0),
        "fixture_corruption_flags": fixture_health.get("corruption_flags", []),
        "team_lineup_status": _canonical_lineup_status((team_penalty_event or {}).get("lineup_status", "")),
        "starter_names": starter_names,
        "bench_names": bench_names,
        "unavailable_names": unavailable_names,
        "primary": (hierarchy_entry or {}).get("primary", ""),
        "secondary": (hierarchy_entry or {}).get("secondary", ""),
        "tertiary": (hierarchy_entry or {}).get("tertiary", ""),
        "primary_lineup_status": primary_status,
        "primary_match_name": primary_match,
        "secondary_lineup_status": secondary_status,
        "secondary_match_name": secondary_match,
        "tertiary_lineup_status": tertiary_status,
        "tertiary_match_name": tertiary_match,
        "active_taker_pre_match": team_penalty_event.get("active_taker", ""),
        "active_slot_pre_match": team_penalty_event.get("active_slot", ""),
        "penalty_transfer_pre_match": int(bool(team_penalty_event.get("penalty_transfer"))),
        "inherited_from_pre_match": team_penalty_event.get("inherited_from", ""),
        "transfer_level_pre_match": team_penalty_event.get("transfer_level", ""),
    }


def write_outputs(
    rows: List[dict],
    penalty_context_rows: List[dict],
    fixture_health_rows: List[dict],
    stats: dict,
    out_dir: str,
    compared_at: str,
    league_key: str,
) -> None:
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "goalscorer-live-comparison.csv")
    txt_path = os.path.join(out_dir, "goalscorer-live-comparison.txt")
    json_path = os.path.join(out_dir, "live-board.json")
    penalty_context_path = os.path.join(out_dir, "penalty-duty-context.json")
    snapshot_dir = os.path.join(out_dir, "live-history")
    stamp = compared_at.replace("-", "").replace(":", "").replace("T", "-").replace("Z", "")
    snapshot_csv_path = os.path.join(snapshot_dir, f"goalscorer-live-comparison-{stamp}.csv")
    snapshot_txt_path = os.path.join(snapshot_dir, f"goalscorer-live-comparison-{stamp}.txt")
    snapshot_json_path = os.path.join(snapshot_dir, f"live-board-{stamp}.json")
    snapshot_penalty_context_path = os.path.join(snapshot_dir, f"penalty-duty-context-{stamp}.json")

    live_payload = {
        "schema_version": 1,
        "generated_at": compared_at,
        "league": league_key,
        "row_count": len(rows),
        "stats": stats,
        "fixtures": fixture_health_rows,
        "rows": rows,
    }
    penalty_context_payload = {
        "schema_version": 1,
        "generated_at": compared_at,
        "league": league_key,
        "row_count": len(penalty_context_rows),
        "rows": penalty_context_rows,
    }

    _write_csv(csv_path, rows)
    _write_json(json_path, live_payload)
    _write_json(penalty_context_path, penalty_context_payload)
    os.makedirs(snapshot_dir, exist_ok=True)
    _write_csv(snapshot_csv_path, rows)
    _write_json(snapshot_json_path, live_payload)
    _write_json(snapshot_penalty_context_path, penalty_context_payload)

    with open(txt_path, "w", encoding="utf-8") as handle:
        handle.write("Goalscorer Live Comparison\n")
        handle.write("==========================\n\n")
        handle.write(f"Compared At             {compared_at}\n\n")
        for key in (
            "historical_rows",
            "odds_rows",
            "matched_rows",
            "missing_player_history",
            "missing_team_mapping",
            "fallback_rows",
            "qualified_rows",
            "roster_resolved_rows",
            "high_confidence_rows",
            "medium_confidence_rows",
            "low_confidence_rows",
            "public_high_signals",
            "public_caveat_signals",
            "shadow_track_rows",
            "penalty_transfer_rows",
            "position_upgrade_rows",
            "role_adjusted_rows",
            "fixtures_with_confirmed_lineups",
            "fixtures_with_expected_lineups",
            "fixtures_clean",
            "fixtures_degraded",
            "fixtures_quarantined",
            "confirmed_starter_rows",
            "confirmed_bench_rows",
            "expected_starter_rows",
            "expected_bench_rows",
            "expected_out_rows",
            "not_in_squad_rows",
        ):
            handle.write(f"{key.replace('_', ' ').title():<24} {stats.get(key, 0):,}\n")
        handle.write(f"\nAverage EV               {stats.get('avg_ev', 0.0):.4f}\n")
    with open(snapshot_txt_path, "w", encoding="utf-8") as handle:
        handle.write(Path(txt_path).read_text(encoding="utf-8"))
    print(f"  Saved: {csv_path}")
    print(f"  Saved: {txt_path}")
    print(f"  Saved: {json_path}")
    print(f"  Saved: {penalty_context_path}")
    print(f"  Saved: {snapshot_csv_path}")
    print(f"  Saved: {snapshot_txt_path}")
    print(f"  Saved: {snapshot_json_path}")
    print(f"  Saved: {snapshot_penalty_context_path}")


def _prediction_roster(quoted, lineup, fixture, resolve, team_key, historical_goalkeepers=None):
    """Separate sporting population from available bookmaker selections.

    Unresolved squads remain research-only. Explicit goalkeeper entries can be
    omitted: the existing unallocated non-penalty share retains that tiny mass.
    No context entry is an odds quote or may be written as a selection.
    """
    population = []
    statuses = {}
    for side in ("home", "away"):
        key = team_key(fixture[f"{side}_team"])
        originals = [c for c in quoted if c["player_team_key"] == key]
        if not originals:
            continue
        starters = (lineup or {}).get(f"{side}_players", [])
        subs = (lineup or {}).get(f"{side}_subs", [])
        names = starters + subs
        valid = ((_is_confirmed_lineup(lineup) or _is_expected_lineup(lineup)) and len(starters) == 11
                 and len({_norm_text(n) for n in names}) == len(names))
        keepers = {_norm_text(e["name"]) for e in (lineup or {}).get(f"{side}_starters", [])
                   if str(e.get("role_group", "")).upper() == "GK"}
        substitute_entries = {_norm_text(e.get("name", "")): e
                              for e in (lineup or {}).get(f"{side}_substitute_entries", [])}
        starter_entries = {_norm_text(e.get("name", "")): e
                           for e in (lineup or {}).get(f"{side}_starters", [])}
        keepers.update(name for name, entry in substitute_entries.items() if entry.get("role_group") == "GK")
        keepers.update(name for (team, name), first_seen in (historical_goalkeepers or {}).items()
                       if team == key and first_seen < fixture["match_date"])
        context = []
        identities = set()
        if valid:
            for name in names:
                if _norm_text(name) in keepers:
                    continue
                # This input supplies fixture identity only; it is never emitted.
                context_input = dict(fixture, player_name=name, player_team=fixture[f"{side}_team"],
                                     odds_decimal=0.0, implied_prob=0.0, bookmaker="")
                candidate = resolve(context_input, lineup)
                entry = (starter_entries if name in starters else substitute_entries).get(_norm_text(name), {})
                position_priors = {"DEF": "DC", "DMC": "DMC", "MID": "MC", "AM": "AMC", "FW": "FW"}
                prior_id = ("lineup:" + entry["lineup_player_key"] if entry.get("lineup_player_key") else
                            "fotmob:" + str(entry["player_id"]) if entry.get("player_id") else "")
                if candidate is None and prior_id and entry.get("role_group") in position_priors:
                    # An identified player with no Understat appearances receives the
                    # model's existing position prior, never invented history.
                    candidate = dict(originals[0], odds_row=context_input,
                        player_meta={"player_name": name, "source": "lineup_position_prior"},
                        player_id=prior_id, position=position_priors[entry["role_group"]],
                        player_recent=None, player_long=None, history_minutes=0.0, roster_avg_minutes=None,
                        expected_minutes=EXPECTED_STARTER_MINUTES if name in starters else EXPECTED_BENCH_MINUTES,
                        history_gap_days=None, history_stale=False, stacked_features={},
                        context_only_prior=True, outside_prediction_roster=False)
                identity = (candidate["player_id"], candidate["player_team_key"]) if candidate else None
                if candidate is None or candidate["player_team_key"] != key or identity in identities:
                    valid = False
                    break
                identities.add(identity)
                context.append(candidate)
        if not valid:
            statuses[key] = "incomplete_roster"
            population.extend(originals)
            continue
        statuses[key] = "confirmed_roster" if _is_confirmed_lineup(lineup) else "expected_roster"
        if any(c.get("context_only_prior") and c["odds_row"]["player_name"] in starters for c in context):
            statuses[key] = "estimated_roster"
        population.extend(context)
        # Keep an output for stale/out-of-squad quotes, but never let them
        # enter the independent denominator or generate an actionable price.
        for candidate in originals:
            if (candidate["player_id"], key) not in identities:
                candidate["outside_prediction_roster"] = True
                population.append(candidate)
    return population, statuses


def main() -> None:
    parser = argparse.ArgumentParser(description="Live pre-match comparison for ATGS odds")
    parser.add_argument("--data", nargs="+", default=DEFAULT_DATA, help="Historical player-log CSVs or globs")
    parser.add_argument("--league", choices=sorted(UNDERSTAT_LEAGUE_SLUGS), default="serie-a", help="League for Understat live-roster resolution")
    parser.add_argument("--odds", default=DEFAULT_ODDS, help="Canonical ATGS odds history CSV")
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--bookmaker", default="")
    parser.add_argument("--min-ev", type=float, default=0.05, help="Legacy EV floor; public surface uses at least 8% regardless")
    parser.add_argument("--public-min-ev", type=float, default=PUBLIC_SURFACE_MIN_EV, help="Minimum EV for public surface actions")
    parser.add_argument("--shadow-min-ev", type=float, default=SHADOW_TRACK_MIN_EV, help="Minimum EV for shadow tracking")
    parser.add_argument("--all-captures", action="store_true")
    parser.add_argument("--lineups", default="", help="Optional confirmed-lineup JSON for penalty-transfer detection")
    parser.add_argument("--penalty-hierarchy", default=DEFAULT_PENALTY_HIERARCHY, help="Penalty taker hierarchy JSON")
    parser.add_argument("--penalty-baseline-evidence", default=DEFAULT_PENALTY_BASELINE_EVIDENCE, help="Optional penalty baseline evidence JSON")
    parser.add_argument("--penalty-baseline-overrides", default=DEFAULT_PENALTY_BASELINE_OVERRIDES, help="Optional manual penalty baseline override JSON")
    parser.add_argument(
        "--skip-roster-fetch",
        action="store_true",
        help="Use historical player metadata only; intended for deterministic parity tests",
    )
    parser.add_argument("--v2-repair", action="store_true", help="Enable research-only minutes/share repair")
    args = parser.parse_args()

    print("\n" + "=" * 64)
    print("  IL MARGINE - Goalscorer Live Comparison")
    print("=" * 64)

    model_mod = runpy.run_path(str(ROOT / "scripts" / "goalscorer-model.py"), run_name="goalscorer_model")
    model_mod["V2_REPAIR_ENABLED"] = bool(args.v2_repair)
    load_match_logs = model_mod["load_match_logs"]
    load_match_logs.__globals__["V2_REPAIR_ENABLED"] = bool(args.v2_repair)
    PlayerHistory = model_mod["PlayerHistory"]
    TeamHistory = model_mod["TeamHistory"]
    RECENT_WINDOW = model_mod["RECENT_WINDOW"]
    LONG_WINDOW = model_mod["LONG_WINDOW"]
    MIN_PLAYER_MATCHES = model_mod["MIN_PLAYER_MATCHES"]
    globals()["LEAGUE_AVG"] = model_mod["LEAGUE_AVG"]
    expected_minutes_from_summary = model_mod["expected_minutes_from_summary"]
    expected_minutes_for_lineup = model_mod["expected_minutes_for_lineup"]
    allocate_team_shares = model_mod["allocate_team_shares"]
    build_player_propensity = model_mod["build_player_propensity"]
    build_player_raw_share = model_mod["build_player_raw_share"]
    build_team_expected_npxg = model_mod["build_team_expected_npxg"]
    build_penalty_component = model_mod["build_penalty_component"]
    league_avg_for = model_mod["league_avg_for"]
    infer_league_penalties_per_match = model_mod["infer_league_penalties_per_match"]
    prob_at_least_one = model_mod["prob_at_least_one"]
    shrink_func = model_mod["_shrink"]
    TEAM_SHRINK_MATCHES = model_mod["TEAM_SHRINK_MATCHES"]
    UNALLOCATED_SHARE_FLOOR = model_mod["UNALLOCATED_SHARE_FLOOR"]
    team_key_func = model_mod["_team_key"]
    coarse_position = model_mod["coarse_position"]
    position_prior = model_mod["position_prior"]
    penalty_hierarchy = load_penalty_hierarchy(ROOT / args.penalty_hierarchy, team_key_func=team_key_func)
    public_min_ev = max(args.min_ev, args.public_min_ev)
    shadow_min_ev = args.shadow_min_ev

    # Retain keeper identities for squad completeness without feeding keeper
    # rows into the existing outfield rate/penalty estimators.
    history_with_keepers = load_match_logs(args.data, include_goalkeepers=True)
    historical_goalkeepers = {}
    historical_rows = []
    for row in history_with_keepers:
        if str(row.position or "").upper().startswith("GK"):
            historical_goalkeepers.setdefault((row.team_key, _norm_text(row.player_name)), row.match_date_str)
        else:
            historical_rows.append(row)
    observed_penalty_rate = infer_league_penalties_per_match(historical_rows)
    model_mod["LEAGUE_AVG"].clear()
    model_mod["LEAGUE_AVG"].update(league_avg_for(args.league, observed_penalty_rate))
    globals()["LEAGUE_AVG"] = model_mod["LEAGUE_AVG"]
    odds_rows = load_odds_rows(args.odds, bookmaker_filter=args.bookmaker, league=args.league) if Path(args.odds).exists() else []
    if not Path(args.odds).exists():
        print("No odds archive available: exporting lineup forecasts without bookmaker quotes.")
    if not args.all_captures:
        odds_rows = latest_rows_per_market(odds_rows)
    compared_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    lineup_map = load_confirmed_lineup_map(args.lineups, team_key_func)
    from fair_odds_board import seed_lineup_context, fingerprint
    odds_rows = seed_lineup_context(odds_rows, lineup_map)
    penalty_baseline_evidence = load_penalty_baseline_evidence(str(ROOT / args.penalty_baseline_evidence), team_key_func)
    penalty_baseline_overrides = load_penalty_baseline_overrides(str(ROOT / args.penalty_baseline_overrides), team_key_func)
    matchday_player_fixtures = _build_matchday_player_fixtures(lineup_map)

    latest_player_meta: Dict[str, dict] = {}
    players_by_team_key: Dict[str, List[dict]] = defaultdict(list)
    for row in historical_rows:
        key = _norm_text(row.player_name)
        current = latest_player_meta.get(key)
        if current is None or row.match_date_str > current["match_date"]:
            latest_position = coarse_position(row.position)
            if args.v2_repair and latest_position.upper() == "SUB":
                latest_position = str((current or {}).get("position") or "Unknown")
            latest_player_meta[key] = {
                "player_id": row.player_id,
                "team": row.team,
                "team_key": row.team_key,
                "position": latest_position,
                "player_key": key,
                "match_date": row.match_date_str,
                "games": 0.0,
                "minutes": 0.0,
                "source": "history",
            }
    for meta in latest_player_meta.values():
        players_by_team_key[meta["team_key"]].append(meta)

    roster_seasons = {_fixture_season_start(row["match_date"]) for row in odds_rows if row.get("match_date")}
    if args.skip_roster_fetch:
        roster_by_player_key, roster_by_team_key = {}, {}
    else:
        roster_by_player_key, roster_by_team_key = _load_understat_rosters(
            roster_seasons,
            team_key_func,
            UNDERSTAT_LEAGUE_SLUGS[args.league],
        )

    player_histories: Dict[str, object] = defaultdict(PlayerHistory)
    team_histories: Dict[str, object] = defaultdict(TeamHistory)
    player_latest_history_date: Dict[str, object] = {}

    from team_xg_context import load_context, scorer_summary, time_utc
    context_cutoff = time_utc(compared_at)
    published_context, context_hash = load_context(context_cutoff)
    historical_club_xg = defaultdict(list)

    def current_team_summary(key, name, day):
        base = team_histories[key].summary()
        if not published_context or day < context_cutoff.date().isoformat():
            return base
        return scorer_summary(base, historical_club_xg[key], published_context,
                              args.league, name, day, model_mod["FORM_DECAY"])

    def apply_history_batch(batch: List[object]) -> None:
        team_match_summaries: Dict[tuple[str, str, bool], dict] = {}
        for row in batch:
            team_match_key = (row.team_key, row.opponent_key, row.is_home)
            summary = team_match_summaries.setdefault(
                team_match_key,
                {"team_npxg": None, "team_xg": None, "team_xga": None, "team_penalties_attempted": 0},
            )
            if row.team_xg is not None and summary["team_xg"] is None:
                summary["team_xg"] = row.team_xg
            if row.team_xga is not None and summary["team_xga"] is None:
                summary["team_xga"] = row.team_xga
            summary["team_penalties_attempted"] += row.penalties_attempted

        for summary in team_match_summaries.values():
            if summary["team_xg"] is not None:
                summary["team_npxg"] = max(
                    0.0,
                    summary["team_xg"] - (summary["team_penalties_attempted"] * LEAGUE_AVG["penalty_conversion"]),
                )

        for row in batch:
            opponent_summary = team_histories[row.opponent_key].summary()
            opponent_xga_pre = (
                opponent_summary["xga_per_match"]
                if opponent_summary is not None
                else LEAGUE_AVG["team_xga_per_match"]
            )
            team_match = team_match_summaries[(row.team_key, row.opponent_key, row.is_home)]
            player_histories[row.player_id].add_match(
                {
                    "minutes": row.minutes,
                    "started": row.started,
                    "position": row.position,
                    "goals": row.goals,
                    "shots": row.shots,
                    "xg": row.xg,
                    "npxg": row.npxg,
                    "np_goals": _np_goals(row.goals, row.penalties_scored),
                    "penalties_scored": row.penalties_scored,
                    "penalties_attempted": row.penalties_attempted,
                    "team_penalties_attempted": team_match["team_penalties_attempted"],
                    "opp_xga_pre": opponent_xga_pre,
                }
            )
            latest_seen = player_latest_history_date.get(row.player_id)
            if latest_seen is None or row.match_date > latest_seen:
                player_latest_history_date[row.player_id] = row.match_date

        for (team_key, opponent_key, home), summary in team_match_summaries.items():
            team_histories[team_key].add_match(summary)
            if published_context:
                historical_club_xg[team_key].append((batch[0].match_date_str,opponent_key,home,summary["team_xg"],summary["team_xga"]))

    history_index = 0
    results: List[dict] = []
    board_forecasts: List[dict] = []
    penalty_context_rows: List[dict] = []
    fixture_health_rows: List[dict] = []
    stats = {
        "team_context_sha256": context_hash,
        "historical_rows": len(historical_rows),
        "odds_rows": sum(not r.get("board_context_only") for r in odds_rows),
        "matched_rows": 0,
        "missing_player_history": 0,
        "missing_team_mapping": 0,
        "fallback_rows": 0,
        "qualified_rows": 0,
        "roster_resolved_rows": 0,
        "high_confidence_rows": 0,
        "medium_confidence_rows": 0,
        "low_confidence_rows": 0,
        "public_high_signals": 0,
        "public_caveat_signals": 0,
        "shadow_track_rows": 0,
        "penalty_transfer_rows": 0,
        "position_upgrade_rows": 0,
        "role_adjusted_rows": 0,
        "fixtures_with_confirmed_lineups": 0,
        "fixtures_with_expected_lineups": 0,
        "fixtures_clean": 0,
        "fixtures_degraded": 0,
        "fixtures_quarantined": 0,
        "confirmed_starter_rows": 0,
        "confirmed_bench_rows": 0,
        "expected_starter_rows": 0,
        "expected_bench_rows": 0,
        "expected_out_rows": 0,
        "not_in_squad_rows": 0,
        "avg_ev": 0.0,
    }

    def resolve_candidate(odds_row: dict, fixture_lineup: dict | None = None) -> Optional[dict]:
        home_team = odds_row["home_team"]
        away_team = odds_row["away_team"]
        home_key = team_key_func(home_team)
        away_key = team_key_func(away_team)
        player_meta = _resolve_player_meta(
            odds_row["player_name"],
            home_key,
            away_key,
            latest_player_meta,
            players_by_team_key,
            roster_by_player_key,
            roster_by_team_key,
        )
        if player_meta is None:
            stats["missing_player_history"] += 1
            return None

        if player_meta.get("source") == "live_roster":
            stats["roster_resolved_rows"] += 1

        player_team = odds_row["player_team"] or player_meta.get("team") or ""
        player_team_key = team_key_func(player_team)
        if player_team_key not in {home_key, away_key}:
            roster_team_keys = [team_key for team_key in player_meta.get("team_keys", []) if team_key in {home_key, away_key}]
            if len(roster_team_keys) == 1:
                player_team_key = roster_team_keys[0]
                player_team = home_team if player_team_key == home_key else away_team
            elif fixture_lineup is not None:
                inferred_is_home, _ = _resolve_lineup_side(odds_row["player_name"], fixture_lineup)
                if inferred_is_home is True:
                    player_team_key = home_key
                    player_team = home_team
                elif inferred_is_home is False:
                    player_team_key = away_key
                    player_team = away_team
        if player_team_key == home_key:
            opponent = away_team
            opponent_key = away_key
            is_home = True
        elif player_team_key == away_key:
            opponent = home_team
            opponent_key = home_key
            is_home = False
        else:
            stats["missing_team_mapping"] += 1
            return None

        player_id = player_meta["player_id"]
        position = player_meta.get("position", "")
        player_recent = player_histories[player_id].summary(RECENT_WINDOW)
        player_long = player_histories[player_id].summary(LONG_WINDOW)
        latest_history_date = player_latest_history_date.get(player_id)
        fixture_date = datetime.strptime(odds_row["match_date"][:10], "%Y-%m-%d").date()
        history_gap_days = (
            (fixture_date - latest_history_date).days
            if latest_history_date is not None
            else None
        )
        history_stale = history_gap_days is not None and history_gap_days > STALE_HISTORY_DAYS
        if history_stale:
            player_recent = None
            player_long = None
        opponent_summary = current_team_summary(opponent_key, opponent, fixture_date.isoformat())
        stacked_features = _stacked_signal_features(player_histories[player_id], opponent_summary)
        roster_games = player_meta.get("games", 0.0) or 0.0
        roster_minutes = player_meta.get("minutes", 0.0) or 0.0
        roster_avg_minutes = (roster_minutes / roster_games) if roster_games > 0 else None
        history_minutes = float(sum(match["minutes"] for match in player_histories[player_id].matches))
        expected_minutes = expected_minutes_from_summary(player_recent, None)
        if player_recent is None and roster_avg_minutes is not None:
            expected_minutes = max(5.0, min(80.0, roster_avg_minutes))

        return {
            "odds_row": odds_row,
            "player_meta": player_meta,
            "player_id": player_id,
            "player_team": player_team,
            "player_team_key": player_team_key,
            "opponent": opponent,
            "opponent_key": opponent_key,
            "is_home": is_home,
            "position": position,
            "player_recent": player_recent,
            "player_long": player_long,
            "roster_avg_minutes": roster_avg_minutes,
            "history_minutes": history_minutes,
            "history_gap_days": history_gap_days,
            "history_stale": history_stale,
            "expected_minutes": expected_minutes,
            "stacked_features": stacked_features,
        }

    def evaluate_fixture_rows(fixture_rows: List[dict]) -> None:
        fixture_sample = fixture_rows[0]
        fixture_home_key = team_key_func(fixture_sample["home_team"])
        fixture_away_key = team_key_func(fixture_sample["away_team"])
        fixture_lineup = (
            lineup_map.get((fixture_sample["match_date"], fixture_home_key, fixture_away_key))
            or lineup_map.get(("", fixture_home_key, fixture_away_key))
        )
        fixture_health = _compute_fixture_health(
            fixture_lineup=fixture_lineup,
            match_date=fixture_sample["match_date"],
            home_key=fixture_home_key,
            away_key=fixture_away_key,
            latest_player_meta=latest_player_meta,
            roster_by_player_key=roster_by_player_key,
            players_by_team_key=players_by_team_key,
            roster_by_team_key=roster_by_team_key,
            matchday_player_fixtures=matchday_player_fixtures,
        )
        fixture_health_rows.append(
            {
                "match_date": fixture_sample["match_date"],
                "home_team": fixture_sample["home_team"],
                "away_team": fixture_sample["away_team"],
                "league": args.league,
                "competition": fixture_sample.get("competition", ""),
                "bookmaker": fixture_sample.get("bookmaker", ""),
                "lineup_input": fixture_health["lineup_input"],
                "trust_tier": fixture_health["trust_tier"],
                "corruption_score": fixture_health["corruption_score"],
                "corruption_flags": fixture_health["corruption_flags"],
                "home_player_checks": fixture_health["home_player_checks"],
                "away_player_checks": fixture_health["away_player_checks"],
            }
        )
        if fixture_health["trust_tier"] == TRUST_TIER_CONFIRMED:
            stats["fixtures_clean"] += 1
        elif fixture_health["trust_tier"] == TRUST_TIER_QUARANTINED:
            stats["fixtures_quarantined"] += 1
        else:
            stats["fixtures_degraded"] += 1

        resolved_rows = []
        for odds_row in fixture_rows:
            candidate = resolve_candidate(odds_row, fixture_lineup)
            if candidate is not None:
                resolved_rows.append(candidate)

        if not resolved_rows:
            return

        model_rows, allocation_status = _prediction_roster(
            resolved_rows, fixture_lineup, fixture_sample, resolve_candidate, team_key_func, historical_goalkeepers,
        ) if not args.v2_repair else (resolved_rows, {})

        if _is_confirmed_lineup(fixture_lineup):
            stats["fixtures_with_confirmed_lineups"] += 1
        elif _is_expected_lineup(fixture_lineup):
            stats["fixtures_with_expected_lineups"] += 1

        team_penalty_events: Dict[str, dict] = {}
        if fixture_lineup is not None:
            team_penalty_events[fixture_home_key] = {
                **penalty_transfer_info(
                    penalty_hierarchy.get(fixture_home_key),
                    fixture_lineup.get("home_players", []),
                ),
                "lineup_status": fixture_lineup.get("home_status", ""),
            }
            team_penalty_events[fixture_away_key] = {
                **penalty_transfer_info(
                    penalty_hierarchy.get(fixture_away_key),
                    fixture_lineup.get("away_players", []),
                ),
                "lineup_status": fixture_lineup.get("away_status", ""),
            }

        penalty_context_rows.append(
            _build_team_penalty_context(
                league_key=args.league,
                compared_at=compared_at,
                match_date=fixture_sample["match_date"],
                home_team=fixture_sample["home_team"],
                away_team=fixture_sample["away_team"],
                team_name=fixture_sample["home_team"],
                team_key=fixture_home_key,
                opponent_name=fixture_sample["away_team"],
                opponent_key=fixture_away_key,
                is_home=True,
                fixture_lineup=fixture_lineup,
                hierarchy_entry=penalty_hierarchy.get(fixture_home_key),
                team_penalty_event=team_penalty_events.get(fixture_home_key, {}),
                fixture_health=fixture_health,
            )
        )
        penalty_context_rows.append(
            _build_team_penalty_context(
                league_key=args.league,
                compared_at=compared_at,
                match_date=fixture_sample["match_date"],
                home_team=fixture_sample["home_team"],
                away_team=fixture_sample["away_team"],
                team_name=fixture_sample["away_team"],
                team_key=fixture_away_key,
                opponent_name=fixture_sample["home_team"],
                opponent_key=fixture_home_key,
                is_home=False,
                fixture_lineup=fixture_lineup,
                hierarchy_entry=penalty_hierarchy.get(fixture_away_key),
                team_penalty_event=team_penalty_events.get(fixture_away_key, {}),
                fixture_health=fixture_health,
            )
        )

        quoted_object_ids = {id(c) for c in resolved_rows}
        for candidate in resolved_rows + [c for c in model_rows if id(c) not in quoted_object_ids]:
            count_quote = int(id(candidate) in quoted_object_ids and not candidate["odds_row"].get("board_context_only"))
            player_display_name = candidate["player_meta"].get("player_name", candidate["odds_row"]["player_name"])
            lineup_state, lineup_match_name = _resolve_lineup_state(player_display_name, fixture_lineup, candidate["is_home"])
            if candidate.get("outside_prediction_roster"):
                lineup_state = "not_in_squad"
            candidate["lineup_state"] = lineup_state
            candidate["lineup_match_name"] = lineup_match_name

            if args.v2_repair:
                candidate["expected_minutes"] = expected_minutes_for_lineup(
                    candidate["player_recent"],
                    lineup_state,
                )
            if lineup_state == "starter":
                if not args.v2_repair:
                    candidate["expected_minutes"] = CONFIRMED_STARTER_MINUTES
                stats["confirmed_starter_rows"] += count_quote
            elif lineup_state == "expected_starter":
                if not args.v2_repair:
                    candidate["expected_minutes"] = max(candidate["expected_minutes"], EXPECTED_STARTER_MINUTES)
                stats["expected_starter_rows"] += count_quote
            elif lineup_state == "bench":
                if not args.v2_repair:
                    candidate["expected_minutes"] = CONFIRMED_BENCH_MINUTES
                stats["confirmed_bench_rows"] += count_quote
            elif lineup_state == "expected_bench":
                if not args.v2_repair:
                    candidate["expected_minutes"] = min(candidate["expected_minutes"], EXPECTED_BENCH_MINUTES)
                stats["expected_bench_rows"] += count_quote
            elif lineup_state == "not_in_squad":
                candidate["expected_minutes"] = 0.0
                stats["not_in_squad_rows"] += count_quote
            elif lineup_state == "expected_out":
                candidate["expected_minutes"] = 0.0
                stats["expected_out_rows"] += count_quote

        team_buckets: Dict[str, List[dict]] = defaultdict(list)
        unique_predictions: Dict[tuple[str, str], dict] = {}
        for candidate in model_rows:
            unique_key = (candidate["player_id"], candidate["player_team_key"])
            if unique_key not in unique_predictions:
                unique_predictions[unique_key] = candidate
                team_buckets[candidate["player_team_key"]].append(candidate)

        computed_predictions: Dict[tuple[str, str], dict] = {}
        for team_key, team_candidates in team_buckets.items():
            sample = team_candidates[0]
            match_day = fixture_sample["match_date"][:10]
            team_summary = current_team_summary(team_key, sample["player_team"], match_day)
            opponent_summary = current_team_summary(sample["opponent_key"], sample["opponent"], match_day)
            team_pen_rate = _team_pen_rate(team_summary, shrink_func, TEAM_SHRINK_MATCHES)
            (
                team_expected_npxg,
                attack_factor,
                opp_factor,
                _attack_fallback,
                _defense_fallback,
            ) = build_team_expected_npxg(team_summary, opponent_summary, sample["is_home"])

            for candidate in team_candidates:
                player_display_name = candidate["player_meta"].get("player_name", candidate["odds_row"]["player_name"])
                hierarchy_entry = penalty_hierarchy.get(candidate["player_team_key"])
                team_penalty_event = team_penalty_events.get(candidate["player_team_key"], {})
                evidence_entry = penalty_baseline_evidence.get(candidate["player_team_key"], {}).get(_norm_text(player_display_name), {})
                penalty_role = penalty_role_for_player(hierarchy_entry, player_display_name)
                manual_override = _select_penalty_baseline_override(
                    penalty_baseline_overrides,
                    team_key=candidate["player_team_key"],
                    player_name=player_display_name,
                    penalty_role=penalty_role,
                    active_slot=str(team_penalty_event.get("active_slot") or ""),
                    lineup_state=str(candidate.get("lineup_state") or ""),
                )
                evidence_share = float(evidence_entry.get("share", 0.0) or 0.0)
                evidence_sample = float(evidence_entry.get("sample", 0.0) or 0.0)
                evidence_source = str(evidence_entry.get("source") or "").strip()
                override_share = float(manual_override.get("share", 0.0) or 0.0)
                override_sample = float(manual_override.get("sample", 0.0) or 0.0)
                override_source = str(manual_override.get("source") or "").strip()
                override_note = str(manual_override.get("note") or "").strip()
                if override_sample > 0:
                    if evidence_sample > 0:
                        combined_sample = evidence_sample + override_sample
                        evidence_share = ((evidence_share * evidence_sample) + (override_share * override_sample)) / combined_sample
                        evidence_sample = combined_sample
                        evidence_source = "+".join(part for part in [evidence_source, override_source] if part)
                    else:
                        evidence_share = override_share
                        evidence_sample = override_sample
                        evidence_source = override_source
                hierarchy_share_prior, hierarchy_share_prior_weight = _penalty_share_prior(
                    penalty_role,
                    team_penalty_event.get("active_slot", ""),
                    candidate.get("lineup_state", "unknown"),
                    penalty_transfer=bool(team_penalty_event.get("penalty_transfer")),
                )

                if candidate.get("lineup_state") == "not_in_squad":
                    propensity = 0.0
                    base_rate = 0.0
                    method = "model"
                    raw_share = 0.0
                    share_prior = 0.0
                    penalty_lambda = 0.0
                    penalty_share = 0.0
                    baseline_penalty_share = 0.0
                    baseline_penalty_sample = 0.0
                    baseline_penalty_source = "none"
                    career_player_penalties = 0.0
                    career_team_penalties = 0.0
                    career_penalty_share = 0.0
                    hierarchy_penalty_boost_xg = 0.0
                else:
                    propensity, base_rate, method = build_player_propensity(
                        candidate["player_recent"],
                        candidate["player_long"],
                        candidate["position"],
                        candidate["expected_minutes"],
                    )
                    raw_share = build_player_raw_share(
                        candidate["player_recent"],
                        team_summary,
                        candidate["position"],
                        candidate["expected_minutes"],
                    )
                    team_npxg_prior = team_summary.get("npxg_per_match", LEAGUE_AVG["team_npxg_per_match"]) if team_summary else LEAGUE_AVG["team_npxg_per_match"]
                    team_npxg_prior = max(
                        float(team_npxg_prior or LEAGUE_AVG["team_npxg_per_match"]),
                        LEAGUE_AVG["team_npxg_per_match"] * 0.75,
                    )
                    share_prior = (position_prior(candidate["position"]) / team_npxg_prior) * (
                        max(candidate["expected_minutes"], 1.0) / 90.0
                    )
                    if candidate.get("context_only_prior"):
                        raw_share = share_prior
                    penalty_lambda = 0.0
                    penalty_share = 0.0
                    baseline_penalty_share = 0.0
                    baseline_penalty_sample = 0.0
                    baseline_penalty_source = "none"
                    career_player_penalties = 0.0
                    career_team_penalties = 0.0
                    career_penalty_share = 0.0
                    hierarchy_penalty_boost_xg = 0.0
                    if method == "model":
                        baseline_penalty_lambda, _baseline_share, baseline_meta = build_penalty_component(
                            candidate["player_recent"],
                            candidate["player_long"],
                            team_summary,
                            candidate["expected_minutes"],
                            prior_share=0.0,
                            prior_sample=1.5,
                            evidence_share=evidence_share,
                            evidence_sample=evidence_sample,
                            evidence_source=evidence_source,
                            league_avg=LEAGUE_AVG,
                        )
                        baseline_penalty_share = float(baseline_meta.get("baseline_share", 0.0) or 0.0)
                        baseline_penalty_sample = float(baseline_meta.get("baseline_sample", 0.0) or 0.0)
                        baseline_penalty_source = str(baseline_meta.get("baseline_source") or "none")
                        career_player_penalties = float(baseline_meta.get("career_player_penalties", 0.0) or 0.0)
                        career_team_penalties = float(baseline_meta.get("career_team_penalties", 0.0) or 0.0)
                        career_penalty_share = float(baseline_meta.get("career_penalty_share", 0.0) or 0.0)
                        penalty_lambda, penalty_share, penalty_meta = build_penalty_component(
                            candidate["player_recent"],
                            candidate["player_long"],
                            team_summary,
                            candidate["expected_minutes"],
                            prior_share=hierarchy_share_prior,
                            prior_sample=(
                                hierarchy_share_prior_weight if hierarchy_share_prior_weight > 0 else 1.5
                            ) if args.v2_repair else hierarchy_share_prior_weight,
                            evidence_share=evidence_share,
                            evidence_sample=evidence_sample,
                            evidence_source=evidence_source,
                            league_avg=LEAGUE_AVG,
                        )
                        hierarchy_penalty_boost_xg = max(0.0, penalty_lambda - baseline_penalty_lambda)
                computed_predictions[(candidate["player_id"], candidate["player_team_key"])] = {
                    "base_rate": base_rate,
                    "method": method,
                    "propensity": propensity,
                    "raw_share": raw_share,
                    "share_prior": share_prior,
                    "fallback_share_weight": propensity,
                    "share_eligible": candidate.get("lineup_state") not in {"not_in_squad", "expected_out"},
                    "penalty_lambda": penalty_lambda,
                    "penalty_share": penalty_share,
                    "baseline_penalty_share": baseline_penalty_share if method == "model" else 0.0,
                    "baseline_penalty_sample": baseline_penalty_sample if method == "model" else 0.0,
                    "baseline_penalty_source": baseline_penalty_source if method == "model" else "none",
                    "career_player_penalties": career_player_penalties if method == "model" else 0.0,
                    "career_team_penalties": career_team_penalties if method == "model" else 0.0,
                    "career_penalty_share": career_penalty_share if method == "model" else 0.0,
                    "penalty_evidence_share": evidence_share if method == "model" else 0.0,
                    "penalty_evidence_sample": evidence_sample if method == "model" else 0.0,
                    "penalty_evidence_source": evidence_source if method == "model" else "",
                    "penalty_evidence_note": override_note if method == "model" else "",
                    "penalty_role": penalty_role,
                    "is_penalty_taker": int(penalty_role != "none"),
                    "hierarchy_penalty_share_prior": hierarchy_share_prior,
                    "hierarchy_penalty_share_prior_weight": hierarchy_share_prior_weight,
                    "hierarchy_penalty_boost_xg": hierarchy_penalty_boost_xg,
                    "team_expected_npxg": team_expected_npxg,
                    "attack_factor": attack_factor,
                    "opp_factor": opp_factor,
                }
            prediction_rows = [
                computed_predictions[(candidate["player_id"], candidate["player_team_key"])]
                for candidate in team_candidates
            ]
            if args.v2_repair:
                allocated_shares = allocate_team_shares(prediction_rows)
                for prediction, allocated_share in zip(prediction_rows, allocated_shares):
                    prediction["team_share_seed"] = allocated_share
            else:
                raw_share_total = sum(prediction["raw_share"] for prediction in prediction_rows)
                if raw_share_total > 0:
                    fallback_seed_total = sum(
                        prediction.get("share_prior", 0.0)
                        for candidate, prediction in zip(team_candidates, prediction_rows)
                        if candidate.get("lineup_state") in {"starter", "expected_starter"}
                        and prediction["raw_share"] <= 0
                    )
                    fallback_pool = STARTER_FALLBACK_SHARE_POOL if fallback_seed_total > 0 else 0.0
                    raw_pool = max(0.0, (1.0 - UNALLOCATED_SHARE_FLOOR) - fallback_pool)
                    for candidate, prediction in zip(team_candidates, prediction_rows):
                        if prediction["raw_share"] > 0:
                            prediction["team_share_seed"] = prediction["raw_share"] / raw_share_total * raw_pool
                        elif (
                            fallback_seed_total > 0
                            and candidate.get("lineup_state") in {"starter", "expected_starter"}
                            and prediction.get("share_prior", 0.0) > 0
                        ):
                            prediction["team_share_seed"] = prediction["share_prior"] / fallback_seed_total * fallback_pool
                        else:
                            prediction["team_share_seed"] = 0.0
                else:
                    propensity_total = sum(prediction["propensity"] for prediction in prediction_rows)
                    propensity_total = propensity_total if propensity_total > 0 else (float(len(prediction_rows)) or 1.0)
                    for prediction in prediction_rows:
                        prediction["team_share_seed"] = (
                            prediction["propensity"] / propensity_total
                        ) * (1.0 - UNALLOCATED_SHARE_FLOOR)

            for candidate in team_candidates:
                key = (candidate["player_id"], candidate["player_team_key"])
                prediction = computed_predictions[key]
                if candidate.get("lineup_state") == "not_in_squad":
                    team_share = 0.0
                    non_pen_lambda = 0.0
                    penalty_lambda = 0.0
                    total_lambda = 0.0
                else:
                    team_share = prediction.get("team_share_seed", 0.0)
                    non_pen_lambda = prediction["team_expected_npxg"] * team_share
                    penalty_lambda = prediction["penalty_lambda"]
                    total_lambda = max(0.001, non_pen_lambda + penalty_lambda)
                prediction["team_share"] = team_share
                prediction["non_pen_lambda"] = non_pen_lambda
                prediction["total_lambda"] = total_lambda

        # Daily comparisons use the existing smoothed rate estimator; tip and
        # research-ledger calculations above/below retain their original version.
        from daily_goalscorer_rates import allocate_rates, VERSION as DAILY_VERSION
        daily_predictions = {}
        for team, candidates in team_buckets.items():
            originals = [computed_predictions[(c["player_id"], team)] for c in candidates]
            daily_candidates = []
            for c in candidates:
                name = c["player_meta"].get("player_name", c["odds_row"]["player_name"])
                position_signal = _position_upgrade_summary(name, player_histories[c["player_id"]], fixture_lineup, c["is_home"])
                factor, _ = _confirmed_role_adjustment(position_signal, _canonical_lineup_status(c["lineup_state"]))
                daily_candidates.append(dict(c, daily_role_factor=factor))
            estimates = allocate_rates(daily_candidates, originals, model_mod, fixture_lineup, candidates[0]["is_home"])
            daily_predictions.update({(c["player_id"], team): estimate for c, estimate in zip(candidates, estimates)})

        # Export complete sporting forecasts separately from real bookmaker quotes.
        for candidate in model_rows:
            if candidate.get("lineup_state") not in {"starter", "expected_starter"}:
                continue
            name = candidate["player_meta"].get("player_name", candidate["odds_row"]["player_name"])
            daily = daily_predictions[(candidate["player_id"], candidate["player_team_key"])]
            status = allocation_status.get(candidate["player_team_key"], "incomplete_roster")
            board_forecasts.append(dict(match_date=fixture_sample["match_date"], home_team=fixture_sample["home_team"],
                away_team=fixture_sample["away_team"], player_team=candidate["player_team"], player_name=name,
                **daily, expected_minutes=candidate["expected_minutes"],
                input_through=(player_latest_history_date[candidate["player_id"]].isoformat()
                               if daily["rate_basis"] == "shrunk_player_history"
                               and candidate["player_id"] in player_latest_history_date else None),
                allocation_status=status, trust_tier=fixture_health["trust_tier"], context_only_prior=bool(candidate.get("context_only_prior")),
                lineup_fingerprint=fingerprint(fixture_lineup or {}), generated_at=compared_at,
                model_version=DAILY_VERSION))

        for candidate in resolved_rows:
            odds_row = candidate["odds_row"]
            if odds_row.get("board_context_only"):
                continue
            prediction = computed_predictions[(candidate["player_id"], candidate["player_team_key"])]
            method = prediction["method"]
            stacked_features = candidate["stacked_features"]
            lineup_status = _canonical_lineup_status(candidate.get("lineup_state", "unknown"))
            lineup_source = _canonical_lineup_source(fixture_lineup)
            if method == "fallback":
                stats["fallback_rows"] += 1

            position_signal = _position_upgrade_summary(
                candidate["player_meta"].get("player_name", odds_row["player_name"]),
                player_histories[candidate["player_id"]],
                fixture_lineup,
                candidate["is_home"],
            )
            role_adjustment_factor, role_adjustment_reason = _confirmed_role_adjustment(
                position_signal,
                lineup_status,
            )
            base_non_pen_lambda = prediction["non_pen_lambda"]
            base_total_lambda = prediction["total_lambda"]
            if role_adjustment_factor != 1.0 and base_non_pen_lambda <= 0:
                role_adjustment_factor = 1.0
                role_adjustment_reason = ""
            adjusted_non_pen_lambda = base_non_pen_lambda
            adjusted_total_lambda = base_total_lambda
            adjusted_team_share = prediction["team_share"]
            if role_adjustment_factor != 1.0 and base_non_pen_lambda > 0:
                adjusted_non_pen_lambda = base_non_pen_lambda * role_adjustment_factor
                adjusted_total_lambda = max(0.001, adjusted_non_pen_lambda + prediction["penalty_lambda"])
                adjusted_team_share = (
                    adjusted_non_pen_lambda / prediction["team_expected_npxg"]
                    if prediction["team_expected_npxg"] > 0
                    else adjusted_team_share
                )

            model_prob = prob_at_least_one(adjusted_total_lambda) if adjusted_total_lambda > 0 else 0.0
            fair_odds = (1.0 / model_prob) if model_prob > 0.01 else 99.0
            odds_decimal = odds_row["odds_decimal"]
            implied_prob = odds_row["implied_prob"] or (1.0 / odds_decimal if odds_decimal > 1.0 else 0.0)
            ev = (model_prob * odds_decimal) - 1.0 if odds_decimal > 1.0 else 0.0
            signal_confidence, legacy_public_action, confidence_reason = _classify_confidence(
                candidate["player_meta"].get("source", "history"),
                method,
                candidate["history_minutes"],
                ev,
                public_min_ev,
                candidate.get("lineup_state", "unknown"),
            )
            team_penalty_event = team_penalty_events.get(candidate["player_team_key"], {})
            penalty_transfer = bool(team_penalty_event.get("penalty_transfer")) and (
                best_name_match(
                    candidate["player_meta"].get("player_name", odds_row["player_name"]),
                    [team_penalty_event.get("active_taker", "")],
                ) is not None
            )
            public_gate_reason = ""
            penalty_dependency_share = _penalty_dependency_share(adjusted_total_lambda, prediction["penalty_lambda"])
            recommended_stake_units = 0.0
            recommended_stake_band = ""
            recommended_stake_label = ""
            if signal_confidence != "low" and lineup_status == "confirmed_starter" and ev >= public_min_ev:
                public_gate_reason = _public_publish_gate(
                    candidate["position"],
                    odds_decimal,
                    fair_odds,
                    candidate["expected_minutes"],
                    candidate["history_minutes"],
                    penalty_dependency_share,
                )
                if not public_gate_reason:
                    recommended_stake_units, recommended_stake_band, recommended_stake_label = _recommended_public_stake(
                        odds_decimal,
                        ev,
                        penalty_dependency_share,
                    )
                    if recommended_stake_units <= 0.0:
                        public_gate_reason = "stake_band_fail"
            roster_status = allocation_status.get(candidate["player_team_key"], "research_v2")
            if roster_status != "confirmed_roster":
                public_gate_reason = "incomplete_prediction_roster"
                recommended_stake_units = 0.0
                recommended_stake_band = ""
                recommended_stake_label = ""
            public_action = _compute_public_action(
                signal_confidence,
                lineup_status,
                ev,
                fair_odds,
                candidate["expected_minutes"],
                public_gate_reason if fixture_health["trust_tier"] == TRUST_TIER_CONFIRMED else "trust_tier_block",
                public_min_ev,
            )
            shadow_action = _compute_shadow_action(
                signal_confidence,
                lineup_status,
                ev,
                fair_odds,
                candidate["expected_minutes"],
                shadow_min_ev,
            )
            if fixture_health["trust_tier"] == TRUST_TIER_QUARANTINED:
                shadow_action = "no_action"
            if public_gate_reason and confidence_reason:
                confidence_reason = f"{confidence_reason},{public_gate_reason}"
            elif public_gate_reason:
                confidence_reason = public_gate_reason
            if fixture_health["trust_tier"] != TRUST_TIER_CONFIRMED:
                confidence_reason = f"{confidence_reason},fixture_{fixture_health['trust_tier'].lower()}" if confidence_reason else f"fixture_{fixture_health['trust_tier'].lower()}"
            if candidate.get("history_stale"):
                confidence_reason = f"{confidence_reason},stale_history" if confidence_reason else "stale_history"
            if role_adjustment_factor != 1.0:
                confidence_reason = f"{confidence_reason},role_adjusted" if confidence_reason else "role_adjusted"
            signal_eligible = candidate.get("lineup_state", "unknown") not in {"bench", "not_in_squad", "expected_bench", "expected_out"}
            if ev >= shadow_min_ev and signal_eligible:
                stats["qualified_rows"] += 1
            if signal_confidence == "high":
                stats["high_confidence_rows"] += 1
            elif signal_confidence == "medium":
                stats["medium_confidence_rows"] += 1
            else:
                stats["low_confidence_rows"] += 1
            if public_action == "surface":
                stats["public_high_signals"] += 1
            if legacy_public_action == "surface_with_caveat":
                stats["public_caveat_signals"] += 1
            if shadow_action == "shadow_track":
                stats["shadow_track_rows"] += 1
            if penalty_transfer:
                stats["penalty_transfer_rows"] += 1
            if position_signal["position_upgrade"]:
                stats["position_upgrade_rows"] += 1
            if role_adjustment_factor != 1.0:
                stats["role_adjusted_rows"] += 1

            results.append(
                {
                    "compared_at": compared_at,
                    "captured_at": odds_row["captured_at"],
                    "match_date": odds_row["match_date"],
                    "kickoff": odds_row.get("kickoff_at", ""),
                    "bookmaker": odds_row["bookmaker"],
                    "competition": odds_row["competition"],
                    "home_team": odds_row["home_team"],
                    "away_team": odds_row["away_team"],
                    "is_home": int(candidate["is_home"]),
                    "player_id": candidate["player_id"],
                    "player_name": odds_row["player_name"],
                    "canonical_player_name": candidate["player_meta"].get("player_name", odds_row["player_name"]),
                    "player_team": candidate["player_team"],
                    "opponent": candidate["opponent"],
                    "position": candidate["position"],
                    "position_group": coarse_position(candidate["position"]),
                    "odds_decimal": round(odds_decimal, 4),
                    "implied_prob": round(implied_prob, 6),
                    "model_version": "goalscorer_v1_roster_20260908" if roster_status == "confirmed_roster" else (
                        "goalscorer_v2_research" if args.v2_repair else "goalscorer_v1_incomplete_roster"
                    ),
                    "calibration_version": "raw",
                    "allocation_status": roster_status,
                    "roster_prior_players": sum(bool(c.get("context_only_prior")) for c in team_buckets[candidate["player_team_key"]]),
                    "model_p_atgs": round(model_prob, 6),
                    "model_fair_odds_atgs": round(fair_odds, 4),
                    "model_lambda": round(adjusted_total_lambda, 4),
                    "team_expected_npxg": round(prediction["team_expected_npxg"], 4),
                    "team_share": round(adjusted_team_share, 4),
                    "non_pen_lambda": round(adjusted_non_pen_lambda, 4),
                    "base_non_pen_lambda": round(base_non_pen_lambda, 4),
                    "penalty_lambda": round(prediction["penalty_lambda"], 4),
                    "base_model_lambda": round(base_total_lambda, 4),
                    "role_adjustment_factor": round(role_adjustment_factor, 4),
                    "role_adjustment_reason": role_adjustment_reason,
                    "penalty_dependency_share": round(penalty_dependency_share, 4),
                    "penalty_dependent": int(penalty_dependency_share > PUBLIC_MAX_PENALTY_DEPENDENCE_SHARE),
                    "penalty_share": round(prediction["penalty_share"], 4),
                    "baseline_penalty_share": round(prediction["baseline_penalty_share"], 4),
                    "baseline_penalty_sample": round(prediction["baseline_penalty_sample"], 2),
                    "baseline_penalty_source": prediction["baseline_penalty_source"],
                    "career_player_penalties": round(prediction["career_player_penalties"], 2),
                    "career_team_penalties": round(prediction["career_team_penalties"], 2),
                    "career_penalty_share": round(prediction["career_penalty_share"], 4),
                    "penalty_evidence_share": round(prediction["penalty_evidence_share"], 4),
                    "penalty_evidence_sample": round(prediction["penalty_evidence_sample"], 2),
                    "penalty_evidence_source": prediction["penalty_evidence_source"],
                    "penalty_evidence_note": prediction["penalty_evidence_note"],
                    "is_penalty_taker": int(prediction["is_penalty_taker"]),
                    "penalty_role": prediction["penalty_role"],
                    "penalty_share_prior": round(prediction["hierarchy_penalty_share_prior"], 4),
                    "penalty_share_prior_weight": round(prediction["hierarchy_penalty_share_prior_weight"], 2),
                    "penalty_hierarchy_boost_xg": round(prediction["hierarchy_penalty_boost_xg"], 4),
                    "penalty_transfer": int(penalty_transfer),
                    "penalty_transfer_from": team_penalty_event.get("inherited_from", "") if penalty_transfer else "",
                    "penalty_transfer_level": team_penalty_event.get("transfer_level", "") if penalty_transfer else "",
                    "lineup_state": candidate.get("lineup_state", "unknown"),
                    "lineup_status": lineup_status,
                    "lineup_source": lineup_source,
                    "lineup_input": _lineup_input_label(fixture_lineup),
                    "lineup_match_name": candidate.get("lineup_match_name", ""),
                    "trust_tier": fixture_health["trust_tier"],
                    "fixture_corruption_score": fixture_health["corruption_score"],
                    "fixture_corruption_flags": "|".join(fixture_health["corruption_flags"]),
                    "minutes_estimate": round(candidate["expected_minutes"], 1),
                    "usual_position": position_signal["usual_position"],
                    "usual_position_score": position_signal["usual_position_score"],
                    "usual_position_share_10": round(position_signal["usual_position_share"], 4),
                    "usual_position_matches_10": int(position_signal["usual_position_matches"]),
                    "today_position_group": position_signal["today_position_group"],
                    "today_position_score": position_signal["today_position_score"],
                    "today_formation": position_signal["today_formation"],
                    "position_change_score": position_signal["position_change_score"],
                    "position_upgrade": int(position_signal["position_upgrade"]),
                    "expected_minutes": round(candidate["expected_minutes"], 1),
                    "recent_matches_8": int(stacked_features["recent_matches_8"]),
                    "recent_npxg_8": round(stacked_features["recent_npxg_8"], 4),
                    "recent_np_goals_8": round(stacked_features["recent_np_goals_8"], 4),
                    "recent_npxg_per90_8": round(stacked_features["recent_npxg_per90_8"], 4),
                    "finishing_luck_8": round(stacked_features["finishing_luck_8"], 4),
                    "last_fixture_avg_xga_3": round(stacked_features["last_fixture_avg_xga_3"], 4) if stacked_features["last_fixture_avg_xga_3"] is not None else "",
                    "next_opponent_xga": round(stacked_features["next_opponent_xga"], 4),
                    "fixture_swing_3": round(stacked_features["fixture_swing_3"], 4) if stacked_features["fixture_swing_3"] is not None else "",
                    "attack_factor": round(prediction["attack_factor"], 4),
                    "opp_factor": round(prediction["opp_factor"], 4),
                    "ev": round(ev, 6),
                    "edge_pct": round(((model_prob - implied_prob) / implied_prob) * 100.0, 3) if implied_prob > 0 else 0.0,
                    "method": method,
                    "resolver_source": candidate["player_meta"].get("source", "history"),
                    "historical_minutes": round(candidate["history_minutes"], 1),
                    "signal_confidence": signal_confidence,
                    "legacy_public_action": legacy_public_action,
                    "public_action": public_action,
                    "public_policy_reason": public_gate_reason,
                    "recommended_stake_units": round(recommended_stake_units, 2) if recommended_stake_units > 0 else 0.0,
                    "recommended_stake_band": recommended_stake_band,
                    "recommended_stake_label": recommended_stake_label,
                    "shadow_action": shadow_action,
                    "confidence_reason": confidence_reason,
                    "team_lineup_status": team_penalty_event.get("lineup_status", ""),
                    "source": odds_row["source"],
                    "notes": odds_row["notes"],
                }
            )
            stats["matched_rows"] += 1

    for match_date, group_rows in groupby(odds_rows, key=lambda row: row["match_date"]):
        while history_index < len(historical_rows) and historical_rows[history_index].match_date_str < match_date:
            batch_date = historical_rows[history_index].match_date
            batch: List[object] = []
            while history_index < len(historical_rows) and historical_rows[history_index].match_date == batch_date:
                batch.append(historical_rows[history_index])
                history_index += 1
            apply_history_batch(batch)
        match_rows = list(group_rows)
        fixture_groups: Dict[tuple[str, str], List[dict]] = defaultdict(list)
        for odds_row in match_rows:
            fixture_groups[(odds_row["home_team"], odds_row["away_team"])].append(odds_row)
        for fixture_rows in fixture_groups.values():
            evaluate_fixture_rows(fixture_rows)

    if results:
        stats["avg_ev"] = sum(row["ev"] for row in results) / len(results)
        results.sort(key=lambda row: (row["match_date"], row["bookmaker"], -row["ev"], row["player_name"]))

    print(f"  Historical rows:      {stats['historical_rows']:,}")
    print(f"  Odds rows:            {stats['odds_rows']:,}")
    print(f"  Matched rows:         {stats['matched_rows']:,}")
    print(f"  Missing player hist:  {stats['missing_player_history']:,}")
    print(f"  Missing team mapping: {stats['missing_team_mapping']:,}")
    print(f"  Fallback rows:        {stats['fallback_rows']:,}")
    print(f"  Qualified rows:       {stats['qualified_rows']:,}")
    print(f"  High-confidence:      {stats['high_confidence_rows']:,}")
    print(f"  Medium-confidence:    {stats['medium_confidence_rows']:,}")
    print(f"  Low-confidence:       {stats['low_confidence_rows']:,}")
    print(f"  Public high signals:  {stats['public_high_signals']:,}")
    print(f"  Public caveats:       {stats['public_caveat_signals']:,}")
    print(f"  Shadow track rows:    {stats['shadow_track_rows']:,}")
    print(f"  Penalty transfers:    {stats['penalty_transfer_rows']:,}")
    print(f"  Position upgrades:    {stats['position_upgrade_rows']:,}")
    print(f"  Fixtures w/ lineups:  {stats['fixtures_with_confirmed_lineups']:,}")
    print(f"  Fixtures w/ exp XI:   {stats['fixtures_with_expected_lineups']:,}")
    print(f"  Fixtures clean:      {stats['fixtures_clean']:,}")
    print(f"  Fixtures degraded:   {stats['fixtures_degraded']:,}")
    print(f"  Fixtures quarant.:   {stats['fixtures_quarantined']:,}")
    print(f"  Confirmed starters:   {stats['confirmed_starter_rows']:,}")
    print(f"  Confirmed bench:      {stats['confirmed_bench_rows']:,}")
    print(f"  Expected starters:    {stats['expected_starter_rows']:,}")
    print(f"  Expected bench:       {stats['expected_bench_rows']:,}")
    print(f"  Expected out:         {stats['expected_out_rows']:,}")
    print(f"  Not in squad:         {stats['not_in_squad_rows']:,}")
    print(f"  Average EV:           {stats['avg_ev']:.4f}")

    write_outputs(results, penalty_context_rows, fixture_health_rows, stats, args.out_dir, compared_at, args.league)
    from fair_odds_board import board_uses_new_model, read_json, retain_prematch_forecasts
    if board_uses_new_model():
        # The board is priced by the new model only: the previous model's board forecasts are no longer written.
        # The file saved before the switch stays as it is.
        print("  Previous model's board forecasts: not written (the board reads the new goalscorer model).")
    else:
        board_path = Path(args.out_dir) / "fair-odds-player-forecasts.json"
        board_path.parent.mkdir(parents=True, exist_ok=True)
        board_forecasts = retain_prematch_forecasts(read_json(board_path).get('players', []), board_forecasts, lineup_map.values())
        board_path.write_text(json.dumps({"generated_at": compared_at, "players": board_forecasts}, ensure_ascii=False), encoding="utf-8")
    print("\n  Done.\n")


if __name__ == "__main__":
    main()
