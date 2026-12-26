#!/usr/bin/env python3
"""Register and score price-independent Most Aces 1X2 forecasts.

This ledger measures forecast quality from actual ace counts even when BetMGM
does not expose the Stat Bets market through the configured odds feed. It does
not calculate ROI, value, or CLV.
"""

from __future__ import annotations

import argparse
import csv
from datetime import UTC, date, datetime
import hashlib
import importlib.util
import json
import math
from pathlib import Path
from model_lifecycle import most_aces_suspended
import sys
from typing import Any

from tennis_most_aces import norm_name, pair_key, result_from_counts


ROOT = Path(__file__).resolve().parents[1]
PROPS = ROOT / "data" / "tennis-props"
DEFAULT_BOARD = PROPS / "shadow" / "most-aces-1x2-board.csv"
DEFAULT_LEDGER = PROPS / "shadow" / "most-aces-1x2-forecasts.csv"
DEFAULT_REPORT = PROPS / "shadow" / "most-aces-1x2-forecast-report.txt"
DEFAULT_JSON = PROPS / "shadow" / "most-aces-1x2-forecast-report.json"
DEFAULT_SACKMANN = ROOT / "data" / "sackmann"
DEFAULT_ONCOURT = ROOT / "data" / "oncourt"
FIELDS = [
    "forecast_id", "registered_at_utc", "date", "tour", "tournament", "round",
    "surface", "player1", "player2", "player1_mean", "player2_mean", "rho",
    "p_player1", "p_draw", "p_player2", "fair_player1", "fair_draw",
    "fair_player2", "quote_status", "quote_reason",
    "predicted_outcome", "settlement_status",
    "actual_player1_aces", "actual_player2_aces", "actual_outcome",
    "prediction_correct", "model_brier", "model_logloss", "player1_abs_error",
    "player2_abs_error", "settled_at_utc", "settlement_source",
    "settlement_note", "model", "notes",
    "integrity_status", "integrity_note", "canonical_forecast_id", "settlement_match_date",
    "original_settlement_status",
]


def load_settlement_module():
    path = ROOT / "scripts" / "tennis-props-settle-shadow.py"
    spec = importlib.util.spec_from_file_location("most_aces_forecast_settlement", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import settlement helpers from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


SETTLE = load_settlement_module()


def load_board_module():
    path = ROOT / "scripts" / "build-tennis-props-board.py"
    spec = importlib.util.spec_from_file_location("most_aces_forecast_board_identity", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import board identity helpers from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


BOARD = load_board_module()


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in FIELDS})


