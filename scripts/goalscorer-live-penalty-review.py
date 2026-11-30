#!/usr/bin/env python3
"""
Build a same-night penalty-duty review queue from FotMob match events.

This complements `goalscorer-penalty-review.py`:
  - settled review uses next-day player logs
  - live review uses FotMob match events for same-night visibility

The output is editorial only. It does not auto-edit any penalty boards.
"""

from __future__ import annotations

import argparse
import csv
import glob
import os
from functools import lru_cache
import json
import re
import runpy
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List
from zoneinfo import ZoneInfo

import requests
from goalscorer_penalty_utils import (
    KNOWN_GIVEN_NAME_EQUIVALENTS,
    KNOWN_PLAYER_NAME_EQUIVALENTS,
    norm_text as normalized_player_name,
)


ROOT = Path(__file__).resolve().parents[1]
MATCHES_URL = "https://www.fotmob.com/api/data/matches"
MATCH_URL = "https://www.fotmob.com/api/data/match"
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>')
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-GB,en;q=0.9",
    "Referer": "https://www.fotmob.com/",
}

LEAGUE_CONFIGS = {
    "serie-a": {
        "league_id": 55,
        "hierarchy": ROOT / "data" / "goalscorer" / "serie-a-penalty-takers.json",
        "context": ROOT / "data" / "goalscorer" / "penalty-duty-context.json",
        "context_history": ROOT / "data" / "goalscorer" / "live-history" / "penalty-duty-context-*.json",
        "output_csv": ROOT / "data" / "goalscorer" / "penalty-duty-live-review.csv",
        "output_json": ROOT / "data" / "goalscorer" / "penalty-duty-live-review.json",
    },
    "epl": {
        "league_id": 47,
        "hierarchy": ROOT / "data" / "goalscorer" / "epl-penalty-takers.json",
        "context": ROOT / "data" / "goalscorer" / "epl" / "penalty-duty-context.json",
        "context_history": ROOT / "data" / "goalscorer" / "epl" / "live-history" / "penalty-duty-context-*.json",
        "output_csv": ROOT / "data" / "goalscorer" / "epl-penalty-duty-live-review.csv",
        "output_json": ROOT / "data" / "goalscorer" / "epl-penalty-duty-live-review.json",
    },
    "la-liga": {
        "league_id": 87,
        "hierarchy": ROOT / "data" / "goalscorer" / "la-liga-penalty-takers.json",
        "context": ROOT / "data" / "goalscorer" / "la-liga" / "penalty-duty-context.json",
        "context_history": ROOT / "data" / "goalscorer" / "la-liga" / "live-history" / "penalty-duty-context-*.json",
        "output_csv": ROOT / "data" / "goalscorer" / "la-liga-penalty-duty-live-review.csv",
        "output_json": ROOT / "data" / "goalscorer" / "la-liga-penalty-duty-live-review.json",
    },
    "bundesliga": {
        "league_id": 54,
        "hierarchy": ROOT / "data" / "goalscorer" / "bundesliga-penalty-takers.json",
        "context": ROOT / "data" / "goalscorer" / "bundesliga" / "penalty-duty-context.json",
        "context_history": ROOT / "data" / "goalscorer" / "bundesliga" / "live-history" / "penalty-duty-context-*.json",
        "output_csv": ROOT / "data" / "goalscorer" / "bundesliga-penalty-duty-live-review.csv",
        "output_json": ROOT / "data" / "goalscorer" / "bundesliga-penalty-duty-live-review.json",
    },
    "ligue-1": {
        "league_id": 53,
        "hierarchy": ROOT / "data" / "goalscorer" / "ligue-1-penalty-takers.json",
        "context": ROOT / "data" / "goalscorer" / "ligue-1" / "penalty-duty-context.json",
        "context_history": ROOT / "data" / "goalscorer" / "ligue-1" / "live-history" / "penalty-duty-context-*.json",
        "output_csv": ROOT / "data" / "goalscorer" / "ligue-1-penalty-duty-live-review.csv",
        "output_json": ROOT / "data" / "goalscorer" / "ligue-1-penalty-duty-live-review.json",
    },
}

FIELDNAMES = [
    "date",
    "league",
    "review_source",
    "match",
    "team",
    "opponent",
    "actual_taker",
    "actual_role_pre_match",
    "penalties_attempted",
    "penalties_scored",
    "distinct_takers_in_match",
    "minute",
    "event_type",
    "event_result",
    "primary_pre_match",
    "secondary_pre_match",
    "tertiary_pre_match",
    "primary_lineup_status",
    "secondary_lineup_status",
    "tertiary_lineup_status",
    "active_taker_pre_match",
    "active_slot_pre_match",
    "team_lineup_status",
    "review_type",
    "review_priority",
    "editorial_note",
    "context_generated_at",
    "context_source_path",
    "actual_taker_match_status",
    "primary_on_pitch_at_penalty",
    "secondary_on_pitch_at_penalty",
    "tertiary_on_pitch_at_penalty",
    "actual_taker_on_pitch_at_penalty",
    "event_evidence",
]


def _today_fotmob_date() -> str:
    return datetime.now(ZoneInfo("Europe/London")).strftime("%Y%m%d")


