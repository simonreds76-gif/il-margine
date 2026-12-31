#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "goalscorer"
STATUS_FILE = DATA_DIR / "goalscorer-live-status.json"
SCHEDULE_STATE_FILE = DATA_DIR / "goalscorer-live-schedule-state.json"
MATCH_STATUS_FILE = DATA_DIR / "goalscorer-match-status.json"

LEAGUES = ["serie-a", "epl", "la-liga", "bundesliga", "ligue-1"]
FAILURE_COOLDOWN_MINUTES = 60
FAILURE_THRESHOLD = 3
DETAIL_CADENCE_HOT_MINUTES = 60
CLV_CADENCE_MINUTES = 360
BOARD_PRICE_CADENCE_MINUTES = 55
# Paddy Power and Ladbrokes scorer odds come from a free key with 100 calls a day from 5 January 2027.
# They stay valid for 36 hours (fair_odds_board.PRICE_HOLD): the 06:45 refresh reads them, this job reads
# them once from 15:00 UTC, and the pipeline reads them again by itself when official teams come out.
SCORER_ODDS_HOUR_UTC = 15
ASSIST_BOARD = ROOT / "data" / "assist-value" / "assist-value-shadow-board.csv"


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def iso_age_minutes(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - parsed).total_seconds() / 60.0


def current_season_label(today: date | None = None) -> str:
    today = today or datetime.now(timezone.utc).date()
    start_year = today.year if today.month >= 7 else today.year - 1
    return f"{start_year}-{start_year + 1}"


def csv_has_data_rows(path: Path) -> bool:
    if not path.exists():
        return False
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        next(handle, None)
        return any(line.strip() for line in handle)


def preferred_player_log(league: str, *, today: date | None = None) -> Path:
    current = DATA_DIR / f"{league}-player-match-logs-{current_season_label(today)}.csv"
    if csv_has_data_rows(current):
        return current
    candidates = sorted(DATA_DIR.glob(f"{league}-player-match-logs-*.csv"), reverse=True)
    return next((path for path in candidates if csv_has_data_rows(path)), current)


