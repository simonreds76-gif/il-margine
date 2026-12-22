"""Loud alert for the weekly Football / Manager Atlas job.

Fails the job (so the failure triage wakes and Telegram ops gets the message) when:
- Manager Atlas is more than 14 days behind club data, or
- a scheduled run was started more than 6 hours after its scheduled time.

It never changes Atlas data. It only adds the alerts to publish-status.json, which the
Telegram step reads, and exits non-zero.
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
MAX_MANAGER_LAG_DAYS = 14
MAX_START_DELAY = timedelta(hours=6)


def manager_lag_alerts(checkout):
    try:
        clubs = json.loads((Path(checkout) / "src/data/football-atlas-release.json").read_text(encoding="utf-8-sig"))["through"]
        managers = json.loads((Path(checkout) / "src/data/manager-atlas-release.json").read_text(encoding="utf-8-sig"))["through"]
        lag = (date.fromisoformat(clubs) - date.fromisoformat(managers)).days
    except (OSError, ValueError, KeyError, TypeError):
        return ["Club or Manager Atlas release could not be read, so manager lag is unknown."]
    if lag > MAX_MANAGER_LAG_DAYS:
        return [f"Manager Atlas is {lag} days behind club data (managers through {managers}, "
                f"clubs through {clubs}; limit {MAX_MANAGER_LAG_DAYS} days)."]
    return []


def last_due(cron, now):
    """Latest time at or before `now` that a 'M H * * D' schedule (UTC) fires."""
    match = re.fullmatch(r"\s*(\d{1,2})\s+(\d{1,2})\s+\*\s+\*\s+(\d)\s*", cron or "")
    if not match:
        raise ValueError("Unsupported schedule")
    minute, hour, weekday = (int(v) for v in match.groups())
    cron_to_python = (weekday - 1) % 7  # cron: Sunday 0; Python: Monday 0
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    due -= timedelta(days=(due.weekday() - cron_to_python) % 7)
    if due > now:
        due -= timedelta(days=7)
    return due


def late_start_alerts(event, schedule, created, clock_runs=None):
    if event != "schedule":
        return []
    if str(clock_runs or "").isdigit() and int(clock_runs) > 0:
        return []  # the outside clock already refreshed the data, so a late backup run is harmless
    try:
        due = last_due(schedule, created)
    except ValueError:
        return [f"Scheduled run started at {created:%Y-%m-%d %H:%M} UTC but its schedule could not be read, "
                "so lateness is unknown."]
    delay = created - due
    if delay > MAX_START_DELAY:
        return [f"Scheduled run started {delay.total_seconds() / 3600:.1f} hours late "
                f"(due {due:%a %d %b %H:%M} UTC, started {created:%a %d %b %H:%M} UTC; limit 6 hours)."]
    return []


def record(status_file, alerts):
    path = Path(status_file)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data["alerts"] = alerts
    text = " ".join(alerts)
    data["error"] = (data["error"] + " | " + text) if data.get("error") else "Atlas alert: " + text
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main(argv=None, env=None):
    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--status-file", type=Path, required=True)
    args = parser.parse_args(argv)
    alerts = manager_lag_alerts(args.checkout)
    event = env.get("EVENT_NAME", "")
    if event == "schedule":
        try:
            created = datetime.fromisoformat(env.get("RUN_CREATED_AT", "").replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            alerts.append("Scheduled run start time could not be read, so lateness is unknown.")
        else:
            alerts += late_start_alerts(event, env.get("EVENT_SCHEDULE", ""), created, env.get("CLOCK_RUNS"))
    if not alerts:
        print("Atlas freshness: manager lag and start time within limits.")
        return 0
    record(args.status_file, alerts)
    for alert in alerts:
        print("::error::" + alert, flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
