"""Keep the scheduled and fallback Matchday checks to one automatic run per day."""
from datetime import datetime, time, timezone
import os
from pathlib import Path

from ops_alert_gate import github_reader, same_repository_main

WORKFLOW = "matchday-coach-and-thumbnails.yml"
LEGACY_TITLE = "Matchday coach and thumbnail review"
SCHEDULE_TIME = time(10, 12)
FALLBACK_TIME = time(10, 42)


def admission(repo, get, now, event, run_id, completed_at=None):
    if event == "workflow_dispatch":
        return True, ""
    if event not in {"schedule", "workflow_run"} or now.time() < SCHEDULE_TIME:
        return False, ""
    if event == "workflow_run" and (
        completed_at is None or completed_at.date() != now.date() or completed_at.time() < FALLBACK_TIME
    ):
        return False, ""

    day = now.date().isoformat()
    receipt = f"matchday-review-start-{day}"
    actions = f"/repos/{repo}/actions"
    artifacts = get(f"{actions}/artifacts?name={receipt}&per_page=100")["artifacts"]
    for artifact in artifacts:
        origin = artifact.get("workflow_run") or {}
        if artifact.get("name") != receipt or artifact.get("expired") or not same_repository_main(origin):
            continue
        run = get(f"{actions}/runs/{origin['id']}")
        if run.get("path", "").partition("@")[0] == f".github/workflows/{WORKFLOW}":
            return False, ""

    # On rollout day, an old scheduled run may have started without a receipt.
    scheduled = get(f"{actions}/workflows/{WORKFLOW}/runs?branch=main&event=schedule&created=%3E%3D{day}")[
        "workflow_runs"
    ]
    for run in scheduled:
        if run["id"] == run_id or run.get("display_title") != LEGACY_TITLE or not run.get("run_started_at"):
            continue
        if run["status"] == "in_progress" or (
            run["status"] == "completed" and run.get("conclusion") not in {None, "cancelled", "skipped", "stale"}
        ):
            return False, ""
    return True, receipt


def main():
    completed = os.environ.get("MATCHDAY_UPSTREAM_COMPLETED_AT")
    proceed, receipt = admission(
        os.environ["GITHUB_REPOSITORY"],
        github_reader(os.environ["GITHUB_TOKEN"]),
        datetime.now(timezone.utc),
        os.environ["GITHUB_EVENT_NAME"],
        int(os.environ["GITHUB_RUN_ID"]),
        datetime.fromisoformat(completed).astimezone(timezone.utc) if completed else None,
    )
    if not proceed:
        print("Matchday review has already been admitted today or the fallback window is closed.")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"proceed={str(proceed).lower()}", file=output)
        print(f"receipt={receipt}", file=output)
        print(f"attempt={int(os.environ['GITHUB_RUN_ATTEMPT'])}", file=output)


if __name__ == "__main__":
    main()
