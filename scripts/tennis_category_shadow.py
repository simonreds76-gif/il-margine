"""Bounded paired ML research using one in-memory production input load.

No HTTP, Supabase writes, alert delivery, outcome lookup or model promotion.
Quotes come from existing local Pinnacle captures. Profit is never fabricated
from today's features and past results. New evidence is append-only.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import math
import time
import tennis_tournament_category

from tennis_tournament_category import POLICY_VERSION, normalized

MAX_DAILY_FILES = 2
MAX_BYTES = 1_000_000
CPU_SECONDS = 30
PARITY_FIELDS = ("p1_win_prob", "p2_win_prob", "p1_win_prob_raw", "p2_win_prob_raw",
                 "confidence", "data_coverage_tag", "p_serve_return", "p_elo", "p_rank",
                 "series", "component_weights")


def key(row):
    return tuple(str(row.get(k) or "") for k in
                 ("tour_id", "player1_id", "player2_id", "round_id", "draw"))


def indexed(rows):
    result = {key(r): r for r in rows}
    if len(result) != len(rows):
        raise ValueError("duplicate fixture identity")
    return result


def verify_parity(original, replay):
    a, b = indexed(original), indexed(replay)
    if a.keys() != b.keys():
        raise ValueError("control replay changed fixture universe")
    for k in a:
        if any(a[k].get(f) != b[k].get(f) for f in PARITY_FIELDS):
            raise ValueError("control replay changed a probability or parameter path")


def utc(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError):
        return None


def full_name(value):
    return " ".join(sorted(normalized(value).split()))


def tournament_tokens(value):
    ignore = {"atp", "challenger", "masters", "1000", "500", "250", "qualifying", "qualification"}
    return set(normalized(value).split()) - ignore


def load_quotes(root, now):
    folder = root / "data/pinnacle-history"
    files = sorted([p for day in (now, now - timedelta(days=1))
                    for p in folder.glob(f"pinnacle-history-{day:%Y%m%d}-*.csv")], reverse=True)[:8]
    rows, hashes = [], {}
    for file in files:
        if file.stat().st_size > MAX_BYTES:
            continue
        data = file.read_bytes()
        hashes[file.name] = hashlib.sha256(data).hexdigest()
        for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig"))):
            captured, kickoff = utc(row.get("captured_at")), utc(row.get("kickoff_iso"))
            if not captured or not kickoff or not captured <= now < kickoff:
                continue
            if now - captured > timedelta(hours=2) or kickoff - now > timedelta(days=7):
                continue
            if str(row.get("bookmaker", "")).casefold() != "pinnacle":
                continue
            rows.append(row)
    return rows, hashes


def quote_for(row, quotes):
    pair = (full_name(row.get("player1")), full_name(row.get("player2")))
    tokens = tournament_tokens(row.get("event_key") or row.get("tour_name"))
    if not all(pair) or not tokens:
        return None, "missing_identity"
    matched = []
    for q in quotes:
        names = (full_name(q.get("player1_name")), full_name(q.get("player2_name")))
        if set(names) != set(pair) or not tokens <= tournament_tokens(q.get("league_name")):
            continue
        if (row.get("official_category") == "Challenger") != (q.get("league") == "Challenger"):
            continue
        matched.append((q, names != pair))
    if not matched:
        return None, "no_recent_verified_prematch_quote"
    if len({q.get("kickoff_iso") for q, _ in matched}) != 1:
        return None, "ambiguous_start_time"
    q, reverse = max(matched, key=lambda item: utc(item[0]["captured_at"]))
    try:
        a, b = float(q["odds2" if reverse else "odds1"]), float(q["odds1" if reverse else "odds2"])
    except (KeyError, ValueError):
        return None, "invalid_quote"
    if not all(math.isfinite(x) and x > 1 for x in (a, b)):
        return None, "invalid_quote"
    return {"odds1": a, "odds2": b, "captured_at": q["captured_at"],
            "kickoff_iso": q["kickoff_iso"], "market_p1": (1/a) / (1/a + 1/b)}, "verified"


def load_policy(root):
    path = root / "scripts/tennis-model-market-gap-audit.py"
    spec = importlib.util.spec_from_file_location("category_frozen_policy", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def selection(row, quote, policy):
    p, m = row["p1_win_prob"], quote["market_p1"]
    ev1, ev2 = (p * quote["odds1"] - 1) * 100, ((1-p) * quote["odds2"] - 1) * 100
    side, ev = ("P1", ev1) if ev1 >= ev2 else ("P2", ev2)
    gap = abs(max(p, 1-p) - max(m, 1-m)) * 100
    flip = ((p >= .5) != (m >= .5) and abs(p-.5) >= .03 and abs(m-.5) >= .03)
    guard = max(p, 1-p, m, 1-m) > .8
    series = (row["official_category"] if row["model_policy"] != "legacy"
              else policy.legacy_series_bucket(row["tour_name"], row.get("tour_rank")))
    profiles = [v for v in ("strict", "volume_200") if policy.policy_profile_eligible(
        row["surface"], series, row["confidence"], ev, guard, v)]
    cohorts = policy.registered_replacement_cohorts(row["surface"], series, row["confidence"], ev, gap, flip, guard)
    hard = (flip and row["surface"] == "Hard" and gap <= 10 and profiles
            and row["data_coverage_tag"] == "HIGH" and not guard)
    lane = "provisional_hard" if hard else "provisional_expansion" if cohorts else None
    return {"lane": lane, "side": side if lane else None, "legacy_policy_bucket": series,
            "ev_pct": round(ev, 5), "favorite_magnitude_gap_pp": round(gap, 5),
            "same_player_gap_pp": round(abs(p-m)*100, 5)}


def capture_paired_comparison(root, compute, production_rows, *, as_of, model_path, now=None, output_root=None, production_policy="category_corrected"):
    now = now or datetime.now(timezone.utc)
    if not now.tzinfo:
        raise ValueError("timezone required")
    now = now.astimezone(timezone.utc)
    if as_of != date.today():
        raise ValueError("input day changed; refuse current-data historical replay")
    folder = (output_root or root) / "data/tennis-ml-research/category-comparison" / f"{now:%Y-%m-%d}"
    if folder.exists():
        # Empty quote packets are retained for diagnosis, but must not consume
        # both slots before the daily history capture has actually run.
        used = 0
        for saved in folder.glob("*.json"):
            try:
                packet = json.loads(saved.read_bytes())
                used += bool(packet.get("summary", {}).get("verified", 0))
            except (ValueError, OSError):
                used += 1
        if used >= MAX_DAILY_FILES:
            return "daily_limit"
    quotes, quote_hashes = load_quotes(root, now)
    if not quotes:
        return "no_recent_prematch_quotes"
    deadline = time.monotonic() + CPU_SECONDS
    with contextlib.redirect_stdout(io.StringIO()):
        control, _, _ = compute("legacy", True, deadline)
        corrected, _, excluded = compute("category_corrected", True, deadline)
        verify_parity(production_rows, corrected if production_policy == "category_corrected" else control)
        calibration, _, _ = compute("calibration_zero_intercept", True, deadline)
    if as_of != date.today():
        raise ValueError("input day changed during computation")
    controls, categories, calibrations = indexed(control), indexed(corrected), indexed(calibration)
    if calibrations.keys() != categories.keys() or not categories.keys() <= controls.keys():
        raise ValueError("candidate fixture identities differ")
    policy = load_policy(root)
    exclusions = indexed(excluded)
    rows, counts = [], Counter()
    for k, old in controls.items():
        new, cal = categories.get(k), calibrations.get(k)
        q, reason = quote_for(old, quotes)
        # A long compute cannot turn a just-started match into pre-match evidence.
        if q and utc(q["kickoff_iso"]) <= datetime.now(timezone.utc):
            q, reason = None, "started_during_computation"
        old_sel = selection(old, q, policy) if q else None
        new_sel = selection(new, q, policy) if q and new else None
        cal_sel = selection(cal, q, policy) if q and cal else None
        counts[reason] += 1
        counts["category_probability_changed"] += bool(new and new["p1_win_prob"] != old["p1_win_prob"])
        counts["category_parameter_path_changed"] += bool(new and new["series"] != old["series"])
        counts["category_excluded"] += new is None
        counts["calibration_probability_changed"] += bool(cal and new and cal["p1_win_prob"] != new["p1_win_prob"])
        if q and new:
            counts["category_selection_changed"] += (old_sel["lane"], old_sel["side"]) != (new_sel["lane"], new_sel["side"])
        rows.append({"control": old, "category_corrected": new, "calibration_only": cal,
                     "category_exclusion": exclusions.get(k), "quote": q, "quote_status": reason,
                     "control_selection": old_sel, "category_selection": new_sel, "calibration_selection": cal_sel})
    if not counts["verified"]:
        return "no_verified_fixture_quotes:" + json.dumps(dict(counts), sort_keys=True)
    source_files = [model_path, Path(__file__), Path(tennis_tournament_category.__file__),
                    root / "scripts/tennis-model-market-gap-audit.py", root / "scripts/live_model_v2.py",
                    root / "scripts/matchup_model.py", root / "src/lib/tennis_prob.py"]
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
    payload = {"schema_version": 2, "production_policy": production_policy, "captured_at": now.isoformat(), "category_policy": POLICY_VERSION,
               "input_policy": "single_load_shared_in_memory; exact_control_replay_verified",
               "status": "research_only_no_stakes_no_alerts", "as_of": str(as_of),
               "calibration_policy": "corrected_categories_zero_intercept_existing_B_and_blend; not_fitted_not_promoted",
               "quote_policy": "existing_capture_under_2h_before_kickoff; no_executable_price_guarantee",
               "historical_replay": False, "source_sha256": sources, "quote_sha256": quote_hashes,
               "summary": {"fixtures": len(control), **counts}, "rows": rows}
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(data) > MAX_BYTES:
        return "size_limit"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (hashlib.sha256(data).hexdigest() + ".json")
    with target.open("xb") as f:
        f.write(data)
    return "saved:" + json.dumps(payload["summary"], sort_keys=True)


def write_live_category_status(root, rows, excluded):
    """Compact local health evidence, called only after production sync succeeds."""
    payload = {"schema_version": 1, "published_at": datetime.now(timezone.utc).isoformat(),
               "category_policy": POLICY_VERSION, "live_policy": "category_corrected",
               "forecasts": len(rows), "categories": dict(Counter(r["official_category"] for r in rows)),
               "excluded_count": len(excluded), "excluded": excluded,
               "calibration_changed": False, "stakes_changed": False}
    target = root / "data/tennis-ml-research/category-live-status.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temp.replace(target)
