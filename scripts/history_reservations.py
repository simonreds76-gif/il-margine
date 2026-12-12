"""Read dispatch metadata without provider credentials. No archive or API writes."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

from prop_history_budget import CROSSCHECK_DAY


def select(data, current_id):
    rows = data["workflow_runs"]
    if len(rows) != data["total_count"]:
        raise ValueError("Incomplete reservation list")
    current = next((r["run_started_at"] for r in rows if r["id"] == current_id), None)
    if current_id and not current:
        raise ValueError("Dispatch not visible")
    return {"earlier": [r["run_started_at"] for r in rows
                        if r["id"] != current_id and r["status"] == "completed"],
            "current": current}


def main():
    if datetime.now(timezone.utc).date().isoformat() != CROSSCHECK_DAY:
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    response = requests.get(
        f"https://api.github.com/repos/{repo}/actions/workflows/history-crosscheck.yml/runs",
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"]},
        params={"branch": "main", "event": "workflow_dispatch", "created": CROSSCHECK_DAY, "per_page": 100},
        timeout=15, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError("Cannot read reservations")
    current = int(os.environ["GITHUB_RUN_ID"]) if os.environ.get("CROSSCHECK") == "true" else None
    data = select(response.json(), current)
    Path(os.environ["HISTORY_RESERVATIONS"]).write_text(json.dumps(data), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Shared budget unavailable") from None