def _fotmob_date_window(end_date: str, days_back: int) -> List[str]:
    base = datetime.strptime(end_date, "%Y%m%d").replace(tzinfo=ZoneInfo("Europe/London"))
    return [
        (base - timedelta(days=offset)).strftime("%Y%m%d")
        for offset in range(max(days_back, 0), -1, -1)
    ]


def _fetch_json(url: str, params: dict) -> dict:
    response = requests.get(url, params=params, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response.json()


def _fetch_text(url: str) -> str:
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    response.encoding = "utf-8"
    return response.text


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_csv(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _normalize_event_result(event_type: str) -> tuple[str, int]:
    key = (event_type or "").strip().lower()
    if key == "goal":
        return "scored", 1
    if key in {"attemptsaved", "miss", "post", "blocked", "shotsaved"}:
        return "missed", 0
    return "unknown", 0


def _extract_next_payload(html_text: str) -> dict:
    match = NEXT_DATA_RE.search(html_text)
    if not match:
        raise ValueError("Could not find __NEXT_DATA__ payload on FotMob page")
    return json.loads(match.group(1))


def _fetch_match_payload(match_id: int) -> dict:
    exact_url = "https://www.fotmob.com/api/data/matchDetails"
    try:
        detail = _fetch_json(exact_url, {"matchId": match_id})
        if str((detail.get("general") or {}).get("matchId")) != str(match_id):
            raise ValueError("Exact match endpoint returned another fixture")
        return {"props": {"pageProps": detail}, "_source_url": f"{exact_url}?matchId={match_id}"}
    except (requests.RequestException, ValueError):
        pass
    match_payload = _fetch_json(MATCH_URL, {"id": match_id})
    page_url = str(match_payload.get("pageUrl") or "").strip()
    if not page_url:
        raise ValueError(f"Missing pageUrl for match {match_id}")
    payload = _extract_next_payload(_fetch_text(f"https://www.fotmob.com{page_url}"))
    if str(payload.get("props", {}).get("pageProps", {}).get("general", {}).get("matchId")) != str(match_id):
        raise ValueError("Shared matchup page returned another fixture")
    payload["_source_url"] = f"https://www.fotmob.com{page_url}"
    return payload


def _event_name(value: object) -> str:
    return normalized_player_name(str(value or ""))


def _quoted_given_name_forms(name):
    """Read a nickname explicitly supplied between given name and full surname."""
    text = str(name or "").translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"}))
    match = re.fullmatch(r"""([^"']+?)\s+(["'])([^"']+)\2\s+(.+)""", text.strip())
    if not match:
        return set()
    given, nickname, surname = (_event_name(match[i]) for i in (1, 3, 4))
    if not surname or min(len(given), len(nickname)) < 2:
        return set()
    return {f"{given} {surname}", f"{nickname} {surname}"}


# Exact provider identities: surname extensions must not turn into fuzzy matches.
# Verified against /api/data/playerData?id=<id> on 2026-10-25.
PENALTY_PLAYER_IDENTITIES = {
    "jaden philogene": "1089645",
    "raul garcia de haro": "1094778",
    # Verified in Inter's provider squad (team 8636) on 2026-10-29.
    "lautaro martinez": "690230",
}

# Club-scoped because the same display name can identify different players.
# /api/data/playerData?id=1021382 verified Chelsea (8455), DOB 2001-09-26
# on 2026-11-02. Never match this identity to another club's Joao Pedro.
PENALTY_TEAM_PLAYER_IDENTITIES = {
    ("8455", "joao pedro"): "1021382",
    ("8696", "andres martin"): "899195",
    ("9906", "alexander sorloth"): "440330",
    ("9941", "cristian casseres jr"): "845943",
}


def _explicit_player_alias(left, right):
    """Only curated aliases, never approximate surnames or arbitrary substrings."""
    left, right = _event_name(left), _event_name(right)
    if frozenset((left, right)) in KNOWN_PLAYER_NAME_EQUIVALENTS:
        return True
    a, b = left.split(), right.split()
    return bool(len(a) >= 2 and len(b) >= 2 and a[1:] == b[1:]
                and frozenset((a[0], b[0])) in KNOWN_GIVEN_NAME_EQUIVALENTS)


@lru_cache(maxsize=1)
def _editorial_state():
    from penalty_alert_reviews import load_reviews
    if os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or (ROOT / ".env.local").exists():
        return load_reviews(ROOT)
    return {"clubs": {}}  # Offline replay; never an alternative authority for notification.


def _attach_match_timeline(team, content, is_home, finished, live_status=None):
    """Reconstruct actual events, bounding live evidence to the observed clock.

    Live evidence is display-only; completed-match proof remains required by
    the hierarchy review policy. Never turn a predicted XI into a timeline.
    """
    import copy
    team = copy.deepcopy(team)
    feed = (content.get("matchFacts") or {}).get("events") or {}
    events = feed.get("events")
    if not isinstance(events, list):
        return team
    through_minute = None
    if finished:
        if feed.get("ongoing") is not False:
            return team
    else:
        status = live_status or {}
        clock = (status.get("liveTime") or {}).get("maxTime")
        if (feed.get("ongoing") is not True or status.get("started") is not True
                or status.get("ongoing") is not True or status.get("finished") is not False
                or (content.get("lineup") or {}).get("lineupType") != "standard"
                or not isinstance(clock, (int, float)) or clock <= 0):
            return team
        observed = [e.get("time") for e in events if isinstance(e, dict)
                    and isinstance(e.get("time"), (int, float))]
        if not observed:
            return team
        through_minute = min(clock, max(observed))
    players = [p for bucket in ("starters", "subs", "unavailable") for p in team.get(bucket, []) if isinstance(p, dict)]
    by_id = {str(p.get("id")): p for p in players if p.get("id")}
    substitutions, cards = {}, {}
    for event in events:
        if not isinstance(event, dict):
            return team
        if event.get("type") in ("Substitution", "Card") and not isinstance(event.get("isHome"), bool):
            return team
        if event.get("isHome") is not is_home:
            continue
        kind = event.get("type")
        if kind not in ("Substitution", "Card"):
            continue
        minute = event.get("time")
        if not isinstance(minute, (int, float)) or minute <= 0:
            return team
        if kind == "Substitution":
            swap = event.get("swap")
            if not isinstance(swap, list) or len(swap) != 2 or any(str(p.get("id")) not in by_id for p in swap):
                return team
            for player, action in zip(swap, ("subin", "subout")):
                substitutions.setdefault(str(player["id"]), []).append({"type": action, "time": minute, "added_time": event.get("overloadTime") or 0})
        else:
            pid = str(event.get("playerId") or (event.get("player") or {}).get("id"))
            card = str(event.get("card") or "").lower()
            if ("red" in card or card in {"yellowred", "secondyellow"}) and pid not in by_id:
                return team
            if pid in by_id and ("red" in card or card in {"yellowred", "secondyellow"}):
                cards.setdefault(pid, []).append({"type": "redcard", "time": minute, "added_time": event.get("overloadTime") or 0})
    for pid, player in by_id.items():
        performance = dict(player.get("performance") or {})
        performance["substitutionEvents"] = substitutions.get(pid, [])
        performance["events"] = cards.get(pid, [])
        player["performance"] = performance
    team["_complete_match_timeline"] = bool(finished)
    squad = [p for bucket in ("starters", "subs") for p in team.get(bucket, []) if isinstance(p, dict)]
    team["_confirmed_complete_squad"] = bool(
        finished and (content.get("lineup") or {}).get("lineupType") == "standard"
        and len(team.get("starters", [])) == 11 and isinstance(team.get("subs"), list)
        and squad and all(p.get("id") and p.get("name") for p in squad)
        and len({str(p["id"]) for p in squad}) == len(squad)
    )
    if through_minute is not None:
        team["_live_timeline_through_minute"] = through_minute
    return team


def _on_pitch_at(team_lineup: dict, player_name: str, minute: int, added_time: int = 0) -> tuple[bool | None, dict]:
    """Use verified lineup timelines, never a predicted starting XI.

    Exact same-minute substitutions/dismissals have unknown ordering. Missing
    timelines and unknown event shapes remain unknown rather than implying that
    the player completed the match.
    """
    team_lineup = team_lineup if isinstance(team_lineup, dict) else {}
    starters = team_lineup.get("starters")
    proof = {"player": player_name, "minute": minute, "added_time": added_time, "method": "completed_lineup_timeline"}
    penalty_clock = (minute, added_time)
    through_minute = team_lineup.get("_live_timeline_through_minute")
    if through_minute is not None:
        proof.update(method="live_lineup_timeline", observed_through_minute=through_minute)
        if minute > through_minute:
            return None, dict(proof, reason="penalty_beyond_observed_timeline")
    if not isinstance(starters, list) or len(starters) != 11 or minute <= 0:
        return None, dict(proof, reason="missing_complete_starting_lineup_or_minute")
    scoped_id = PENALTY_TEAM_PLAYER_IDENTITIES.get((str(team_lineup.get("id")), _event_name(player_name)))
    known_id = scoped_id or PENALTY_PLAYER_IDENTITIES.get(_event_name(player_name))
    if scoped_id:
        players = [p for b in ("starters", "subs", "unavailable") for p in team_lineup.get(b, []) or []
                   if isinstance(p, dict)]
        named = [p for p in players if _event_name(p.get("name")) == _event_name(player_name)
                 or _explicit_player_alias(p.get("name"), player_name)]
        if any(str(p.get("id")) != scoped_id for p in named):
            return None, dict(proof, reason="registered_player_identity_conflict")
        if not any(str(p.get("id")) == scoped_id for p in players):
            if team_lineup.get("_confirmed_complete_squad"):
                return False, dict(proof, reason="absent_from_matchday_squad", registered_player_id=scoped_id,
                                   squad_player_ids=[str(p["id"]) for b in ("starters", "subs") for p in team_lineup[b]])
            return None, dict(proof, reason="missing_or_ambiguous_player")
    found = [(bucket, player) for bucket in ("starters", "subs", "unavailable") for player in team_lineup.get(bucket, []) or []
             if isinstance(player, dict) and known_id and str(player.get("id")) == known_id]
    quoted_names = _quoted_given_name_forms(player_name)
    if not found:
        full_names = quoted_names | {_event_name(player_name)}
        found = [(bucket, player) for bucket in ("starters", "subs", "unavailable") for player in team_lineup.get(bucket, []) or []
             if isinstance(player, dict) and _event_name(player.get("name")) in full_names]
    if not found and not quoted_names:
        found = [(bucket, player) for bucket in ("starters", "subs", "unavailable") for player in team_lineup.get(bucket, []) or []
                 if isinstance(player, dict) and _explicit_player_alias(player.get("name"), player_name)]
    if not found and not quoted_names:
        target = _event_name(player_name).split()
        found = [(bucket, player) for bucket in ("starters", "subs", "unavailable") for player in team_lineup.get(bucket, []) or []
                 if isinstance(player, dict) and len(target) >= 2 and len(_event_name(player.get("name")).split()) >= 2
                 and (_event_name(player.get("name")).split()[0], _event_name(player.get("name")).split()[-1]) == (target[0], target[-1])]

    if not found and team_lineup.get("_confirmed_complete_squad"):
        target = _event_name(player_name).split()
        def distinct_registered_namesake(player):
            # A verified missing ID plus explicit different full given names
            # distinguishes e.g. Lautaro from Josep Martinez. Initials, missing
            # metadata and unregistered identities remain ambiguous.
            given = _event_name(player.get("firstName")).split()
            surname = _event_name(player.get("lastName")).split()
            return bool(known_id and len(target) >= 2 and given and surname
                        and surname == target[1:] and len(given[0]) > 1 and len(target[0]) > 1
                        and not (given[0].startswith(target[0]) or target[0].startswith(given[0]))
                        and str(player.get("id")) != known_id)
        # Do not claim absence when an abbreviated/variant name might be present.
        names = [_event_name(p.get("name")).split() for b in ("starters", "subs", "unavailable")
                 for p in team_lineup.get(b, []) if isinstance(p, dict) and not distinct_registered_namesake(p)]
        plausible = any(a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))
                        for a in target for n in names for b in n)
        if len(target) >= 2 and not plausible:
            return False, dict(proof, reason="absent_from_matchday_squad", registered_player_id=known_id,
                               squad_player_ids=[str(p["id"]) for b in ("starters", "subs") for p in team_lineup[b]])
    if len(found) != 1:
        return None, dict(proof, reason="missing_or_ambiguous_player")
    bucket, player = found[0]
    if not player.get("id"):
        return None, dict(proof, reason="missing_player_identifier")
    performance = player.get("performance") or {}
    substitutions, events = performance.get("substitutionEvents"), performance.get("events")
    proof.update(player_id=player.get("id"), bucket=bucket, substitutions=substitutions, events=events)
    if not isinstance(substitutions, list) or not isinstance(events, list):
        return None, dict(proof, reason="missing_explicit_player_timeline")
    start, end = ((0, 0) if bucket == "starters" else None), None
    seen_sub_types = set()
    for event in substitutions:
        try:
            when = (int(event["time"]), int(event.get("added_time") or 0))
        except (ValueError, TypeError, KeyError):
            return None, dict(proof, reason="invalid_substitution_time")
        kind = str(event.get("type") or "").lower()
        if when[0] <= 0 or when[1] < 0 or when == penalty_clock or kind not in {"subin", "subout"} or kind in seen_sub_types:
            return None, dict(proof, reason="ambiguous_substitution_order")
        seen_sub_types.add(kind)
        if kind == "subin":
            start = when
        else:
            end = when
    for event in events:
        if not isinstance(event, dict):
            return None, dict(proof, reason="unknown_player_event_shape")
        kind = str(event.get("type") or "").lower()
        dismissal = "red" in kind or kind in {"secondyellow", "secondyellowcard", "yellowred"}
        if not dismissal and kind not in {"goal", "penaltygoal", "owngoal", "yellowcard", "assist", "penaltymiss", "missedpenalty"}:
            return None, dict(proof, reason="unknown_player_event_type")
        if dismissal:
            try:
                when = (int(event["time"]), int(event.get("added_time") or 0))
            except (ValueError, TypeError, KeyError):
                return None, dict(proof, reason="unknown_dismissal_time")
            if when[0] <= 0 or when[1] < 0 or when == penalty_clock:
                return None, dict(proof, reason="ambiguous_dismissal_order")
            end = min(end, when) if end is not None else when
    present = start is not None and start < penalty_clock and (end is None or penalty_clock < end)
    return present, dict(proof, reason="on_pitch" if present else "not_on_pitch")


