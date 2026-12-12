"""Telegram alerts for problems that GitHub runs only show as warnings.

Steps such as the PitchAPI line-ups, the MoviOdds Bet365 read and the private prop odds save are allowed to fail
without stopping the board, so their run stays green and GitHub sends nothing. This check reads the latest runs of
the watched jobs and sends one Telegram message per new problem:
- a watched warning in a run (PitchAPI refused the key, MoviOdds refused or capped, prop odds not saved, prop odds
  history stopped);
- a run that failed;
- a job that has not run for longer than it should (sent once, cleared when it runs again).

A small state file, saved as an artifact of each check and read back from the newest one, remembers what was
already sent. The hourly goalscorer job rests overnight (01:30 to 07:00 UK): that is not an alert.

    GITHUB_TOKEN=... GITHUB_REPOSITORY=owner/repo python scripts/ops_run_alerts.py --state .ops-run-alerts/state.json
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

WATCH = {"goalscorer-hot-live.yml": ("Hourly goalscorer job", timedelta(hours=3)),
         "prop-price-history.yml": ("Prop odds history job", timedelta(hours=3))}
# UK hours a job is expected to run (start, end); it rests outside them, which is not an alert. None: all day.
ACTIVE = {"goalscorer-hot-live.yml": (time(7, 0), time(1, 30))}
WORDS = ("PitchAPI", "MoviOdds", "Odds-API.io", "Bet365 prop", "Prop price history", "prop odds")
FIRST_LOOK, OVERLAP, REPEAT = timedelta(hours=3), timedelta(hours=6), timedelta(hours=12)
NOT_RUN = {"skipped", "cancelled", None}
UK = ZoneInfo("Europe/London")
MAX_MESSAGES = 6


def when(text):
    return datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def uk(moment):
    return moment.astimezone(UK).strftime("%H:%M UK")


def day_start(workflow, now):
    """When the job's current working day began (UK), or None while it is resting."""
    window = ACTIVE.get(workflow)
    if not window:
        return now - timedelta(days=3650)
    local = now.astimezone(UK)
    start, end = window
    begun = local.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
    if local.time() < end:                                 # just after midnight: yesterday's working day
        return begun - timedelta(days=1)
    return begun if local.time() >= start else None


def scorer_warning(workflow, text):
    return workflow == "goalscorer-hot-live.yml" and "moviodds" in text.casefold()


def annotation_link(run, job, note):
    job_url = job.get("html_url") or run["html_url"]
    if scorer_warning(run["workflow"], str(note.get("message") or "")):
        step = next((step.get("number") for step in job.get("steps", [])
                     if step.get("name") == "Refresh Bet365 scorer prices from MoviOdds"), None)
        if step:
            return f"{job_url}#step:{step}:1"
    return job_url


