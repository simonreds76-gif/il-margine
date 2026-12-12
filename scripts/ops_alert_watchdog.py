"""Alert once when Ops Alert Check stops running on main."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

MAX_GAP = timedelta(hours=2)
UK = ZoneInfo("Europe/London")


def check(repo, get, send, now):
    actions = f"/repos/{repo}/actions"
    runs = get(f"{actions}/workflows/ops-alert-check.yml/runs?branch=main&per_page=100")["workflow_runs"]
    starts = [
        (datetime.fromisoformat(run["run_started_at"]), run)
        for run in runs
        if run.get("run_started_at") and (
            run["status"] == "in_progress"
            or run["status"] == "completed"
            and run.get("conclusion") not in (None, "cancelled", "skipped", "stale")
        )
    ]
    receipt = "ops-alert-check-outage-no-run"
    message = "Ops Alert Check has no recorded run on main."
    if starts:
        started, run = max(starts, key=lambda item: item[0])
        age = now - started
        if age < MAX_GAP:
            return None
        hours, minutes = divmod(int(age.total_seconds()) // 60, 60)
        last = started.astimezone(UK).strftime("%d %b %H:%M UK")
        receipt = f"ops-alert-check-outage-{run['id']}-{run['run_attempt']}"
        message = f"Ops Alert Check has not run for {hours}h {minutes:02d}m (last run {last})."

    artifacts = get(f"{actions}/artifacts?{urlencode({'name': receipt})}")["artifacts"]
    for artifact in artifacts:
        source = artifact.get("workflow_run") or {}
        if (artifact["name"] == receipt and not artifact["expired"]
                and source.get("head_branch") == "main"
                and source.get("repository_id") is not None
                and source.get("head_repository_id") == source["repository_id"]):
            return None

    link = f"https://github.com/{repo}/actions/workflows/ops-alert-check.yml"
    if send(f"Il Margine ops: {message} {link}"):
        return receipt
    return None


def main():
    token = os.environ["GITHUB_TOKEN"]
    bot = os.environ["OPS_ALERT_TELEGRAM_BOT_TOKEN"].strip()
    chat = os.environ["OPS_ALERT_TELEGRAM_CHAT_ID"].strip()
    if not (bot and chat):
        sys.exit("Ops Alert Check watchdog requires the existing Telegram credentials.")

    def get(path):
        request = Request("https://api.github.com" + path, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "il-margine-ops-watchdog",
        })
        with urlopen(request, timeout=15) as response:
            return json.load(response)

    def send(text):
        payload = urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
        try:
            with urlopen(f"https://api.telegram.org/bot{bot}/sendMessage", data=payload, timeout=15) as response:
                confirmed = json.load(response).get("ok") is True
        except (URLError, TimeoutError, ValueError):
            confirmed = False
        if not confirmed:
            sys.exit("Telegram did not acknowledge the Ops Alert Check watchdog alert.")
        return True

    receipt = check(os.environ["GITHUB_REPOSITORY"], get, send, datetime.now(timezone.utc))
    if receipt:
        (Path(os.environ["RUNNER_TEMP"]) / "ops-alert-watchdog-receipt.txt").write_text(receipt + "\n")
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print(f"receipt={receipt}", file=output)
        print("Sent the Ops Alert Check outage alert.")


if __name__ == "__main__":
    main()