def number(value: object) -> float | None:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def forecast_id(row: dict[str, str]) -> str:
    payload = "|".join(
        [
            str(row.get("date") or ""),
            str(row.get("tour") or "").upper(),
            SETTLE.norm_text(row.get("tournament")),
            str(row.get("round") or "").upper(),
            *pair_key(row.get("player1"), row.get("player2")),
            str(row.get("model") or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def predicted_outcome(row: dict[str, str]) -> str:
    probabilities = {
        "P1": number(row.get("p_player1")) or 0.0,
        "DRAW": number(row.get("p_draw")) or 0.0,
        "P2": number(row.get("p_player2")) or 0.0,
    }
    return max(probabilities, key=probabilities.get)


def register(board_rows: list[dict[str, str]], ledger: list[dict[str, str]], result_indexes: tuple[dict, dict] | None = None) -> int:
    audit_duplicate_forecasts(ledger)
    known = {row.get("forecast_id", "") for row in ledger}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    added = 0
    for board in board_rows:
        row_id = forecast_id(board)
        if not row_id or row_id in known:
            continue
        # A schedule rolling over midnight must not create another forward
        # observation. Preserve the first forecast, including its probabilities.
        if any(same_fixture(board, old) and board.get("model", "") == old.get("model", "") for old in ledger):
            continue
        row = {field: str(board.get(field) or "") for field in FIELDS}
        row.update(
            {
                "forecast_id": row_id,
                "registered_at_utc": now,
                "predicted_outcome": predicted_outcome(board),
                "settlement_status": "pending",
                "notes": "OUTCOME_ONLY_NO_PRICE_NO_ROI_NO_CLV",
            }
        )
        if result_indexes is not None:
            target = SETTLE.parse_signal_date(row.get("date"))
            if target is not None:
                key = ((row.get("tour") or "").upper(), target.year, pair_key(row.get("player1"), row.get("player2")))
                sackmann, oncourt = result_indexes
                if choose_forecast_result(row, oncourt.get(key, []) or sackmann.get(key, [])) is not None:
                    row.update({
                        "settlement_status": "quarantined",
                        "integrity_status": "RESULT_ALREADY_AVAILABLE_AT_REGISTRATION",
                        "integrity_note": "Local completed result existed before registration; excluded from forward evidence.",
                    })
        ledger.append(row)
        known.add(row_id)
        added += 1
    return added


def signal_row(row: dict[str, str]) -> dict[str, str]:
    return {
        "date": row.get("date", ""),
        "tour": row.get("tour", ""),
        "tournament": row.get("tournament", ""),
        "player": row.get("player1", ""),
        "opponent": row.get("player2", ""),
    }


def same_fixture(left: dict[str, str], right: dict[str, str]) -> bool:
    left_date = SETTLE.parse_signal_date(left.get("date"))
    right_date = SETTLE.parse_signal_date(right.get("date"))
    if left_date is None or right_date is None or left_date.year != right_date.year:
        return False
    same_identity = (
        str(left.get("tour") or "").upper() == str(right.get("tour") or "").upper()
        and SETTLE.tournament_overlap(left.get("tournament", ""), right.get("tournament", ""))
        and pair_key(left.get("player1"), left.get("player2")) == pair_key(right.get("player1"), right.get("player2"))
        and str(left.get("round") or "").upper() == str(right.get("round") or "").upper()
    )
    # Missing round is not enough evidence to collapse separate-day meetings.
    max_shift = 14 if str(left.get("round") or "").strip() else 0
    return same_identity and abs((left_date - right_date).days) <= max_shift


def fixture_bucket(row):
    # Necessary identity conditions only. Keep same_fixture's tournament,
    # date, rescheduling and ambiguity rules as the final authority.
    return (str(row.get("tour") or "").upper(),
            str(row.get("round") or "").upper(),
            pair_key(row.get("player1"), row.get("player2")))


def audit_duplicate_forecasts(rows: list[dict[str, str]]) -> int:
    """Preserve duplicate records for audit, excluding them from scored evidence."""
    canonical: dict[tuple, list[dict[str, str]]] = {}
    quarantined = 0
    for row in sorted(rows, key=lambda item: (item.get("registered_at_utc") or "9999", item.get("forecast_id", ""))):
        bucket = canonical.setdefault((row.get("model", ""), fixture_bucket(row)), [])
        first = next((prior for prior in bucket if same_fixture(prior, row)), None)
        if first is not None:
            if not row.get("original_settlement_status") and row.get("settlement_status") != "quarantined":
                row["original_settlement_status"] = row.get("settlement_status", "")
            row.update({
                "settlement_status": "quarantined",
                "integrity_status": "DUPLICATE_FIXTURE_FORECAST",
                "integrity_note": "Repeated schedule snapshot; excluded from forward scores. Original outcome retained for audit.",
                "canonical_forecast_id": first.get("forecast_id", ""),
            })
            quarantined += 1
        else:
            bucket.append(row)
    return quarantined


def choose_forecast_result(row: dict[str, str], candidates: list[dict[str, str]]) -> dict[str, str] | None:
    target = SETTLE.parse_signal_date(row.get("date"))
    if target is None:
        return None
    valid: dict[tuple[str, ...], dict[str, str]] = {}
    for match in candidates:
        if not SETTLE.tournament_overlap(row.get("tournament", ""), match.get("tourney_name", "")):
            continue
        actual_date = SETTLE.parse_sackmann_date(match.get("tourney_date"))
        if actual_date is None:
            continue
        if match.get("_settlement_source") == "oncourt":
            if row.get("round"):
                tournament = BOARD.canonical_tournament_name(match.get("tourney_name")) or row.get("tournament", "")
                matched_round = str(match.get("round") or BOARD.round_label(match.get("round_id"), tournament)).upper()
                if matched_round != str(row["round"]).upper():
                    continue
            # OnCourt supplies match dates; allow a local/UTC midnight boundary.
            if abs((actual_date - target).days) > 1:
                continue
        else:
            # Sackmann dates describe the tournament's start, not match kickoff.
            # Require round identity as well as a bounded tournament window.
            if not row.get("round") or str(row["round"]).upper() != str(match.get("round") or "").upper() or not 0 <= (target - actual_date).days <= 21:
                continue
        signature = tuple(str(match.get(key) or "") for key in ("tourney_date", "tourney_name", "winner_name", "loser_name", "round", "score", "w_ace", "l_ace"))
        valid[signature] = match
    return next(iter(valid.values())) if len(valid) == 1 else None


def settle(
    ledger: list[dict[str, str]],
    sackmann_dir: Path,
    oncourt_dir: Path,
    result_indexes: tuple[dict, dict] | None = None,
) -> int:
    audit_duplicate_forecasts(ledger)
    signals = [signal_row(row) for row in ledger if row.get("settlement_status") == "pending"]
    sackmann, oncourt = result_indexes if result_indexes is not None else (
        SETTLE.load_sackmann_index(sackmann_dir),
        SETTLE.load_oncourt_index(oncourt_dir, signals),
    )
    now = datetime.now(UTC)
    settled = 0
    for row in ledger:
        if row.get("settlement_status") != "pending":
            continue
        try:
            target_date = date.fromisoformat(row["date"])
        except (KeyError, ValueError):
            row["settlement_note"] = "invalid_date"
            continue
        if target_date > now.date():
            row["settlement_note"] = "match_not_started"
            continue
        key = (
            (row.get("tour") or "").upper(),
            target_date.year,
            pair_key(row.get("player1"), row.get("player2")),
        )
        candidates = oncourt.get(key, []) or sackmann.get(key, [])
        match = choose_forecast_result(row, candidates)
        if not match:
            row["settlement_note"] = "result_not_found"
            continue
        score = str(match.get("score") or "").upper()
        if any(token in score for token in ("RET", "W/O", "WO", "DEF", "ABD")):
            row.update(
                {
                    "settlement_status": "void",
                    "settled_at_utc": now.isoformat(timespec="seconds"),
                    "settlement_source": match.get("_settlement_source", "sackmann"),
                    "settlement_note": f"void_score:{score}",
                }
            )
            settled += 1
            continue
        winner = norm_name(match.get("winner_name"))
        try:
            winner_aces = int(round(float(match["w_ace"])))
            loser_aces = int(round(float(match["l_ace"])))
        except (KeyError, TypeError, ValueError):
            row["settlement_note"] = "missing_ace_stats"
            continue
        if norm_name(row.get("player1")) == winner:
            actual1, actual2 = winner_aces, loser_aces
        else:
            actual1, actual2 = loser_aces, winner_aces
        outcome = result_from_counts(actual1, actual2)
        probabilities = [
            number(row.get("p_player1")) or 0.0,
            number(row.get("p_draw")) or 0.0,
            number(row.get("p_player2")) or 0.0,
        ]
        outcome_index = {"P1": 0, "DRAW": 1, "P2": 2}[outcome]
        brier = sum(
            (probability - (1.0 if index == outcome_index else 0.0)) ** 2
            for index, probability in enumerate(probabilities)
        )
        player1_mean = number(row.get("player1_mean"))
        player2_mean = number(row.get("player2_mean"))
        row.update(
            {
                "settlement_status": "settled",
                "actual_player1_aces": str(actual1),
                "actual_player2_aces": str(actual2),
                "actual_outcome": outcome,
                "prediction_correct": "yes" if row.get("predicted_outcome") == outcome else "no",
                "model_brier": f"{brier:.6f}",
                "model_logloss": f"{-math.log(max(probabilities[outcome_index], 1e-12)):.6f}",
                "player1_abs_error": (
                    "" if player1_mean is None else f"{abs(actual1 - player1_mean):.3f}"
                ),
                "player2_abs_error": (
                    "" if player2_mean is None else f"{abs(actual2 - player2_mean):.3f}"
                ),
                "settled_at_utc": now.isoformat(timespec="seconds"),
                "settlement_source": match.get("_settlement_source", "sackmann"),
                "settlement_note": f"{match.get('tourney_name', '')}:{score}",
                "settlement_match_date": match.get("tourney_date", ""),
            }
        )
        settled += 1
    return settled


def mean(rows: list[dict[str, str]], field: str) -> float | None:
    values = [number(row.get(field)) for row in rows]
    clean = [value for value in values if value is not None]
    return sum(clean) / len(clean) if clean else None


def draw_probability_summary(rows: list[dict[str, str]]) -> dict[str, Any]:
    """Probability calibration differs from the rate at which DRAW wins argmax."""
    paired = [(row, number(row.get("p_draw"))) for row in rows]
    paired = [(row, p) for row, p in paired if p is not None and 0.0 <= p <= 1.0]
    return {
        "predicted_draw_rate_pct": 100.0 * sum(p for _, p in paired) / len(paired) if paired else None,
        "draw_probability_rows": len(paired),
        "actual_draw_rate_on_probability_rows_pct": 100.0 * sum(row.get("actual_outcome") == "DRAW" for row, _ in paired) / len(paired) if paired else None,
        "modal_draw_prediction_rate_pct": 100.0 * sum(row.get("predicted_outcome") == "DRAW" for row in rows) / len(rows) if rows else None,
    }


def model_summary(rows: list[dict[str, str]]) -> dict[str, Any]:
    settled_rows = [row for row in rows if row.get("settlement_status") == "settled"]
    correct = sum(row.get("prediction_correct") == "yes" for row in settled_rows)
    predicted_draw = sum(row.get("predicted_outcome") == "DRAW" for row in settled_rows)
    actual_draw = sum(row.get("actual_outcome") == "DRAW" for row in settled_rows)
    return {
        "rows_registered": len(rows),
        "rows_settled": len(settled_rows),
        "rows_pending": sum(row.get("settlement_status") == "pending" for row in rows),
        "rows_void": sum(row.get("settlement_status") == "void" for row in rows),
        "rows_quarantined": sum(row.get("settlement_status") == "quarantined" for row in rows),
        "accuracy_pct": (100.0 * correct / len(settled_rows)) if settled_rows else None,
        "brier": mean(settled_rows, "model_brier"),
        "logloss": mean(settled_rows, "model_logloss"),
        **draw_probability_summary(settled_rows),
        "actual_draw_rate_pct": (
            100.0 * actual_draw / len(settled_rows) if settled_rows else None
        ),
    }


def event_key(row: dict[str, str]) -> tuple[str, str, str, str, tuple[str, str]]:
    return (
        row.get("date", ""),
        (row.get("tour") or "").upper(),
        SETTLE.norm_text(row.get("tournament")),
        (row.get("round") or "").upper(),
        pair_key(row.get("player1"), row.get("player2")),
    )


def paired_review_stage(paired_events: int) -> tuple[str, int | None]:
    if paired_events < 50:
        return "BUILDING", 50
    if paired_events < 100:
        return "EARLY_QA", 100
    if paired_events < 200:
        return "DIRECTIONAL_ONLY", 200
    return "REGISTERED_REVIEW", None


def paired_comparison(rows: list[dict[str, str]]) -> dict[str, Any]:
    rows = [row for row in rows if row.get("settlement_status") != "quarantined"]
    buckets = {}
    for row in rows:
        buckets.setdefault(fixture_bucket(row), []).append(row)
    paired_keys = {}
    def paired_key(row: dict[str, str]):
        # Align different model snapshots of the same rescheduled fixture;
        # retain date separation for later editions/repeated tournaments.
        if id(row) not in paired_keys:
            peers = [candidate for candidate in buckets[fixture_bucket(row)] if same_fixture(candidate, row)]
            paired_keys[id(row)] = event_key(min(peers, key=lambda item: (item.get("registered_at_utc") or "9999", item.get("date", "")))) if peers else event_key(row)
        return paired_keys[id(row)]
    settled = [row for row in rows if row.get("settlement_status") == "settled"]
    all_by_model: dict[
        str, dict[tuple[str, str, str, str, tuple[str, str]], dict[str, str]]
    ] = {}
    for row in rows:
        model = row.get("model", "")
        all_by_model.setdefault(model, {})[paired_key(row)] = row
    by_model: dict[str, dict[tuple[str, str, str, str, tuple[str, str]], dict[str, str]]] = {}
    for row in settled:
        model = row.get("model", "")
        by_model.setdefault(model, {})[paired_key(row)] = row

    direct_model = "most_aces_direct_1x2_v1"
    direct_registered = all_by_model.get(direct_model, {})
    direct = by_model.get(direct_model, {})
    control_models = [
        model for model in all_by_model
        if model != direct_model and model.startswith("v3_aces_gaussian")
    ]
    if not direct_registered or not control_models:
        stage, next_review_at = paired_review_stage(0)
        return {
            "status": "AWAITING_PAIRED_SETTLEMENTS",
            "review_stage": stage,
            "next_review_at": next_review_at,
            "direct_model": direct_model,
            "control_model": control_models[0] if control_models else None,
            "paired_events": 0,
        }

    preferred_control = "v3_aces_gaussian_copula_nb2"
    control_model = max(
        control_models,
        key=lambda model: (
            len(set(direct_registered) & set(all_by_model[model])),
            model == preferred_control,
            len(all_by_model[model]),
        ),
    )
    control = by_model.get(control_model, {})
    keys = sorted(set(direct) & set(control))
    direct_rows = [direct[key] for key in keys]
    control_rows = [control[key] for key in keys]
    direct_brier = mean(direct_rows, "model_brier")
    control_brier = mean(control_rows, "model_brier")
    direct_logloss = mean(direct_rows, "model_logloss")
    control_logloss = mean(control_rows, "model_logloss")
    stage, next_review_at = paired_review_stage(len(keys))
    return {
        "status": "EVIDENCE_BUILDING" if keys else "AWAITING_PAIRED_SETTLEMENTS",
        "review_stage": stage,
        "next_review_at": next_review_at,
        "direct_model": direct_model,
        "control_model": control_model,
        "paired_events": len(keys),
        "direct_brier": direct_brier,
        "control_brier": control_brier,
        "brier_delta_direct_minus_control": (
            direct_brier - control_brier
            if direct_brier is not None and control_brier is not None
            else None
        ),
        "direct_logloss": direct_logloss,
        "control_logloss": control_logloss,
        "logloss_delta_direct_minus_control": (
            direct_logloss - control_logloss
            if direct_logloss is not None and control_logloss is not None
            else None
        ),
    }


def report_payload(rows: list[dict[str, str]]) -> dict[str, Any]:
    # Reports must also defend against historical files written before the guard.
    rows = [dict(row) for row in rows]
    audit_duplicate_forecasts(rows)
    settled_rows = [row for row in rows if row.get("settlement_status") == "settled"]
    pending = [row for row in rows if row.get("settlement_status") == "pending"]
    predicted_draw = sum(row.get("predicted_outcome") == "DRAW" for row in settled_rows)
    actual_draw = sum(row.get("actual_outcome") == "DRAW" for row in settled_rows)
    correct = sum(row.get("prediction_correct") == "yes" for row in settled_rows)
    models = {
        model: model_summary([row for row in rows if row.get("model", "") == model])
        for model in sorted({row.get("model", "") for row in rows})
        if model
    }
    return {
        "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": "INTEGRITY_REVIEW_REQUIRED" if any(row.get("settlement_status") == "quarantined" for row in rows) else "REVIEW_READY" if any(summary["rows_settled"] >= 200 for summary in models.values()) else "EVIDENCE_BUILDING",
        "rows_registered": len(rows),
        "rows_settled": len(settled_rows),
        "rows_pending": len(pending),
        "rows_void": sum(row.get("settlement_status") == "void" for row in rows),
        "rows_quarantined": sum(row.get("settlement_status") == "quarantined" for row in rows),
        "rows_quote_ready": sum(row.get("quote_status") == "READY" for row in rows),
        "rows_price_blocked": sum(row.get("quote_status") == "BLOCKED_INPUT_QUALITY" for row in rows),
        "accuracy_pct": (100.0 * correct / len(settled_rows)) if settled_rows else None,
        "brier": mean(settled_rows, "model_brier"),
        "logloss": mean(settled_rows, "model_logloss"),
        "player_count_mae": mean(
            [
                {"value": value}
                for row in settled_rows
                for value in (row.get("player1_abs_error"), row.get("player2_abs_error"))
            ],
            "value",
        ),
        **draw_probability_summary(settled_rows),
        "actual_draw_rate_pct": (100.0 * actual_draw / len(settled_rows)) if settled_rows else None,
        "models": models,
        "paired_comparison": paired_comparison(rows),
        "minimum_review_sample": 200,
        "can_claim_profitability": False,
        "temporal_validation": "HISTORICAL_KICKOFF_AND_FIRST_RESULT_TIMESTAMPS_UNAVAILABLE",
        "notes": [
            "Outcome-only validation; no bookmaker prices, ROI, value or CLV.",
            "Parameters remain frozen until a registered review at 200 settled forecasts.",
            "Repeated schedules are quarantined; review samples are counted per model, not pooled across variants.",
            "New registrations are checked against already available local results. Historical rows lack kickoff/first-result-seen timestamps, so strict pre-match causality is not established.",
        ],
    }


def write_report(path: Path, json_path: Path, payload: dict[str, Any]) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    def metric(name: str, digits: int = 3) -> str:
        value = payload.get(name)
        return "-" if value is None else f"{float(value):.{digits}f}"
    lines = [
        "Most Aces 1X2 outcome forecast evidence",
        f"Generated UTC: {payload['generated_at_utc']}",
        f"Status: {payload['status']}",
        (
            f"Rows: {payload['rows_registered']} | settled: {payload['rows_settled']} | "
            f"pending: {payload['rows_pending']} | void: {payload['rows_void']} | quarantined: {payload['rows_quarantined']}"
        ),
        (
            f"Quote quality: ready {payload['rows_quote_ready']} | "
            f"blocked {payload['rows_price_blocked']}"
        ),
        f"Three-way accuracy: {metric('accuracy_pct', 1)}%",
        f"Brier: {metric('brier', 4)} | log loss: {metric('logloss', 4)}",
        f"Player ace-count MAE: {metric('player_count_mae', 3)}",
        (
            f"Tie probability: mean forecast {metric('predicted_draw_rate_pct', 1)}% | "
            f"observed on paired rows {metric('actual_draw_rate_on_probability_rows_pct', 1)}% "
            f"({payload.get('draw_probability_rows', 0)} forecasts); modal tie picks {metric('modal_draw_prediction_rate_pct', 1)}%"
        ),
        "No profitability claim: prices, value, ROI and CLV are unavailable.",
        "Review gate: 200 settled prospective forecasts; no automatic parameter changes.",
    ]
    for model, summary in payload.get("models", {}).items():
        lines.extend([
            "",
            f"Model: {model}",
            (
                f"Rows: {summary['rows_registered']} | settled: {summary['rows_settled']} | "
                f"pending: {summary['rows_pending']} | void: {summary['rows_void']}"
            ),
            (
                "Accuracy: "
                + ("-" if summary["accuracy_pct"] is None else f"{summary['accuracy_pct']:.1f}%")
                + " | Brier: "
                + ("-" if summary["brier"] is None else f"{summary['brier']:.4f}")
                + " | log loss: "
                + ("-" if summary["logloss"] is None else f"{summary['logloss']:.4f}")
            ),
        ])
    paired = payload.get("paired_comparison", {})
    lines.extend([
        "",
        "Direct vs count-derived paired comparison",
        f"Status: {paired.get('status', 'MISSING')}",
        (
            f"Review stage: {paired.get('review_stage', 'BUILDING')} | "
            f"next checkpoint: {paired.get('next_review_at') or 'human review now'}"
        ),
        f"Paired events: {paired.get('paired_events', 0)}",
    ])
    if paired.get("paired_events"):
        lines.append(
            "Direct minus control: "
            f"Brier {paired.get('brier_delta_direct_minus_control'):+.6f} | "
            f"log loss {paired.get('logloss_delta_direct_minus_control'):+.6f}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", default=str(DEFAULT_BOARD))
    parser.add_argument(
        "--additional-board",
        action="append",
        default=[],
        help="Register another model board in the same settlement/report pass.",
    )
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    parser.add_argument("--sackmann-dir", default=str(DEFAULT_SACKMANN))
    parser.add_argument("--oncourt-dir", default=str(DEFAULT_ONCOURT))
    parser.add_argument("--audit-existing-only", action="store_true", help="Quarantine duplicate fixture forecasts and rebuild reports; do not register or settle any forecast.")
    args = parser.parse_args()
    ledger = read_csv(Path(args.ledger))
    if args.audit_existing_only:
        quarantined = audit_duplicate_forecasts(ledger)
        write_csv(Path(args.ledger), ledger)
        payload = report_payload(ledger)
        write_report(Path(args.report), Path(args.json), payload)
        print(f"Most Aces duplicate audit: quarantined={quarantined}, rows={len(ledger)}, settled={payload['rows_settled']}; no registration or settlement performed")
        return 0
    board_rows = read_csv(Path(args.board))
    for additional in args.additional_board:
        board_rows.extend(read_csv(Path(additional)))
    # Never restart a paused research lane by registering yesterday's board.
    # The fresh price capture provides an independently observed future start.
    from tennis_grosvenor import utc
    now = datetime.now(UTC)
    captures = read_csv(PROPS / "inbox" / f"betmgm-most-aces-1x2-{now.date().isoformat()}.csv")
    future = {(r.get("date"), pair_key(r.get("player1"), r.get("player2")), SETTLE.norm_text(r.get("tournament")))
              for r in captures if utc(r.get("match_start_utc")) and utc(r.get("capture_ts"))
              and utc(r["capture_ts"]) <= now < utc(r["match_start_utc"])
              and (now - utc(r["capture_ts"])).total_seconds() <= 1800}
    fresh_boards = [r for r in board_rows
                    if (r.get("date"), pair_key(r.get("player1"), r.get("player2")), SETTLE.norm_text(r.get("tournament"))) in future
                    and utc(r.get("generated_at_utc"))
                    and 0 <= (now - utc(r["generated_at_utc"])).total_seconds() <= 21600]
    result_indexes = (
        SETTLE.load_sackmann_index(Path(args.sackmann_dir)),
        SETTLE.load_oncourt_index(Path(args.oncourt_dir), [signal_row(row) for row in [*ledger, *board_rows]]),
    )
    added = 0 if most_aces_suspended() else register(fresh_boards, ledger, result_indexes)
    settled_now = settle(ledger, Path(args.sackmann_dir), Path(args.oncourt_dir), result_indexes)
    ledger.sort(key=lambda row: (row.get("date", ""), row.get("forecast_id", "")))
    write_csv(Path(args.ledger), ledger)
    payload = report_payload(ledger)
    if most_aces_suspended():
        payload['status'] = 'SUSPENDED_NO_PRICES'
        payload['new_forecasts_enabled'] = False
    write_report(Path(args.report), Path(args.json), payload)
    print(
        "Most Aces forecasts: "
        f"added={added}, settled={settled_now}, rows={len(ledger)}, "
        f"status={payload['status']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