def _expand_context_paths(paths: Iterable[Path]) -> List[Path]:
    expanded: List[Path] = []
    for path in paths:
        text = str(path)
        if "*" in text or "?" in text:
            expanded.extend(Path(item) for item in glob.glob(text))
        elif path.exists():
            expanded.append(path)
    return sorted(expanded)


def _context_quality(row: dict) -> int:
    score = 0
    if str(row.get("active_taker_pre_match") or "").strip():
        score += 4
    for field in ("primary_lineup_status", "secondary_lineup_status", "tertiary_lineup_status"):
        status = str(row.get(field) or "").strip().lower()
        if status and status != "unknown":
            score += 1
    team_status = str(row.get("team_lineup_status") or "").strip().lower()
    if team_status and team_status != "unknown":
        score += 1
    return score


def _load_context_map(paths: Iterable[Path]) -> Dict[tuple[str, str, str], dict]:
    loaded: Dict[tuple[str, str, str], dict] = {}
    for path in _expand_context_paths(paths):
        payload = _load_json(path)
        generated_at = str(payload.get("generated_at") or "")
        rows = payload.get("rows", [])
        if not isinstance(rows, list):
            continue

        for row in rows:
            item = dict(row)
            item["_generated_at"] = generated_at
            item["_source_path"] = _display_path(path)
            key = (
                str(item.get("match_date") or "").strip(),
                str(item.get("team_key") or "").strip(),
                str(item.get("opponent_key") or "").strip(),
            )
            if not all(key):
                continue
            current = loaded.get(key)
            if current is None:
                loaded[key] = item
                continue
            current_quality = _context_quality(current)
            item_quality = _context_quality(item)
            if item_quality > current_quality or (
                item_quality == current_quality
                and generated_at >= str(current.get("_generated_at") or "")
            ):
                loaded[key] = item
    return loaded


