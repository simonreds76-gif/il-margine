"""Decide whether this run of the counts job does the once-a-day work (settling, digest, full refresh).

GitHub delivers the job's own daily schedule (08:15 UTC) hours late, so the 09:45 UTC tick of the outside
clock does the daily work. Whichever of the two comes first on a day does it; the other is an ordinary scan.
A run started by hand always does it. The date of the last daily run is kept in a small file on the data branch.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DAILY_SCHEDULE = "15 8 * * *"
DAILY_TICK = "T09:45:00Z"


def decide(event, schedule, title, marker, today, partial=False):
    if event == "workflow_dispatch":
        daily = True
    elif (event == "schedule" and schedule == DAILY_SCHEDULE) or (event == "workflow_run" and title.endswith(DAILY_TICK)):
        try:
            last = json.loads(Path(marker).read_text("utf-8")).get("date")
        except (OSError, ValueError, AttributeError):
            last = None
        daily = last != today
    else:
        daily = False
    if daily and not partial:              # a partial run by hand (rebuild, GK only, settlement only) leaves the day open
        Path(marker).parent.mkdir(parents=True, exist_ok=True)
        Path(marker).write_text(json.dumps({"date": today, "event": event}) + "\n", "utf-8")
    return daily


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--marker", type=Path, required=True)
    args = parser.parse_args()
    daily = decide(os.environ.get("EVENT_NAME", ""), os.environ.get("SCHEDULE_EXPR", ""), os.environ.get("RUN_TITLE", ""),
                   args.marker, datetime.now(timezone.utc).date().isoformat(), os.environ.get("PARTIAL") == "true")
    print(f"Daily work this run: {'yes' if daily else 'no'}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"daily={'true' if daily else 'false'}\n")


if __name__ == "__main__":
    main()
