"""Read admission history for the Ops Alert Check cooldown and watchdog."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

MIN_GAP = timedelta(minutes=50)
WORKFLOW_FILE = "ops-alert-check.yml"
MARKER = "ops-alert-check-start"
GATED_TITLE = "Ops Alert Check / "


@dataclass(frozen=True)
class Start:
    time: datetime
    run_id: int
    receipt_key: str


def github_reader(token):
    def get(path):
        request = Request("https://api.github.com" + path, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "il-margine-ops-alert-history",
        })
        with urlopen(request, timeout=15) as response:
            return json.load(response)
    return get


def same_repository_main(source):
    return (source.get("head_branch") == "main"
            and source.get("repository_id") is not None
            and source.get("head_repository_id") == source["repository_id"])


def last_admitted_start(repo, get, current_run=None, *, workflow_file, marker, gated_title):
    actions = f"/repos/{repo}/actions"
    markers = get(f"{actions}/artifacts?name={marker}&per_page=100")["artifacts"]
    trusted = [
        entry for entry in markers
        if entry["name"] == marker and not entry["expired"]
        and same_repository_main(entry.get("workflow_run") or {})
    ]
    for entry in sorted(trusted, key=lambda item: item["created_at"], reverse=True):
        run_id = entry["workflow_run"]["id"]
        run = get(f"{actions}/runs/{run_id}")
        if run.get("path", "").partition("@")[0] == f".github/workflows/{workflow_file}":
            started = datetime.fromisoformat(entry["created_at"])
            # Rerunning downstream jobs does not create a new admission.
            return Start(started, run_id, str(int(started.timestamp())))

    # Bootstrap from the workflow's history until there is a receipt.
    # A new run can succeed without starting any protected work.
    runs = get(f"{actions}/workflows/{workflow_file}/runs?branch=main&per_page=100")["workflow_runs"]
    starts = [Start(datetime.fromisoformat(run["run_started_at"]), run["id"], str(run["run_attempt"]))
              for run in runs
              if run["id"] != current_run
              and not (run.get("display_title") or "").startswith(gated_title)
              and run.get("run_started_at") and (
                  run["status"] == "in_progress"
                  or run["status"] == "completed"
                  and run.get("conclusion") not in (None, "cancelled", "skipped", "stale")
              )]
    return max(starts, default=None, key=lambda start: start.time)


def last_alert_start(repo, get, current_run=None):
    return last_admitted_start(repo, get, current_run, workflow_file=WORKFLOW_FILE,
                               marker=MARKER, gated_title=GATED_TITLE)


def eligible(start, now, *, gap=MIN_GAP):
    return start is None or now - start.time >= gap


def main():
    get = github_reader(os.environ["GITHUB_TOKEN"])
    start = last_alert_start(os.environ["GITHUB_REPOSITORY"], get, int(os.environ["GITHUB_RUN_ID"]))
    proceed = eligible(start, datetime.now(timezone.utc))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"proceed={str(proceed).lower()}", file=output)
        print(f"attempt={int(os.environ['GITHUB_RUN_ATTEMPT'])}", file=output)
    if not proceed:
        print(f"Cooldown active. Last admitted check started at {start.time.isoformat()}.")


if __name__ == "__main__":
    main()
