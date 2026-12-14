"""Player serve/return stats and head-to-head from the local OnCourt extract.

Replaces the Sackmann/TML inputs of the weekly tennis job. Sackmann's ATP/WTA
repositories are gone (the archive mirror stops at 25 May 2026) and the TML files
stopped arriving in 2026, so those inputs went stale without any warning. OnCourt
carries the same official serve stats (identical on 6,440 of 6,446 matches checked
for Jan-May 2026), is refreshed daily, and uses our own player IDs, so no name
mapping is needed.

Output columns are unchanged, so the fair odds code reads them exactly as before.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from tennis_source_contract import validated_stat_rows

ROOT = Path(__file__).resolve().parent.parent
ONCOURT_DIR = ROOT / "data" / "oncourt"
STATUS_PATH = ROOT / "data" / "tennis-input-health" / "player-stats-source.json"

# OnCourt tournament ranks: 0 ITF, 1 Challenger, 2 ATP 250/500 and team events,
# 3 Masters 1000, 4 Grand Slams, 5 Davis Cup, 6 juniors. The old Sackmann inputs
# covered tour, qualifying, Challenger and Davis Cup, never ITF or juniors.
INCLUDED_RANKS = {"1", "2", "3", "4", "5"}
# OnCourt courts: 1 Hard, 2 Clay, 3 I.hard, 4 Carpet, 5 Grass, 6 Acrylic, 10 N/A.
SURFACES = {"1": "Hard", "2": "Clay", "3": "I.hard", "5": "Grass", "6": "Hard"}
DEFAULT_SINCE = "2022-01-01"
DEFAULT_MAX_AGE_DAYS = 21


class StaleSource(RuntimeError):
    pass


@dataclass(frozen=True)
class Match:
    winner_id: int
    loser_id: int
    tour_id: int
    round_id: int
    date: str
    surface: str
    stats: dict | None


def _read(path: Path):
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        yield from csv.DictReader(fh)


def _int(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def load_matches(oncourt_dir: Path | None = None, since: str = DEFAULT_SINCE):
    """Completed ATP tour, qualifying, Challenger and Davis Cup singles since `since`, oldest first."""
    oncourt_dir = Path(oncourt_dir or ONCOURT_DIR)
    tours = {}
    for row in _read(oncourt_dir / "tours_atp.csv"):
        surface = SURFACES.get((row.get("court_id") or "").strip())
        if surface and (row.get("rank") or "").strip() in INCLUDED_RANKS:
            tours[row["id"].strip()] = surface
    games = []
    for row in _read(oncourt_dir / "games_atp.csv"):
        try:
            key = tuple(int(row[k]) for k in ("winner_id", "loser_id", "tour_id", "round_id"))
        except (KeyError, TypeError, ValueError):
            continue
        surface = tours.get(str(key[2]))
        day = (row.get("date") or "")[:10]
        if surface and day and day >= since and key[0] != key[1]:
            games.append((key, day, surface))
    # Same point-count checks as the hold/return profiles (tennis_source_contract):
    # rows with missing, inconsistent or non-reciprocal counts are not used.
    accepted, _reasons = validated_stat_rows(list(_read(oncourt_dir / "stat_atp.csv")), {g[0] for g in games})
    stats = {tuple(int(r[k]) for k in ("winner_id", "loser_id", "tour_id", "round_id")): r for r in accepted}
    out = [Match(*key, day, surface, stats.get(key)) for key, day, surface in games]
    out.sort(key=lambda m: (m.date, m.tour_id, m.round_id, m.winner_id, m.loser_id))
    return out


def _blank():
    return dict(match_count=0, service_points=0, service_games=0, first_serves_in=0, first_serve_points_won=0,
                second_serve_points=0, second_serve_points_won=0, aces=0, double_faults=0, break_points_saved=0,
                break_points_faced=0, return_break_points_converted=0, return_break_points_chances=0)


def _add(rec, s, me, opp):
    svpt = _int(s.get(f"{me}_svpt"))
    first_in = _int(s.get(f"{me}_fs"))
    faced, saved = _int(s.get(f"{me}_bpfaced")), _int(s.get(f"{me}_bpsaved"))
    opp_faced, opp_saved = _int(s.get(f"{opp}_bpfaced")), _int(s.get(f"{opp}_bpsaved"))
    if svpt <= 0 and faced <= 0 and opp_faced <= 0:
        return
    rec["match_count"] += 1
    rec["service_points"] += svpt
    rec["first_serves_in"] += first_in
    rec["first_serve_points_won"] += _int(s.get(f"{me}_w1s"))
    rec["second_serve_points"] += max(0, svpt - first_in)
    rec["second_serve_points_won"] += _int(s.get(f"{me}_w2s"))
    rec["aces"] += _int(s.get(f"{me}_ace"))
    rec["double_faults"] += _int(s.get(f"{me}_df"))
    rec["break_points_saved"] += saved
    rec["break_points_faced"] += faced
    rec["return_break_points_converted"] += max(0, opp_faced - opp_saved)
    rec["return_break_points_chances"] += opp_faced


def _rate(n, d):
    return None if d <= 0 else round(n / d, 4)


def advanced_stats(matches):
    """Rows for player_advanced_stats, one per (player_id, surface)."""
    agg = defaultdict(_blank)
    for m in matches:
        if not m.stats:
            continue
        _add(agg[(m.winner_id, m.surface)], m.stats, "w", "l")
        _add(agg[(m.loser_id, m.surface)], m.stats, "l", "w")
    rows = []
    for (pid, surface), rec in sorted(agg.items()):
        if rec["match_count"] == 0:
            continue
        rows.append({
            "player_id": pid,
            "surface": surface,
            "first_serve_pct": _rate(rec["first_serves_in"], rec["service_points"]),
            "first_serve_win_pct": _rate(rec["first_serve_points_won"], rec["first_serves_in"]),
            "second_serve_win_pct": _rate(rec["second_serve_points_won"], rec["second_serve_points"]),
            "ace_rate": _rate(rec["aces"], rec["service_points"]),
            "df_rate": _rate(rec["double_faults"], rec["service_points"]),
            "bp_save_pct": _rate(rec["break_points_saved"], rec["break_points_faced"]),
            "bp_convert_pct": _rate(rec["return_break_points_converted"], rec["return_break_points_chances"]),
            **rec,
        })
    return rows


def head_to_head(matches):
    """Rows for player_h2h, one per (lower id, higher id, surface)."""
    agg = defaultdict(lambda: {"wins_a": 0, "wins_b": 0, "match_count": 0, "last_match_date": None})
    for m in matches:
        a, b = sorted((m.winner_id, m.loser_id))
        rec = agg[(a, b, m.surface)]
        rec["wins_a" if m.winner_id == a else "wins_b"] += 1
        rec["match_count"] += 1
        if rec["last_match_date"] is None or m.date > rec["last_match_date"]:
            rec["last_match_date"] = m.date
    return [{"player_a_id": a, "player_b_id": b, "surface": s, **rec} for (a, b, s), rec in sorted(agg.items())]


def freshness(matches, today: date | None = None, max_age_days: int = DEFAULT_MAX_AGE_DAYS):
    today = today or date.today()
    latest = max((m.date for m in matches if m.stats), default=None)
    age = (today - date.fromisoformat(latest)).days if latest else None
    ok = age is not None and age <= max_age_days
    return {"state": "ok" if ok else "stale", "latest_match_date": latest, "age_days": age,
            "max_age_days": max_age_days, "checked_on": today.isoformat(), "source": "oncourt"}


def require_fresh(state):
    if state["state"] != "ok":
        raise StaleSource(
            f"OnCourt serve stats are stale: newest match {state['latest_match_date']} "
            f"({state['age_days']} days old, limit {state['max_age_days']}). Refusing to rebuild player stats."
        )