def find_alerts(runs, notes, now, state):
    """(messages to send, new state). runs: dicts with id, workflow, status, conclusion, updated_at, html_url;
    notes: run id -> that run's annotations."""
    state = dict(seen=list(state.get("seen", [])), stale=dict(state.get("stale", {})), checked_at=state.get("checked_at"),
                 sent={k: v for k, v in (state.get("sent") or {}).items() if now - when(v) < REPEAT})
    since = when(state["checked_at"]) - OVERLAP if state["checked_at"] else now - FIRST_LOOK
    seen, alerts = set(state["seen"]), []
    for r in sorted(runs, key=lambda r: r["updated_at"]):
        label = WATCH.get(r["workflow"], (r["workflow"], None))[0]
        ended = when(r["updated_at"])
        if r.get("status") != "completed" or r.get("conclusion") in NOT_RUN or ended < since or r["id"] in seen:
            continue
        seen.add(r["id"])
        state["seen"].append(r["id"])
        if r.get("conclusion") == "failure":
            alerts.append(f"Il Margine ops: {label} run failed at {uk(ended)}. {r['html_url']}")
        for note in notes.get(r["id"], []):
            text = str(note.get("message") or "").strip()
            if "daily budget " in text and "attempted calls" in text:
                continue
            if note.get("annotation_level") in ("warning", "failure") and any(w.lower() in text.lower() for w in WORDS):
                if f"{label}|{text}" in state["sent"]:
                    continue                           # the same problem again: once every 12 hours is enough
                state["sent"][f"{label}|{text}"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                subject = "Bet365 scorer odds refresh" if scorer_warning(r["workflow"], text) else label
                if subject != label and text.startswith("MoviOdds daily cap reached"):
                    text = text.replace("MoviOdds daily cap reached", "MoviOdds scorer allowance reached", 1)
                link = note.get("step_url") or r["html_url"]
                alerts.append(f"Il Margine ops: {subject}, {uk(ended)}: {text} {link}")
    for workflow, (label, gap) in WATCH.items():
        ran = [r for r in runs if r["workflow"] == workflow and r.get("status") == "completed" and r.get("conclusion") not in NOT_RUN]
        if not [r for r in runs if r["workflow"] == workflow]:
            continue                                   # nothing fetched for it: say nothing rather than guess
        last = max(ran, key=lambda r: r["updated_at"]) if ran else None
        begun = day_start(workflow, now)
        if begun is None:                                   # resting hours: nothing to say
            state["stale"].pop(workflow, None)
            continue
        age = now - max(when(last["updated_at"]), begun) if last else None
        if last and age <= gap:
            state["stale"].pop(workflow, None)
        elif state["stale"].get(workflow) != (last or {}).get("id", "none"):
            state["stale"][workflow] = (last or {}).get("id", "none")
            hours = int(age.total_seconds() // 3600) if age else None
            alerts.append(f"Il Margine ops: {label} has not run for {hours} hours (last run {uk(when(last['updated_at']))})."
                          if last else f"Il Margine ops: {label} has no recent run at all.")
    state["seen"] = state["seen"][-300:]
    state["checked_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return alerts, state


API = "https://api.github.com"


class _KeepRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # hand the redirect back, so the login is not sent on to the outside storage


def github(path, token, raw=False):
    request = urllib.request.Request(API + path, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "il-margine-ops-alerts"})
    if not raw:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)
    try:
        with urllib.request.build_opener(_KeepRedirect).open(request, timeout=30) as reply:
            return reply.read()
    except urllib.error.HTTPError as moved:
        location = moved.headers.get("Location") if moved.code in (301, 302, 303, 307, 308) else None
        if not location:
            raise
    # Artifact downloads move to signed outside storage, which refuses a request that also carries the GitHub login.
    plain = urllib.request.Request(location, headers={"User-Agent": "il-margine-ops-alerts"})
    with urllib.request.urlopen(plain, timeout=30) as reply:
        return reply.read()


STATE_NAME = "ops-run-alerts-state"


def saved_state(repo, get):
    """What was already sent, from the newest saved copy (an artifact of an earlier check), or {}."""
    import io
    import zipfile
    try:
        found = [a for a in get(f"/repos/{repo}/actions/artifacts?name={STATE_NAME}&per_page=20").get("artifacts", [])
                 if a.get("name") == STATE_NAME and not a.get("expired")]
        if not found:
            return {}
        newest = max(found, key=lambda a: a["created_at"])
        with zipfile.ZipFile(io.BytesIO(get(f"/repos/{repo}/actions/artifacts/{newest['id']}/zip", raw=True))) as z:
            return json.loads(z.read("state.json"))
    except Exception as problem:
        print(f"No saved state read ({type(problem).__name__}); starting fresh.")
        return {}


def fetch(repo, token, now, state):
    since = when(state["checked_at"]) - OVERLAP if state.get("checked_at") else now - FIRST_LOOK
    seen, runs, notes = set(state.get("seen", [])), [], {}
    for workflow in WATCH:
        try:
            listed = github(f"/repos/{repo}/actions/workflows/{workflow}/runs?per_page=40", token).get("workflow_runs", [])
        except Exception as problem:
            print(f"Could not list {workflow}: {type(problem).__name__}")
            continue
        for r in listed:
            runs.append(dict(id=r["id"], workflow=workflow, status=r.get("status"), conclusion=r.get("conclusion"),
                             updated_at=r["updated_at"], html_url=r["html_url"]))
            if (r.get("status") == "completed" and r.get("conclusion") not in NOT_RUN and r["id"] not in seen
                    and when(r["updated_at"]) >= since):
                found = []
                try:
                    for job in github(f"/repos/{repo}/actions/runs/{r['id']}/jobs?per_page=50", token).get("jobs", []):
                        annotations = github(f"/repos/{repo}/check-runs/{job['id']}/annotations?per_page=100", token)
                        found.extend({**note, "step_url": annotation_link(runs[-1], job, note)} for note in annotations)
                except Exception as problem:
                    print(f"Could not read run {r['id']}: {type(problem).__name__}")
                notes[r["id"]] = found
    return runs, notes


def daily_budget_alerts(store, policies, state, now):
    day = now.astimezone(timezone.utc).date().isoformat()
    sent = dict(state.get("budget_sent", {}))
    alerts = []
    for provider, policy in policies.items():
        if sent.get(provider) == day:
            continue
        record = store.read(f"provider-budget-{provider}-{day}") or {}
        used = record.get("used", 0)
        if used * 5 < policy.daily * 4:
            continue
        users = ", ".join(f"{name}={count}" for name, count in sorted(record["users"].items()))
        alerts.append(f"Il Margine ops: {provider} daily budget {used}/{policy.daily} attempted calls for {day} UTC ({users}).")
        sent[provider] = day
    state["budget_sent"] = sent
    return alerts


def send(text, bot_token, chat_id):
    data = urllib.parse.urlencode(dict(chat_id=chat_id, text=text, disable_web_page_preview="true")).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{bot_token}/sendMessage", data=data, timeout=20):
            return True
    except Exception as problem:
        print(f"Telegram send failed: {type(problem).__name__}")
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    state = saved_state(repo, lambda path, raw=False: github(path, token, raw))
    runs, notes = fetch(repo, token, now, state)
    saved_budget = state.get("budget_sent", {})
    alerts, state = find_alerts(runs, notes, now, state)
    state["budget_sent"] = saved_budget
    if os.environ.get("PROVIDER_ALLOWANCE_URL") and os.environ.get("PROVIDER_ALLOWANCE_KEY"):
        from provider_allowance import POLICIES, SnapshotStore, StoreFailure
        try:
            store = SnapshotStore(os.environ["PROVIDER_ALLOWANCE_URL"], os.environ["PROVIDER_ALLOWANCE_KEY"])
            budget_alerts = daily_budget_alerts(store, POLICIES, state, now)
            alerts = budget_alerts + alerts
        except StoreFailure:
            print("::warning::Provider allowance totals could not be read.")
    bot, chat = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    for text in alerts[:MAX_MESSAGES]:
        print(text)
        if bot and chat:
            send(text, bot, chat)
    if len(alerts) > MAX_MESSAGES and bot and chat:
        send(f"Il Margine ops: {len(alerts) - MAX_MESSAGES} more problems; see the Ops run alerts job on GitHub.", bot, chat)
    if not (bot and chat):
        print("No Telegram details in this job; alerts printed only.")
    args.state.parent.mkdir(parents=True, exist_ok=True)
    args.state.write_text(json.dumps(state, indent=1) + "\n")
    print(f"{len(alerts)} alert(s) from {len(runs)} runs checked.")


if __name__ == "__main__":
    main()
