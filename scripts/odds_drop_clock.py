"""A short, serialized GitHub clock tick. Only dispatch runs can write the ledger."""

import json
import os
import sys
import time

import odds_drop_worker as worker
import requests


class Github:
    def request(self, method, action, **kwargs):
        response = requests.request(
            method,
            "https://api.github.com/repos/simonreds76-gif/il-margine/actions/workflows/odds-drop-day.yml/"
            + action,
            headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]},
            allow_redirects=False,
            timeout=20,
            **kwargs,
        )
        if not 200 <= response.status_code < 300:
            raise RuntimeError("GitHub request failed")
        if method == "GET":
            return response.json()

    def queue(self):
        # Filter out the gate itself and PR tests. A worker may have been
        # dispatched a full worker lifetime before its actual start, and
        # GitHub drops queued runs after 24 hours, so only that day can hold
        # an active run. This keeps each tick to one or two cheap reads.
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400))
        active = []
        for page in (1, 2, 3):
            runs = self.request(
                "GET",
                "runs",
                params={
                    "branch": "main",
                    "event": "workflow_dispatch",
                    "created": ">=" + since,
                    "per_page": 100,
                    "page": page,
                },
            )["workflow_runs"]
            active.extend(r["status"] for r in runs if r["status"] != "completed")
            if len(runs) < 100 or len(active) >= 2:
                break
        return active

    def dispatch(self):
        self.request("POST", "dispatches", json={"ref": "main"})

    def last_scan(self):
        pair = json.loads(worker.Storage().read(worker.DESK, worker.BOARD))
        runs = [pair[s]["run"] for s in worker.d.MARKETS]
        if not all(r and r["state"] == "complete" for r in runs):
            return 0
        return min(r["poll"] for r in runs)

    def alert(self):
        token = os.environ["OPS_ALERT_TELEGRAM_BOT_TOKEN"]
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": os.environ["OPS_ALERT_TELEGRAM_CHAT_ID"],
                "text": "Odds Drop Desk has no worker and no verified complete scan in ten minutes. Recovery requested. Check GitHub Actions.",
            },
            timeout=15,
            allow_redirects=False,
        )
        if not response.ok or not response.json().get("ok"):
            raise RuntimeError("private ops alert failed")


def tick(api, now):
    morning, _, stop = worker.window(now)
    late = worker.night(now)
    if late:
        morning, stop = late
    elif not morning - 1200 <= now < stop:
        return "outside window"

    def covered(states):
        return bool(states) and (states != ["in_progress"] or now >= stop - 900)

    states = api.queue()
    if covered(states):
        return "already covered"
    stale = False
    if not states and now > morning + 600:
        try:
            stale = now - api.last_scan() > 600
        except Exception:  # noqa: BLE001 - storage failure must not block recovery
            # A failed private read must not prevent the restart attempt.
            stale = True
    latest = api.queue()
    if covered(latest):
        return "already covered"
    try:
        api.dispatch()
    finally:
        if stale and not latest:
            api.alert()
    return "queued successor" if latest else "requested worker"


if __name__ == "__main__":
    try:
        print(tick(Github(), time.time()))
    except Exception as exc:  # noqa: BLE001 - redact private URLs and tokens
        sys.exit("Odds collector clock failed (" + type(exc).__name__ + ").")