def run_cmd(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=ROOT,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def child_failure(stage: str, result: subprocess.CompletedProcess[str]) -> str:
    # Reports can be visible outside the team. Use only the planner's safe
    # diagnostic or the class of the exception, never arbitrary child output.
    # A failed pipeline step adds the name of its script (public in this
    # repository) so an intermittent failure can be traced to one step.
    detail = "no diagnostic returned"
    step = ""
    for line in reversed((result.stderr or "").splitlines()):
        line = line.strip()
        if re.fullmatch(r"calendar [0-9]{8} failed \([A-Za-z_0-9]{1,50}, attempt [123]\)", line):
            detail = line
            break
        exception = re.match(r"^(?:[A-Za-z_][A-Za-z_0-9]{0,40}\.){0,6}([A-Za-z]{1,45}(?:Error|Exception|Timeout)|Pending|Conflict):", line)
        if not exception:
            continue
        if exception.group(1) in ("Pending", "Conflict"):
            # The shared feed's own holds carry fixed, plain reasons. Anything else stays unreported.
            reason = line.split(":", 1)[1].strip()
            plain = f" ({reason})" if re.fullmatch(r"[A-Za-z0-9 ,;.'-]{1,90}", reason) else ""
            detail = f"{exception.group(1)}{plain} in {step}" if step else f"{exception.group(1)}{plain}"
            break
        if exception.group(1) == "CalledProcessError" and not step:
            script = re.search(r"[/\\]scripts[/\\]([A-Za-z0-9_-]{1,60}\.py)'", line)
            if script:
                step = script.group(1)
                detail = f"{step} stopped without an error class"
                continue
        detail = f"{exception.group(1)} in {step}" if step else exception.group(1)
        break
    message = f"{stage} failed (exit {result.returncode}): {detail}"
    print(message, file=sys.stderr, flush=True)
    return message


def refresh_assist_from_confirmed_lineups() -> list[str]:
    """Reprice captured Assist rows after lineup refresh without another API call."""
    if os.environ.get("ASSIST_VALUE_SHADOW_ENABLED", "0").strip() != "1":
        return []
    if not ASSIST_BOARD.exists():
        return ["Assist confirmed-lineup refresh skipped: no captured Assist board exists."]
    model_proc = run_cmd([sys.executable, str(ROOT / "scripts" / "build-assist-value-model.py")])
    if model_proc.returncode != 0:
        return [f"Assist confirmed-lineup model refresh failed ({model_proc.returncode})."]
    tracker_proc = run_cmd([sys.executable, str(ROOT / "scripts" / "assist-value-prospective-tracker.py")])
    if tracker_proc.returncode != 0:
        return [f"Assist prospective registration failed ({tracker_proc.returncode})."]
    return []


def build_default_state(previous: dict[str, Any] | None) -> dict[str, Any]:
    previous_leagues = previous.get("leagues", {}) if isinstance(previous, dict) else {}
    leagues: dict[str, Any] = {}
    for league in LEAGUES:
        existing = previous_leagues.get(league, {}) if isinstance(previous_leagues, dict) else {}
        leagues[league] = {
            "last_successful_run_at": str(existing.get("last_successful_run_at") or ""),
            "last_price_run_at": str(existing.get("last_price_run_at") or ""),
            "last_odds_read_at": str(existing.get("last_odds_read_at") or ""),
            "last_detail_run_at": str(existing.get("last_detail_run_at") or ""),
            "last_failure_at": str(existing.get("last_failure_at") or ""),
            "consecutive_failures": int(existing.get("consecutive_failures") or 0),
            "last_tier": str(existing.get("last_tier") or ""),
            "last_decision": str(existing.get("last_decision") or ""),
            "last_message": str(existing.get("last_message") or ""),
            "next_kickoff_utc": str(existing.get("next_kickoff_utc") or ""),
        }
    return leagues


def board_price_refresh_due(plan_entry: dict[str, Any], *, lineup_only: bool, price_age: float | None) -> bool:
    """Refresh an otherwise idle league only on the existing full-price tick."""
    return (not lineup_only and int(plan_entry.get("upcoming_fixture_count") or 0) > 0
            and (price_age is None or price_age >= BOARD_PRICE_CADENCE_MINUTES))


def scorer_odds_due(last_read_at: str, now: datetime, *, lineup_only: bool, force: bool = False) -> bool:
    if lineup_only:
        return False
    if force:
        return True
    return now.hour >= SCORER_ODDS_HOUR_UTC and str(last_read_at or "")[:10] != now.date().isoformat()


def write_status(
    *,
    state: str,
    run_started_at: str,
    last_successful_finished_at: str | None,
    current_league: str,
    warnings: list[str],
    message: str,
    exit_code: int = 0,
) -> None:
    payload = {
        "state": state,
        "updated_at": now_utc_iso(),
        "last_started_at": run_started_at,
        "last_finished_at": None if state == "running" else now_utc_iso(),
        "last_successful_finished_at": last_successful_finished_at,
        "current_league": current_league,
        "bookmaker": "Bet365",
        "leagues": LEAGUES,
        "warnings": warnings,
        "message": message,
        "last_exit_code": exit_code,
    }
    write_json(STATUS_FILE, payload)


def main() -> int:
    run_started_at = now_utc_iso()
    lineup_only = os.environ.get("GOALSCORER_LINEUP_ONLY", "0").strip() == "1"
    force_refresh = os.environ.get("GOALSCORER_FORCE_REFRESH", "0").strip() == "1"
    warnings: list[str] = []
    current_league = ""
    previous_status = read_json(STATUS_FILE) or {}
    last_successful_finished_at = str(previous_status.get("last_successful_finished_at") or "") or None
    previous_schedule = read_json(SCHEDULE_STATE_FILE) or {}
    state = build_default_state(previous_schedule)
    last_clv_run_at = str(previous_schedule.get("last_clv_run_at") or "")

    write_status(
        state="running",
        run_started_at=run_started_at,
        last_successful_finished_at=last_successful_finished_at,
        current_league=current_league,
        warnings=warnings,
        message="Goalscorer live poll started",
    )

    plan_args = [
        sys.executable,
        str(ROOT / "scripts" / "goalscorer-live-schedule.py"),
        "--leagues", ",".join(LEAGUES),
        "--json",
    ]
    if force_refresh or not lineup_only:
        plan_args.extend(["--include-distant-fixtures", "--include-confirmed", "--lookahead-hours", "96"])
    plan_proc = run_cmd(plan_args)
    if plan_proc.returncode != 0:
        warnings.append(child_failure("Goalscorer fixture schedule", plan_proc))
        write_status(
            state="failed",
            run_started_at=run_started_at,
            last_successful_finished_at=last_successful_finished_at,
            current_league="schedule",
            warnings=warnings,
            message=warnings[-1],
            exit_code=plan_proc.returncode,
        )
        return plan_proc.returncode or 1

    plan = json.loads(plan_proc.stdout or "{}")
    write_json(
        MATCH_STATUS_FILE,
        {
            "generated_at": str(plan.get("generated_at") or now_utc_iso()),
            "completed_fixtures": plan.get("completed_fixtures", []),
        },
    )
    plan_lookup = {str(item.get("league")): item for item in plan.get("leagues", [])}
    ran_count = 0
    close_run_count = 0
    failed_count = 0

    for league in LEAGUES:
        current_league = league
        entry = state[league]
        plan_entry = plan_lookup.get(league, {})
        tier = str(plan_entry.get("tier") or "off")
        cadence_minutes = int(plan_entry.get("cadence_minutes") or 0)
        active_fixture_count = int(plan_entry.get("active_fixture_count") or 0)
        if force_refresh and tier == "off":
            distant_count = int(plan_entry.get("distant_count") or 0)
            if distant_count > 0:
                tier = "distant"
                cadence_minutes = 1
                active_fixture_count = distant_count
        if tier == "off" and board_price_refresh_due(
            plan_entry, lineup_only=lineup_only, price_age=iso_age_minutes(entry.get("last_price_run_at"))
        ):
            tier = "board"
            cadence_minutes = BOARD_PRICE_CADENCE_MINUTES
            active_fixture_count = int(plan_entry["upcoming_fixture_count"])
        next_kickoff_utc = str(plan_entry.get("next_kickoff_utc") or "")

        last_success_age = iso_age_minutes(entry.get("last_successful_run_at"))
        last_detail_age = iso_age_minutes(entry.get("last_detail_run_at"))
        last_failure_age = iso_age_minutes(entry.get("last_failure_at"))
        consecutive_failures = int(entry.get("consecutive_failures") or 0)

        if tier == "off" or cadence_minutes <= 0 or active_fixture_count <= 0:
            entry.update({
                "last_tier": tier,
                "last_decision": "off",
                "last_message": f"Skip {league}: no upcoming fixtures inside schedule window.",
                "next_kickoff_utc": next_kickoff_utc,
            })
            continue

        if consecutive_failures >= FAILURE_THRESHOLD and last_failure_age is not None and last_failure_age < FAILURE_COOLDOWN_MINUTES:
            entry.update({
                "last_tier": tier,
                "last_decision": "cooldown",
                "last_message": f"Skip {league}: cooldown active after failures.",
                "next_kickoff_utc": next_kickoff_utc,
            })
            continue

        cadence_age = iso_age_minutes(entry.get("last_price_run_at")) if tier == "board" else last_success_age
        if not force_refresh and cadence_age is not None and cadence_age < cadence_minutes:
            entry.update({
                "last_tier": tier,
                "last_decision": "waiting",
                "last_message": f"Skip {league}: cadence {cadence_minutes}m not due yet.",
                "next_kickoff_utc": next_kickoff_utc,
            })
            continue

        required_log = preferred_player_log(league)
        if not csv_has_data_rows(required_log):
            entry.update({
                "last_tier": tier,
                "last_decision": "missing-data",
                "last_message": f"Skip {league}: player log missing.",
                "next_kickoff_utc": next_kickoff_utc,
            })
            continue

        write_status(
            state="running",
            run_started_at=run_started_at,
            last_successful_finished_at=last_successful_finished_at,
            current_league=league,
            warnings=warnings,
            message=f"Running {league} ({tier} tier)",
        )

        live_args = [
            sys.executable,
            str(ROOT / "scripts" / "run-goalscorer-pipeline.py"),
            "--league", league,
            "--live-only",
            "--fetch-lineups",
            "--lineup-days-ahead", "3",
            "--bookmaker", "Bet365",
            "--track-shadow",
        ]
        odds_due = scorer_odds_due(entry.get("last_odds_read_at", ""), datetime.now(timezone.utc),
                                   lineup_only=lineup_only, force=force_refresh)
        if odds_due:
            live_args.extend([
                "--fetch-odds-api",
                "--odds-api-bookmakers", "Bet365",
                "--odds-api-days-ahead", "3",
                "--odds-api-max-http-requests", "3",
            ])
        supabase_available = bool(
            (os.environ.get("NEXT_PUBLIC_SUPABASE_URL") or os.environ.get("SUPABASE_URL"))
            and (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY"))
        )
        # Persist only the dedicated close tier. Lineup/grace refreshes still
        # build the page locally but must not multiply database snapshots.
        if tier == "close" and not lineup_only and supabase_available:
            live_args.append("--supabase")
        elif tier == "close" and not lineup_only:
            warnings.append("Goalscorer close capture is local-only: Supabase credentials are missing.")
        live_proc = run_cmd(live_args)
        if live_proc.returncode != 0:
            failed_count += 1
            entry.update({
                "last_tier": tier,
                "last_decision": "failed",
                "last_message": child_failure(f"Goalscorer lineup/price pipeline for {league}", live_proc),
                "next_kickoff_utc": next_kickoff_utc,
                "consecutive_failures": consecutive_failures + 1,
                "last_failure_at": now_utc_iso(),
            })
            warnings.append(entry["last_message"])
            continue

        ran_count += 1
        if tier == "close" and not lineup_only:
            close_run_count += 1
        successful_run_at = now_utc_iso()
        detail_run_at = ""
        run_detail_tasks = False
        if tier not in {"lineup", "grace", "close", "board"}:
            run_detail_tasks = not (last_detail_age is not None and last_detail_age < DETAIL_CADENCE_HOT_MINUTES)

        if run_detail_tasks:
            # The workflow captures penalty evidence once for all leagues before pricing.
            baseline_proc = run_cmd([sys.executable, str(ROOT / "scripts" / "build-penalty-baseline-evidence.py"), "--league", league])
            if baseline_proc.returncode != 0:
                warnings.append(f"penalty baseline evidence failed for {league} ({baseline_proc.returncode})")
            if baseline_proc.returncode == 0:
                detail_run_at = successful_run_at

        entry.update({
            "last_tier": tier,
            "last_decision": "ran",
            "last_message": f"Ran {league} in {tier} tier (cadence {cadence_minutes}m, fixtures {active_fixture_count}).",
            "next_kickoff_utc": next_kickoff_utc,
            "consecutive_failures": 0,
            "last_failure_at": "",
            "last_successful_run_at": successful_run_at,
            "last_price_run_at": successful_run_at if not lineup_only else entry.get("last_price_run_at", ""),
            "last_odds_read_at": successful_run_at if odds_due else entry.get("last_odds_read_at", ""),
            "last_detail_run_at": detail_run_at or entry.get("last_detail_run_at", ""),
        })

    schedule_payload = {
        "updated_at": now_utc_iso(),
        "reason": "cycle",
        "last_clv_run_at": last_clv_run_at,
        "leagues": state,
    }

    if ran_count > 0:
        warnings.extend(refresh_assist_from_confirmed_lineups())
        clv_age = iso_age_minutes(last_clv_run_at)
        clv_due = close_run_count > 0 and (clv_age is None or clv_age >= CLV_CADENCE_MINUTES)
        if clv_due:
            clv_args = [sys.executable, str(ROOT / "scripts" / "goalscorer-clv-monitor.py")]
            if supabase_available:
                clv_args.append("--supabase")
            clv_proc = run_cmd(clv_args)
            if clv_proc.returncode != 0:
                warnings.append(f"goalscorer CLV monitor failed ({clv_proc.returncode})")
            else:
                last_clv_run_at = now_utc_iso()
                schedule_payload["last_clv_run_at"] = last_clv_run_at

        write_json(SCHEDULE_STATE_FILE, schedule_payload)

        snapshot_args = [sys.executable, str(ROOT / "scripts" / "goalscorer-live-snapshot.py")]
        supabase_upload_enabled = os.environ.get("ENABLE_SUPABASE_SNAPSHOT_UPLOADS", "0").strip() == "1"
        if (
            supabase_upload_enabled
            and close_run_count > 0
            and os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
            and os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
        ):
            snapshot_args.append("--supabase")
        snapshot_proc = run_cmd(snapshot_args)
        if snapshot_proc.returncode != 0:
            warnings.append(f"goalscorer live snapshot upload failed ({snapshot_proc.returncode})")
        last_successful_finished_at = now_utc_iso()
        final_state = "warning" if warnings else "idle"
        final_message = (
            f"Goalscorer live poll finished with warnings ({ran_count} ran, {failed_count} failed)."
            if warnings else
            f"Goalscorer live poll finished ({ran_count} league(s) ran)."
        )
        write_status(
            state=final_state,
            run_started_at=run_started_at,
            last_successful_finished_at=last_successful_finished_at,
            current_league="",
            warnings=warnings,
            message=final_message,
        )
        return 0

    write_json(SCHEDULE_STATE_FILE, schedule_payload)

    if failed_count > 0:
        write_status(
            state="failed",
            run_started_at=run_started_at,
            last_successful_finished_at=last_successful_finished_at,
            current_league="",
            warnings=warnings,
            message=f"Goalscorer live poll failed ({failed_count} league(s) failed, none completed).",
            exit_code=1,
        )
        return 1

    last_successful_finished_at = now_utc_iso()
    write_status(
        state="skipped",
        run_started_at=run_started_at,
        last_successful_finished_at=last_successful_finished_at,
        current_league="",
        warnings=warnings,
        message="Goalscorer live poll skipped: no leagues due in current cadence window.",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
