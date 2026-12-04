"""Use the existing hosted quarter-hour clock to recover missed football scans."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess


WORKFLOW = "goalscorer-hot-live.yml"
EVIDENCE = "data/goalscorer/penalty-hot-capture-state.json"


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def due_slot(now):
    first = now.replace(hour=10, minute=10, second=0, microsecond=0)
    last = first.replace(hour=22, minute=40)
    if now < first + timedelta(minutes=5) or now >= last + timedelta(minutes=45):
        return None
    # Give the native timer five minutes. Never launch an obsolete half-hour.
    elapsed = (now - first - timedelta(minutes=5)) // timedelta(minutes=30)
    return min(first + elapsed * timedelta(minutes=30), last)


def board_slot(now):
    morning = now.replace(hour=6, minute=45, second=0, microsecond=0)
    if morning + timedelta(minutes=20) <= now < morning.replace(hour=10, minute=15):
        return morning
    return due_slot(now)


def reason(slot):
    return "Penalty coverage " + slot.strftime("%Y-%m-%dT%H:%MZ")


def decision(slot, now, ledger, runs):
    observed = timestamp(ledger["updated_at"])
    if observed > now + timedelta(minutes=1):
        raise ValueError("Penalty ledger has a future timestamp")
    recent = [run for run in runs if run["event"] in {"schedule", "workflow_dispatch"}]
    coverage = ledger["coverage"]
    healthy = not (coverage["failed_discovery_days"] or coverage.get("operational_stalled",coverage["stalled"])
                   or coverage.get("shared_evidence_errors"))
    for run in recent:
        started = timestamp(run.get("run_started_at") or run["created_at"])
        finished = timestamp(run["updated_at"])
        if (healthy and observed >= slot and run["conclusion"] == "success"
                and started - timedelta(seconds=5) <= observed <= finished + timedelta(seconds=5)):
            return "already covered"
        if run["status"] != "completed" and now - started < timedelta(minutes=20):
            return "worker active"
    attempts = [r for r in recent if r["display_title"] == reason(slot)]
    if len(attempts) >= 2 or any(r["status"] != "completed" for r in attempts):
        return "recovery already attempted"
    return "recover"


def lineup_reason(slot):
    return "Lineup coverage " + slot.strftime("%Y-%m-%dT%H:%MZ")


def lineup_covered(slot, runs, jobs_for):
    for run in runs:
        if (run["status"] != "completed" or timestamp(run["updated_at"]) < slot
                or run["display_title"].startswith(("Penalty coverage ", "Private match evidence rehearsal"))):
            continue
        for job in jobs_for(run["id"]):
            step = "Run hosted hot live poll"
            if job["name"] == "refresh" and slot.hour == 6:
                step = "Refresh expected lineups + public/shadow board"
            elif job["name"] != "live-poll":
                continue
            success = {s["name"]: s for s in job["steps"] if s["conclusion"] == "success"}
            poll = success.get(step)
            if (poll and timestamp(poll["started_at"]) >= slot
                    and "Upload Fair Odds Lab artifacts to Vercel Blob" in success):
                return True
    return False


def recovery_mode(slot, now, ledger, runs, jobs_for):
    if any(r["status"] != "completed" and now - timestamp(r["created_at"]) < timedelta(minutes=30) for r in runs):
        return None
    attempts = [r for r in runs if r["display_title"] == lineup_reason(slot)]
    if len(attempts) < 2 and not lineup_covered(slot, runs, jobs_for):
        return "lineups"
    if slot.hour == 6:
        return None
    return "penalties" if decision(slot, now, ledger, runs) == "recover" else None


def gh(*args):
    # gh handles authentication in memory. No token is passed on the command line.
    return subprocess.check_output(["gh", *args], text=True, timeout=25)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dispatch-slot")
    parser.add_argument("--permit-lineups")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    slot = board_slot(now)
    requested = args.dispatch_slot or args.permit_lineups
    if not slot or (requested and slot.isoformat() != requested):
        print("Outside the recovery window")
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    runs = json.loads(gh("api", f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?branch=main&per_page=20"))["workflow_runs"]
    if slot.hour == 6:
        daily = json.loads(gh("api", f"repos/{repo}/actions/workflows/goalscorer-expected-refresh.yml/runs?branch=main&per_page=12"))
        runs.extend(daily["workflow_runs"])

    def jobs_for(run_id):
        return json.loads(gh("api", f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"))["jobs"]

    if args.permit_lineups:
        # Recheck inside the serialized publisher in case a native run won the race.
        if not lineup_covered(slot, runs, jobs_for):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                print("enabled=true", file=output)
        return
    ledger = {} if slot.hour == 6 else json.loads(gh("api", "-H", "Accept: application/vnd.github.raw+json",
                           f"repos/{repo}/contents/{EVIDENCE}?ref=golden-with-speed-insights"))
    mode = recovery_mode(slot, now, ledger, runs, jobs_for)
    print(slot.isoformat(), mode or "no recovery due")
    if not mode:
        return
    if args.dispatch_slot:
        fields = ["-f", "penalty_only=true", "-f", "reason=" + reason(slot)]
        if mode == "lineups":
            fields = ["-f", "clock_slot=" + slot.isoformat(), "-f", "reason=" + lineup_reason(slot)]
        gh("workflow", "run", WORKFLOW, "--repo", repo, "--ref", "main", *fields)
    elif os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("slot=" + slot.isoformat(), file=output)


if __name__ == "__main__":
    main()
