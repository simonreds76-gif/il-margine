"""Decide whether this run of the counts job does the once-a-day work (settling, digest, full refresh).

GitHub delivers the job's own daily schedule (08:15 UTC) hours late, so the 09:45 UTC tick of the outside
clock does the daily work. Whichever of the two comes first on a day does it; the other is an ordinary scan.
A run started by hand always does it. The date of the last daily run is kept in a small file on the data branch.
An 08:15 run that GitHub delivers after midnight belongs to the day before and never uses up the new day.
"""
import argparse
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DAILY_SCHEDULE = "15 8 * * *"
DAILY_TICK = "T09:45:00Z"
DAILY_TIME = "08:15"


def decide(event, schedule, title, marker, today, partial=False, clock="12:00"):
    if event == "schedule" and schedule == DAILY_SCHEDULE and clock < DAILY_TIME:
        # GitHub sometimes delivers the 08:15 run after midnight. That run is
        # yesterday's: it must not use up today's daily work before today's results exist.
        today = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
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
    now = datetime.now(timezone.utc)
    daily = decide(os.environ.get("EVENT_NAME", ""), os.environ.get("SCHEDULE_EXPR", ""), os.environ.get("RUN_TITLE", ""),
                   args.marker, now.date().isoformat(), os.environ.get("PARTIAL") == "true", now.strftime("%H:%M"))
    print(f"Daily work this run: {'yes' if daily else 'no'}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"daily={'true' if daily else 'false'}\n")


if __name__ == "__main__":
    main()
