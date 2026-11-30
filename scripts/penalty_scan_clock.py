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


def gh(*args):
    # gh handles authentication in memory. No token is passed on the command line.
    return subprocess.check_output(["gh", *args], text=True, timeout=25)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dispatch-slot")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    slot = due_slot(now)
    if not slot or (args.dispatch_slot and slot.isoformat() != args.dispatch_slot):
        print("Outside the recovery window")
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    ledger = json.loads(gh("api", "-H", "Accept: application/vnd.github.raw+json",
                           f"repos/{repo}/contents/{EVIDENCE}?ref=golden-with-speed-insights"))
    runs = json.loads(gh("api", f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?branch=main&per_page=20"))["workflow_runs"]
    state = decision(slot, now, ledger, runs)
    print(reason(slot), state, "last capture", ledger["updated_at"])
    if state != "recover":
        return
    if args.dispatch_slot:
        gh("workflow", "run", WORKFLOW, "--repo", repo, "--ref", "main",
           "-f", "penalty_only=true", "-f", "reason=" + reason(slot))
    elif os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("slot=" + slot.isoformat(), file=output)


if __name__ == "__main__":
    main()
