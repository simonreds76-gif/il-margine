"""Share one nine-minute admission cooldown across lineup refresh triggers."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from ops_alert_gate import eligible, github_reader, last_admitted_start

WORKFLOW_FILE = "goalscorer-prematch-refresh.yml"
MARKER = "fair-odds-lab-prematch-start"
GATED_TITLE = "Fair Odds Lab Pre-kickoff Line-ups / "
MIN_GAP = timedelta(minutes=9)


def may_refresh(repo, get, now, current_run):
    start = last_admitted_start(repo, get, current_run, workflow_file=WORKFLOW_FILE,
                                marker=MARKER, gated_title=GATED_TITLE)
    return eligible(start, now, gap=MIN_GAP), start


def main():
    get = github_reader(os.environ["GITHUB_TOKEN"])
    proceed, start = may_refresh(os.environ["GITHUB_REPOSITORY"], get, datetime.now(timezone.utc),
                                 int(os.environ["GITHUB_RUN_ID"]))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"proceed={str(proceed).lower()}", file=output)
    if not proceed:
        print(f"Line-up refresh cooldown active. Last admission at {start.time.isoformat()}.")


if __name__ == "__main__":
    main()