def _load_hierarchy_map(path: Path, team_key_func) -> Dict[str, dict]:
    from penalty_alert_reviews import editorial_hierarchy
    league = path.name.removesuffix("-penalty-takers.json")
    editorial = _editorial_state()
    payload = _load_json(path)
    loaded: Dict[str, dict] = {}
    if not isinstance(payload, dict):
        return loaded
    season = payload.get("_meta", {}).get("season", {}).get("label", "")
    for team_name, entry in payload.items():
        if str(team_name).startswith("_") or not isinstance(entry, dict):
            continue
        key = str(team_key_func(str(team_name)) or "").strip()
        if not key:
            continue
        last_verified = entry.get("last_verified") if isinstance(entry.get("last_verified"), dict) else {}
        loaded[key] = {
            "primary": str(entry.get("primary") or "").strip(),
            "secondary": str(entry.get("secondary") or "").strip(),
            "tertiary": str(entry.get("tertiary") or "").strip(),
            "_generated_at": str(last_verified.get("date") or entry.get("public_updated_at") or ""),
            "_source_path": _display_path(path),
        }
        approved = editorial_hierarchy(editorial, league, team_name, season)
        if approved:
            loaded[key]["_approved_override"] = approved
    return loaded


def _saved_hierarchy_map(path: Path, team_key_func) -> dict:
    """Reuse dated, exact-fixture evidence already persisted in the review JSON."""
    saved, conflicts = {}, set()
    for row in _load_json(path).get("rows", []):
        ids = {str(e.get("match_id") or "") for e in row.get("event_evidence", [])}
        if len(ids) != 1 or not all(ids) or not row.get("context_generated_at"):
            continue
        order = {slot: str(row.get(slot + "_pre_match") or "") for slot in ("primary", "secondary", "tertiary")}
        if not any(order.values()):
            continue
        key = (ids.pop(), str(row.get("date") or ""), team_key_func(row.get("team", "")), team_key_func(row.get("opponent", "")))
        previous = saved.get(key)
        if previous and any(previous[slot] != order[slot] for slot in order):
            conflicts.add(key)
        saved[key] = {**order, "_generated_at": row["context_generated_at"], "_source_path": row.get("context_source_path") or _display_path(path)}
    return {key: order for key, order in saved.items() if key not in conflicts}


