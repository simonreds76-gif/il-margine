#!/usr/bin/env python3
"""Send the current local tennis signals to the private ops Telegram chat.

OnCourt and the model run locally. This script renders their current CSV
outputs, then dispatches a small GitHub Actions relay so Telegram credentials
remain in GitHub Secrets rather than being copied onto the Windows laptop.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from player_name_matching import fold_name_text


ROOT = Path(__file__).resolve().parent.parent
BACKTEST = ROOT / "data" / "backtest"
DEFAULT_REPORT = BACKTEST / "tennis-daily-signal-digest.txt"
DEFAULT_STATE = BACKTEST / "tennis-daily-signal-digest-state.json"
DEFAULT_READY_STATE = BACKTEST / "tennis-signal-generation-status.json"
DEFAULT_REPOSITORY = "simonreds76-gif/il-margine"
DEFAULT_WORKFLOW = "tennis-daily-signal-digest.yml"
DEFAULT_REF = "golden-with-speed-insights"
TELEGRAM_LIMIT = 3900

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tennis_alert_performance import attach_performance, retain_dispatch


@dataclass
class Signal:
    section: str
    priority: int
    labels: list[str]
    match: str
    selection: str
    edge_pct: float | None
    time_utc: str = ""
    key: tuple[str, ...] = field(default_factory=tuple)
    performance_text: str = ""
    performance_source: dict[str, str] = field(default_factory=dict)
    scheduled_start_utc: str = ""
    captured_at: str = ""


def norm(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


def collect_signals(target_date: str, comparison_date: str | None = None) -> tuple[list[Signal], list[str]]:
    """Nothing to send since 30 Dec 2026: every model that fed this message stopped (Simone, after Fable's review).

    Strict and service breaks still record, silently. The delivery below stays for a later model.
    """
    return [], []


def collect_upcoming_signals(target_date: str, days_ahead: int = 3, *, now: datetime | None = None) -> tuple[list[Signal], list[str]]:
    """Read the current snapshot across event dates, including overnight Asia fixtures."""
    now = now or datetime.now(UTC)
    merged = {}
    empty = None
    for offset in range(days_ahead + 1):
        event_date = (date.fromisoformat(target_date) + timedelta(days=offset)).isoformat()
        signals, absent = collect_signals(event_date, comparison_date=target_date)
        empty = set(absent) if empty is None else empty.intersection(absent)
        for signal in signals:
            if signal.priority >= 40:
                try:
                    captured = datetime.fromisoformat(signal.captured_at.replace('Z', '+00:00'))
                    age = (now - captured).total_seconds()
                    if captured.tzinfo is None or age < -300 or age > 6 * 3600:
                        continue
                except (ValueError, TypeError):
                    continue
            if signal.scheduled_start_utc:
                try:
                    start = datetime.fromisoformat(signal.scheduled_start_utc.replace('Z', '+00:00'))
                    if start.tzinfo is None or start <= now:
                        continue
                except ValueError:
                    continue
            merged[signal_id(signal)] = signal
    return sorted(merged.values(), key=lambda signal: (signal.priority, signal.key[0], signal.match)), sorted(empty or [])


def retained_signal_ids(state, target_date, signals):
    previous = state.get("signal_ids", [])
    return sorted(set(previous) | {signal_id(signal) for signal in signals})


def scope_digest(signals, empty_lanes, props_pending=False):
    if not props_pending:
        return signals, empty_lanes
    return [signal for signal in signals if signal.priority < 40], []


def render_messages(
    target_date: str,
    signals: list[Signal],
    empty_lanes: list[str],
    *,
    update_only: bool = False,
    props_pending: bool = False,
    days_ahead: int = 0,
) -> list[str]:
    signals, empty_lanes = scope_digest(signals, empty_lanes, props_pending)
    display_date = date.fromisoformat(target_date).strftime("%a %d %b").upper()
    title = "IL MARGINE TENNIS SIGNAL UPDATE" if update_only else "IL MARGINE TENNIS SIGNALS"
    header = f"{title} - {display_date}\nGenerated from the latest completed odds refresh."
    from tennis_input_health import load_status, text as health_text
    header += "\n" + health_text(load_status(ROOT))
    if days_ahead:
        end = (date.fromisoformat(target_date) + timedelta(days=days_ahead)).strftime("%a %d %b").upper()
        header += f"\nUpcoming fixtures through {end}; fixture dates below are UTC."
    if update_only:
        header += "\nOnly selections not included in the earlier alert are shown."
    if props_pending:
        header += "\nMatch winner and handicap checks complete. Aces and double faults are still refreshing; any new qualifying selections follow separately."
    blocks: list[str] = []
    current_section = ""
    for signal in signals:
        if signal.section != current_section:
            current_section = signal.section
            blocks.append(f"\n{current_section}")
        label = "/".join(signal.labels)
        fixture = signal.key[0] if signal.key else target_date
        detail = f"\n{signal.performance_text}" if signal.performance_text else ""
        blocks.append(f"[{label}] {signal.match} | {fixture}\n{signal.selection}{detail}")
    if not signals and props_pending:
        blocks.append("\nNo qualifying match winner or handicap selections in this pass.")
    elif not signals:
        blocks.append("\nNo qualifying signals in this fixture window." if days_ahead else "\nNo qualifying signals today.")
    if empty_lanes:
        blocks.append("\nNo signals: " + ", ".join(empty_lanes))
    blocks.append("\nStatus guide: paper records, evidence only, not bets.")

    messages: list[str] = []
    current = header
    for block in blocks:
        candidate = current + "\n" + block
        if len(candidate) <= TELEGRAM_LIMIT:
            current = candidate
            continue
        messages.append(current)
        current = f"{title} - {display_date} (continued)\n{block}"
    messages.append(current)
    return messages


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_state(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def signal_generation_is_ready(path: Path, target_date: str) -> bool:
    state = load_state(path)
    return state.get("date") == target_date and state.get("status") == "ok"


def signal_id(signal: Signal) -> str:
    return "|".join(signal.key)


def comparison_id(value: str) -> str:
    """Match old/new spellings while preserving the saved alert ID format."""
    parts = fold_name_text(value).lower().split("|")
    if len(parts) >= 5:
        parts[1:3] = sorted(parts[1:3])
    return "|".join(parts)


def comparison_key(signal: Signal) -> tuple[str, ...]:
    return tuple(comparison_id(signal_id(signal)).split("|"))


def new_signals_since_state(
    signals: list[Signal], state: dict[str, object], target_date: str
) -> list[Signal]:
    previous = state.get("signal_ids")
    if not isinstance(previous, list):
        # A legacy state cannot prove which individual selections were sent.
        return signals
    previous_ids = {comparison_id(str(value)) for value in previous + list(state.get("pending_signal_ids") or [])}
    return [signal for signal in signals if comparison_id(signal_id(signal)) not in previous_ids]


def github_token() -> str:
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        token = os.environ.get(name, "").strip()
        if token:
            return token

    errors: list[str] = []
    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        token = result.stdout.strip()
        if result.returncode == 0 and token:
            return token
        errors.append(f"gh auth token exit {result.returncode}")
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        errors.append(f"gh auth token: {type(exc).__name__}")

    try:
        result = subprocess.run(
            ["git", "credential-manager", "get"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        fields: dict[str, str] = {}
        for line in result.stdout.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                fields[key.strip()] = value.strip()
        token = fields.get("password", "")
        if result.returncode == 0 and token:
            return token
        errors.append(f"credential-manager exit {result.returncode}")
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        errors.append(f"credential-manager: {type(exc).__name__}")

    raise RuntimeError("GitHub authentication unavailable (" + "; ".join(errors) + ")")


def dispatch(messages: list[str], *, repository: str, workflow: str, ref: str) -> None:
    from tennis_digest_relay import confirmed_dispatch
    encoded = base64.b64encode(json.dumps(messages, ensure_ascii=False).encode("utf-8")).decode("ascii")
    receipt = confirmed_dispatch(messages, root=ROOT, repository=repository,
                                 workflow=workflow, ref=ref, encoded=encoded)
    print(f"Telegram delivery verified by GitHub run {receipt['run_id']}.")


def digest_main() -> int:
    parser = argparse.ArgumentParser(description="Send today's local tennis signal digest to Telegram")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--days-ahead", type=int, choices=range(0, 8), default=3)
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--state", default=str(DEFAULT_STATE))
    parser.add_argument("--receipt", type=Path, help="Write this pass's check/delivery receipt, including zero new selections")
    parser.add_argument("--ready-state", default=str(DEFAULT_READY_STATE))
    parser.add_argument("--repository", default=os.environ.get("TENNIS_DIGEST_GITHUB_REPOSITORY", DEFAULT_REPOSITORY))
    parser.add_argument("--workflow", default=DEFAULT_WORKFLOW)
    parser.add_argument("--ref", default=os.environ.get("TENNIS_DIGEST_GITHUB_REF", DEFAULT_REF))
    parser.add_argument("--require-ready", action="store_true")
    parser.add_argument("--props-pending", action="store_true", help="Scope the early alert to match markets while props refresh separately.")
    parser.add_argument("--print-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--new-only",
        action="store_true",
        help="For a second same-day pass, send only selections absent from the earlier alert.",
    )
    args = parser.parse_args()

    try:
        date.fromisoformat(args.date)
    except ValueError as exc:
        raise SystemExit(f"Invalid --date: {args.date}") from exc

    if args.require_ready and not signal_generation_is_ready(Path(args.ready_state), args.date):
        print(f"Telegram digest skipped: signal generation is not ready for {args.date}.")
        return 0

    signals, empty_lanes = collect_upcoming_signals(args.date, args.days_ahead)
    from tennis_bookmaker_check import preflight
    signals, price_check = preflight(signals, ROOT, args.date)
    if price_check['held']:
        print(f"Bookmaker preflight: {price_check['held']} props alerts held; see tennis-bookmaker-preflight.json")
    attach_performance(signals, ROOT)
    signals, empty_lanes = scope_digest(signals, empty_lanes, args.props_pending)
    messages = render_messages(args.date, signals, empty_lanes, props_pending=args.props_pending, days_ahead=args.days_ahead)
    rendered = "\n\n--- MESSAGE BREAK ---\n\n".join(messages) + "\n"
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(rendered, encoding="utf-8")
    print(rendered, end="")

    digest_hash = hashlib.sha256(json.dumps(messages, ensure_ascii=False).encode("utf-8")).hexdigest()
    state_path = Path(args.state)
    state = load_state(state_path)
    if args.print_only:
        print(f"Digest preview only: {len(signals)} unique signals in {len(messages)} message(s)")
        return 0
    checked_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    if state.get("pending_signal_ids"):
        from tennis_digest_relay import confirm, save
        delivery_hash = state.get("pending_delivery_hash")
        receipt_path = ROOT / "data/backtest/tennis-telegram-outbox" / (str(delivery_hash) + ".json")
        receipt = load_state(receipt_path)
        if not receipt or not confirm(receipt, args.repository, args.workflow):
            raise RuntimeError("Previous Telegram delivery is unresolved; no automatic duplicate dispatch.")
        save(receipt_path, receipt)
        state["signal_ids"] = sorted(set(state.get("signal_ids", []) + state.pop("pending_signal_ids")))
        state.pop("pending_delivery_hash", None)
        state.pop("pending_since", None)
        atomic_json(state_path, state)
    dispatch_signals = signals if args.force else new_signals_since_state(signals, state, args.date)
    next_state = {**state, "date": args.date, "digest_hash": digest_hash,
                  "signal_ids": retained_signal_ids(state, args.date, []),
                  "checked_at": checked_at, "updated_at": checked_at,
                  "last_dispatched_count": 0}
    if not dispatch_signals:
        atomic_json(state_path, next_state)
        if args.receipt:
            atomic_json(args.receipt, {"checked_at": checked_at, "dispatched_count": 0,
                                      "status": "checked_no_new"})
        print("Telegram digest has no new selections; dispatch skipped.")
        return 0
    dispatch_messages = render_messages(args.date, dispatch_signals, [], props_pending=args.props_pending,
                                       update_only=True, days_ahead=args.days_ahead)
    # Persist the attempt before sending. If acknowledgement is lost, fail
    # visibly and require reconciliation rather than automatically double-send.
    atomic_json(state_path, {**next_state, "pending_signal_ids": [signal_id(s) for s in dispatch_signals],
                            "pending_since": checked_at, "pending_delivery_hash": hashlib.sha256(json.dumps(dispatch_messages, ensure_ascii=False).encode()).hexdigest()})
    dispatch(dispatch_messages, repository=args.repository, workflow=args.workflow, ref=args.ref)
    dispatched_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    atomic_json(state_path, {**next_state, "signal_ids": retained_signal_ids(state, args.date, dispatch_signals),
                            "dispatched_at": dispatched_at, "last_dispatched_count": len(dispatch_signals)})
    if args.receipt:
        atomic_json(args.receipt, {"checked_at": checked_at, "dispatched_at": dispatched_at,
                                  "dispatched_count": len(dispatch_signals), "status": "delivered"})
    try:
        retain_dispatch(dispatch_signals, ROOT, dispatch_messages)
    except (OSError, ValueError) as exc:
        print(f"ERROR: relay accepted but alert record could not be saved: {exc}", file=sys.stderr)
        return 1
    print(
        f"Telegram delivery verified: {len(dispatch_signals)} new unique signals "
        f"in {len(dispatch_messages)} message(s)"
    )
    return 0


def main() -> int:
    # Protect read/check/reserve/send as one operation even when a caller is
    # started outside the scheduled parent mutex. Never delete this lock file.
    state_parser = argparse.ArgumentParser(add_help=False)
    state_parser.add_argument("--state", default=str(DEFAULT_STATE))
    known, _ = state_parser.parse_known_args()
    path = Path(known.state + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + 60
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Another tennis digest is still checking/sending; no duplicate dispatch attempted")
                time.sleep(0.2)
        try:
            return digest_main()
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


if __name__ == "__main__":
    raise SystemExit(main())

