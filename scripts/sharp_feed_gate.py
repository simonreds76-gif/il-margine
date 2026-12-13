"""Share one cooldown across sharp health checks from both trigger types."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from ops_alert_gate import eligible, github_reader, last_admitted_start


def admit(repo, get, now, current_run, schedule, attempt):
    """Return (allow archive work, reserve a feed probe)."""
    if schedule == "55 23 * * *" or attempt > 1:
        # Summary and notification retries neither wait for nor reset the probe clock.
        return True, False
    start = last_admitted_start(repo, get, current_run, workflow_file="sharp-feed-health.yml",
                                marker="sharp-feed-health-start", gated_title="Sharp feed health / ")
    due = eligible(start, now, gap=timedelta(minutes=9))
    return due, due


def main():
    proceed, probe = admit(os.environ["GITHUB_REPOSITORY"], github_reader(os.environ["GITHUB_TOKEN"]),
                           datetime.now(timezone.utc), int(os.environ["GITHUB_RUN_ID"]),
                           os.environ.get("SCHEDULE", ""), int(os.environ["GITHUB_RUN_ATTEMPT"]))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"proceed={str(proceed).lower()}", file=output)
        print(f"probe={str(probe).lower()}", file=output)
    if not proceed:
        print("Sharp health check skipped during the nine-minute cooldown.")


if __name__ == "__main__":
    main()
