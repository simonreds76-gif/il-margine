#!/usr/bin/env python3
"""Close out the retired count models: follow and settle what they already registered, add nothing.

Team Shots v4, Corners v3 and Opponent Shots were replaced on 7 Dec 2026 by Shots Fable 5.2 and Corners
Fable 5.2. Their saved records stay as they are. This run only observes closing prices and settles the
selections still open, using the same commands the daily runner used, without any step that scores a
board or registers a selection. It stops by itself once nothing recent is left open.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
FORM = ROOT / "data" / "football-form"
SHOTS_LEDGER, CORNERS_LEDGER = FORM / "team-shots-v4-shadow-clv.csv", FORM / "corners-v3-shadow-clv.csv"
STUCK_AFTER_DAYS = 10
_CORNERS_MONITOR = (
    str(SCRIPTS / "corners-v0-clv-monitor.py"),
    "--picks", str(FORM / "corners-v3-shadow-signals.csv"),
    "--output", str(CORNERS_LEDGER),
    "--report", str(FORM / "corners-v3-shadow-clv.md"),
    "--allowed-config", str(FORM / "corners-v3-shadow-config.json"),
)
STEPS = [
    (
        str(SCRIPTS / "team-shots-v1-clv-monitor.py"),
        "--picks", str(FORM / "team-shots-v4-shadow-signals.csv"),
        "--output", str(SHOTS_LEDGER),
        "--report", str(FORM / "team-shots-v4-shadow-clv.md"),
        "--allowed-config", str(FORM / "team-shots-v4-shadow-config.json"),
    ),
    _CORNERS_MONITOR,
    (
        str(SCRIPTS / "settle-football-research-lanes.py"),
        "--team-shots", str(SHOTS_LEDGER),
        "--corners", str(CORNERS_LEDGER),
        "--team-audit", str(FORM / "team-shots-v4-settlement-audit.json"),
        "--corners-audit", str(FORM / "corners-v3-settlement-audit.json"),
        "--team-model", "team-shots-v4-shadow",
        "--corners-model", "corners-v3-shadow",
    ),
    (*_CORNERS_MONITOR, "--report-only"),
]


def _moment(text):
    try:
        stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def still_due(rows, now) -> bool:
    """True while a selection is unsettled and its match is still to come or was played in the last few days."""
    for row in rows:
        if str(row.get("result") or "").strip().lower() not in ("", "pending"):
            continue
        kickoff = _moment(row.get("kickoff_utc"))
        if kickoff and kickoff > now - timedelta(days=STUCK_AFTER_DAYS):
            return True
    return False


def _opponent():
    spec = importlib.util.spec_from_file_location("retired_opponent_shadow", SCRIPTS / "team-shots-opponent-shadow.py")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def close_out_opponent(ledger, odds, config, track):
    """The Opponent record after following closing prices and settling; never a new row."""
    return track(ledger, odds, config)[0]


def main() -> int:
    now = datetime.now(timezone.utc)
    opponent = _opponent()
    read = opponent.PUB.load_csv
    if still_due(read(SHOTS_LEDGER), now) or still_due(read(CORNERS_LEDGER), now):
        for step in STEPS:
            print(">", " ".join(Path(part).name if part.endswith(".py") else part.replace(str(ROOT) + "/", "") for part in step))
            subprocess.run([sys.executable, *step], cwd=ROOT, check=True)
    elif any(str(row.get("result") or "").strip().lower() in ("", "pending")
             for path in (SHOTS_LEDGER, CORNERS_LEDGER) for row in read(path)):
        # Old tickets can still resolve when verified evidence arrives.
        # Skip closing-price updates outside the recent window.
        for step in STEPS[2:]:
            subprocess.run([sys.executable, *step], cwd=ROOT, check=True)
    else:
        print("Team Shots v4 and Corners v3: nothing left open.")
    ledger = read(opponent.LEDGER)
    if still_due(ledger, now):
        config = json.loads(opponent.CONFIG.read_text(encoding="utf8"))
        ledger = close_out_opponent(ledger, read(opponent.PUB.DEFAULT_TEAM_ODDS), config, opponent.track)
        opponent.SETTLE.write_csv(opponent.LEDGER, ledger, extras=opponent.V.FIELDS)
    else:
        print("Opponent Shots: nothing recent left open.")
    for name, path in (("Team Shots v4", SHOTS_LEDGER), ("Corners v3", CORNERS_LEDGER), ("Opponent Shots", opponent.LEDGER)):
        rows = read(path)
        open_rows = sum(str(row.get("result") or "").strip().lower() in ("", "pending") for row in rows)
        print(f"{name} (retired): {len(rows)} selections, {open_rows} still open")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