def _apply_hierarchy_fallback(context: dict, fallback: dict | None, as_of: str = "") -> dict:
    merged = dict(context)
    if not fallback:
        return merged
    approved = fallback.get("_approved_override")
    if approved:
        from penalty_alert_reviews import apply_editorial_hierarchy
        corrected = apply_editorial_hierarchy(merged, approved, as_of)
        if corrected != merged:
            return corrected
    if as_of:
        try:
            stamp = str(fallback.get("_generated_at") or "")
            kickoff = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
            # A date-only verification is not known to precede a same-day kickoff.
            usable = (stamp < kickoff.date().isoformat() if len(stamp) == 10 else
                      datetime.fromisoformat(stamp.replace("Z", "+00:00")) <= kickoff)
        except (ValueError, TypeError):
            usable = False
        if not usable:
            if not any(merged.get(slot) for slot in ("primary", "secondary", "tertiary")):
                merged["_hierarchy_unrecorded"] = True
            return merged
    for field in ("primary", "secondary", "tertiary"):
        if not str(merged.get(field) or "").strip():
            merged[field] = str(fallback.get(field) or "").strip()
    if not str(merged.get("_generated_at") or "").strip():
        merged["_generated_at"] = str(fallback.get("_generated_at") or "")
    if not str(merged.get("_source_path") or "").strip():
        merged["_source_path"] = str(fallback.get("_source_path") or "")
    return merged


def _blank_context(
    *,
    league_key: str,
    match_date: str,
    team_name: str,
    team_key: str,
    opponent_name: str,
    opponent_key: str,
    home_team: str,
    away_team: str,
    is_home: bool,
) -> dict:
    return {
        "league": league_key,
        "match_date": match_date,
        "home_team": home_team,
        "away_team": away_team,
        "team": team_name,
        "team_key": team_key,
        "opponent": opponent_name,
        "opponent_key": opponent_key,
        "is_home": int(is_home),
        "primary": "",
        "secondary": "",
        "tertiary": "",
        "primary_lineup_status": "",
        "secondary_lineup_status": "",
        "tertiary_lineup_status": "",
        "active_taker_pre_match": "",
        "active_slot_pre_match": "",
        "team_lineup_status": "unknown",
        "_generated_at": "",
        "_source_path": "",
    }


def _summarise_event_result(scored: int, attempts: int) -> str:
    if attempts <= 0:
        return "unknown"
    if scored == attempts:
        return "scored"
    if scored == 0:
        return "missed"
    return "mixed"


def _summarise_event_type(types: Iterable[str]) -> str:
    distinct = sorted({(value or "").strip() for value in types if (value or "").strip()})
    if not distinct:
        return "Penalty"
    if len(distinct) == 1:
        return distinct[0]
    return " / ".join(distinct)


def _calendar_matches(payload: dict, league_id: int) -> list:
    return [
        match
        for league in payload.get("leagues", [])
        if (league.get("primaryId") or league.get("id")) == league_id
        for match in league.get("matches", [])
    ]


def build_live_review_rows(league_key: str, fotmob_dates: Iterable[str], diagnostics: dict | None = None) -> List[dict]:
    diagnostics = diagnostics if diagnostics is not None else {}
    fotmob_dates = list(fotmob_dates)
    diagnostics.update(complete=True, errors=[], dates_requested=fotmob_dates, matches_checked=0)
    observed_at = datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat()
    config = LEAGUE_CONFIGS[league_key]
    model_mod = runpy.run_path(str(ROOT / "scripts" / "goalscorer-model.py"), run_name="goalscorer_model")
    team_key_func = model_mod["_team_key"]

    penalty_review_mod = runpy.run_path(
        str(ROOT / "scripts" / "goalscorer-penalty-review.py"),
        run_name="goalscorer_penalty_review",
    )
    classify_review_type = penalty_review_mod["_classify_review_type"]
    build_editorial_note = penalty_review_mod["_build_editorial_note"]
    review_priority = penalty_review_mod["_review_priority"]

    penalty_utils = runpy.run_path(
        str(ROOT / "scripts" / "goalscorer_penalty_utils.py"),
        run_name="goalscorer_penalty_utils",
    )
    penalty_role_for_player = penalty_utils["penalty_role_for_player"]

    context_map = _load_context_map([config["context"], config["context_history"]])
    saved_hierarchies = _saved_hierarchy_map(config["output_json"], team_key_func)
    hierarchy_map = _load_hierarchy_map(config["hierarchy"], team_key_func)
    season = _load_json(config["hierarchy"]).get("_meta", {}).get("season", {}).get("label", "")

    grouped_events: Dict[tuple[str, str, str, str], List[dict]] = defaultdict(list)
    distinct_takers_by_team_match: Dict[tuple[str, str, str], set[str]] = defaultdict(set)
    seen_match_ids: set[int] = set()

    for fotmob_date in fotmob_dates:
        matches_payload = _fetch_json(
            MATCHES_URL,
            {"date": fotmob_date, "timezone": "Europe/London", "ccode3": "GBR"},
        )
        league_matches = _calendar_matches(matches_payload, config["league_id"])

        for match in league_matches:
            status = match.get("status", {}) or {}
            if not status.get("started") and not status.get("finished"):
                continue
            match_id = match.get("id")
            if not match_id:
                continue
            match_id = int(match_id)
            if match_id in seen_match_ids:
                continue
            seen_match_ids.add(match_id)

            try:
                match_payload = _fetch_match_payload(match_id)
            except Exception as exc:
                diagnostics["complete"] = False
                diagnostics["errors"].append({"match_id": match_id, "reason": "match_detail_fetch_failed"})
                print(f"WARNING: failed to fetch FotMob match {match_id}: {exc}")
                continue
            diagnostics["matches_checked"] += 1

            page_props = match_payload.get("props", {}).get("pageProps", {})
            general = page_props.get("general", {}) or {}
            content = page_props.get("content", {}) or {}
            shotmap = content.get("shotmap", {}) or {}
            shots = shotmap.get("shots")
            if not isinstance(shots, list):
                diagnostics["complete"] = False
                diagnostics["errors"].append({"match_id": match_id, "reason": "missing_shotmap"})
                shots = []

            home_team = str(
                general.get("homeTeam", {}).get("name")
                or match.get("home", {}).get("longName")
                or match.get("home", {}).get("name")
                or ""
            ).strip()
            away_team = str(
                general.get("awayTeam", {}).get("name")
                or match.get("away", {}).get("longName")
                or match.get("away", {}).get("name")
                or ""
            ).strip()
            match_date = str(general.get("matchTimeUTCDate") or status.get("utcTime") or "").strip()[:10]
            if not home_team or not away_team or not match_date:
                continue

            home_id = int(general.get("homeTeam", {}).get("id") or match.get("home", {}).get("id") or 0)
            away_id = int(general.get("awayTeam", {}).get("id") or match.get("away", {}).get("id") or 0)

            for shot in shots:
                if str(shot.get("situation") or "").strip().lower() != "penalty":
                    continue
                if str(shot.get("period") or "").strip().lower() == "penaltyshootout":
                    continue

                team_id = int(shot.get("teamId") or 0)
                if team_id == home_id:
                    team_name = home_team
                    opponent_name = away_team
                    is_home = True
                elif team_id == away_id:
                    team_name = away_team
                    opponent_name = home_team
                    is_home = False
                else:
                    continue

                player_name = str(shot.get("fullName") or shot.get("playerName") or "").strip()
                if not player_name:
                    continue

                team_key = team_key_func(team_name)
                opponent_key = team_key_func(opponent_name)
                if not team_key or not opponent_key:
                    continue

                minute = int(shot.get("min") or 0)
                event_type = str(shot.get("eventType") or "").strip()
                event_result, scored_flag = _normalize_event_result(event_type)
                team_match_key = (match_date, team_key, opponent_key)
                taker_key = (match_date, team_key, opponent_key, player_name)

                distinct_takers_by_team_match[team_match_key].add(player_name)
                kickoff = str(general.get("matchTimeUTCDate") or "")
                context_key = (match_date, team_key, opponent_key)
                saved_order = saved_hierarchies.get((str(match_id), *context_key))
                retained = _apply_hierarchy_fallback(dict(context_map.get(context_key) or {}), saved_order, kickoff)
                proof_context = _apply_hierarchy_fallback(retained, hierarchy_map.get(team_key), kickoff)
                context_map[context_key] = proof_context
                primary = str(proof_context.get("primary") or "")
                lineup = content.get("lineup")
                team_lineup = (lineup if isinstance(lineup, dict) else {}).get("homeTeam" if is_home else "awayTeam") or {}
                detail_status = (page_props.get("header") or {}).get("status") or {}
                finished = general.get("finished") is True and detail_status.get("finished") is True
                team_lineup = _attach_match_timeline(team_lineup, content, is_home, finished, detail_status)
                added_time = int(shot.get("minAdded") or 0)
                on_pitch, proof = _on_pitch_at(team_lineup, primary, minute, added_time)
                event_id = shot.get("id")
                identity = str(event_id) if event_id is not None else f"missing|{minute}|{player_name}"
                evidence = {"id": f"fotmob|{league_key}|{match_id}|{identity}",
                            "source_event_id": str(event_id) if event_id is not None else "", "match_id": str(match_id),
                            "source_url": match_payload.get("_source_url", ""), "observed_at": observed_at,
                            "event_date": match_date, "season": season, "team": team_name, "taker": player_name,
                            "primary": primary, "primary_on_pitch": on_pitch if finished else None, "on_pitch_proof": proof,
                            "minute": minute, "penalty_kind": "in_match", "competitive": True, "finished": finished,
                            "match": f"{home_team} vs {away_team}", "event_result": event_result}
                grouped_events[taker_key].append(
                    {
                        "date": match_date,
                        "match": f"{home_team} vs {away_team}",
                        "team": team_name,
                        "opponent": opponent_name,
                        "team_key": team_key,
                        "opponent_key": opponent_key,
                        "is_home": is_home,
                        "player_name": player_name,
                        "minute": minute,
                        "added_time": added_time,
                        "kickoff": str(general.get("matchTimeUTCDate") or ""),
                        "event_type": event_type,
                        "event_result": event_result,
                        "penalties_scored": scored_flag,
                        "lineup_side": team_lineup,
                        "finished": finished,
                        "evidence": evidence,
                    }
                )

    rows: List[dict] = []
    for (match_date, team_key, opponent_key, player_name), events in grouped_events.items():
        sample = min(events, key=lambda e: (e["minute"], e.get("added_time", 0)))
        context = dict(
            context_map.get((match_date, team_key, opponent_key))
            or _blank_context(
                league_key=league_key,
                match_date=match_date,
                team_name=sample["team"],
                team_key=team_key,
                opponent_name=sample["opponent"],
                opponent_key=opponent_key,
                home_team=sample["match"].split(" vs ")[0],
                away_team=sample["match"].split(" vs ")[1],
                is_home=bool(sample["is_home"]),
            )
        )
        context = _apply_hierarchy_fallback(context, hierarchy_map.get(team_key), sample.get("kickoff", ""))

        hierarchy = {
            "primary": context.get("primary", ""),
            "secondary": context.get("secondary", ""),
            "tertiary": context.get("tertiary", ""),
        }
        actual_role = penalty_role_for_player(hierarchy, player_name)
        attempts = len(events)
        scored = sum(int(event.get("penalties_scored") or 0) for event in events)
        minute_label = ", ".join(str(event["minute"]) for event in sorted(events, key=lambda item: item["minute"]) if event["minute"])
        distinct_takers = len(distinct_takers_by_team_match[(match_date, team_key, opponent_key)])
        penalty_minute = min((int(event.get("minute") or 0) for event in events), default=0)
        lineup_side = sample.get("lineup_side") or {}
        def pitch_status(name):
            if not str(name or "").strip():
                if context.get("_hierarchy_unrecorded"):
                    return "Not recorded - pre-match hierarchy unavailable"
                return "Not assigned - hierarchy slot empty"
            present, proof = _on_pitch_at(lineup_side, name, penalty_minute, sample.get("added_time", 0))
            if present is None:
                return "Unknown - " + proof.get("reason", "match_not_finished").replace("_", " ")
            if proof.get("reason") == "absent_from_matchday_squad":
                return "No - absent from matchday squad"
            detail = "started" if proof.get("bucket") == "starters" else "unavailable in match squad" if proof.get("bucket") == "unavailable" else "bench"
            for sub in proof.get("substitutions") or []:
                added = f"+{sub['added_time']}" if sub.get("added_time") else ""
                detail += f", {'on' if sub['type'] == 'subin' else 'off'} {sub['time']}{added}'"
            return ("Yes - " if present else "No - ") + detail
        primary_pitch, secondary_pitch, tertiary_pitch = (pitch_status(hierarchy[k]) for k in ("primary", "secondary", "tertiary"))
        actual_pitch = pitch_status(player_name)

        # Only a single, fully observed penalty can confirm routine backup duty.
        if attempts == 1:
            context["_penalty_pitch_status"] = dict(zip(
                ("primary", "secondary", "tertiary"),
                (primary_pitch, secondary_pitch, tertiary_pitch),
            ))

        review_type = classify_review_type(
            context=context,
            actual_role=actual_role,
            distinct_takers_in_match=distinct_takers,
        )

        rows.append(
            {
                "date": match_date,
                "league": league_key,
                "review_source": "fotmob_live",
                "match": sample["match"],
                "team": sample["team"],
                "opponent": sample["opponent"],
                "actual_taker": player_name,
                "actual_role_pre_match": actual_role,
                "penalties_attempted": attempts,
                "penalties_scored": scored,
                "distinct_takers_in_match": distinct_takers,
                "minute": minute_label,
                "event_type": _summarise_event_type(event["event_type"] for event in events),
                "event_result": _summarise_event_result(scored, attempts),
                "primary_pre_match": context.get("primary", ""),
                "secondary_pre_match": context.get("secondary", ""),
                "tertiary_pre_match": context.get("tertiary", ""),
                "primary_lineup_status": context.get("primary_lineup_status", ""),
                "secondary_lineup_status": context.get("secondary_lineup_status", ""),
                "tertiary_lineup_status": context.get("tertiary_lineup_status", ""),
                "active_taker_pre_match": context.get("active_taker_pre_match", ""),
                "active_slot_pre_match": context.get("active_slot_pre_match", ""),
                "team_lineup_status": context.get("team_lineup_status", ""),
                "review_type": review_type,
                "review_priority": review_priority(review_type),
                "editorial_note": build_editorial_note(
                    actual_taker=player_name,
                    attempts=attempts,
                    event_result=_summarise_event_result(scored, attempts),
                    team=sample["team"],
                    opponent=sample["opponent"],
                    context=context,
                    review_type=review_type,
                ),
                "context_generated_at": context.get("_generated_at", ""),
                "context_source_path": context.get("_source_path", ""),
                "actual_taker_match_status": actual_pitch,
                "primary_on_pitch_at_penalty": primary_pitch,
                "secondary_on_pitch_at_penalty": secondary_pitch,
                "tertiary_on_pitch_at_penalty": tertiary_pitch,
                "actual_taker_on_pitch_at_penalty": actual_pitch,
                "event_evidence": [event["evidence"] for event in events],
            }
        )

    priority_order = {"high": 0, "medium": 1, "low": 2}
    rows.sort(
        key=lambda row: (
            row.get("date", ""),
            priority_order.get(str(row.get("review_priority", "medium")), 9),
            row.get("team", ""),
            row.get("actual_taker", ""),
        ),
        reverse=True,
    )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a same-night FotMob penalty review queue")
    parser.add_argument("--league", choices=sorted(LEAGUE_CONFIGS), required=True, help="League to fetch")
    parser.add_argument("--date", default=_today_fotmob_date(), help="FotMob date in YYYYMMDD format")
    parser.add_argument("--days-back", type=int, default=6, help="Include this many days before --date in the live review queue")
    parser.add_argument("--output", default="", help="Override CSV output path")
    parser.add_argument("--json-output", default="", help="Override JSON output path")
    args = parser.parse_args()

    config = LEAGUE_CONFIGS[args.league]
    diagnostics: dict = {}
    rows = build_live_review_rows(args.league, _fotmob_date_window(args.date, args.days_back), diagnostics)
    output_csv = Path(args.output) if args.output else config["output_csv"]
    output_json = Path(args.json_output) if args.json_output else config["output_json"]
    _write_csv(output_csv, rows)
    _write_json(
        output_json,
        {
            "schema_version": 1,
            "generated_at": datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "league": args.league,
            "row_count": len(rows),
            "rows": rows,
            "source_health": diagnostics,
        },
    )

    print(f"League:      {args.league}")
    print(f"FotMob date: {args.date}")
    print(f"Days back:   {args.days_back}")
    print(f"Rows:        {len(rows)}")
    print(f"Saved CSV:   {output_csv}")
    print(f"Saved JSON:  {output_json}")


if __name__ == "__main__":
    main()
