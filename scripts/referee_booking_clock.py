"""Re-run the morning StatsHub model capture from the independently hosted quarter-hour clock if it did not finish."""
import argparse
from datetime import datetime, time, timezone
import json
import os
import subprocess
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
WORKFLOW = "referee-booking-scan.yml"
BUCKET = "statshub-daily-private"


def read_object(path):
    base = os.environ["SUPABASE_URL"].rstrip("/")
    host = urlsplit(base)
    if host.scheme != "https" or not (host.hostname or "").endswith(".supabase.co") or host.path:
        raise ValueError("Unexpected private storage origin")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    url = f"{base}/storage/v1/object/authenticated/{BUCKET}/{path}"
    request = Request(url, headers={"apikey": key, "Authorization": "Bearer " + key})
    try:
        with urlopen(request, timeout=12) as reply:
            return json.load(reply)
    except HTTPError as error:
        if error.code in (400, 404):
            body = json.loads(error.read())
            if str(body.get("statusCode")) == "404" or body.get("error") in ("not_found", "NoSuchKey"):
                return None
        raise RuntimeError(f"Private receipt check failed ({error.code})") from None


def dispatch_state(runs, marker):
    workers = [r for r in runs if r["event"] in ("schedule", "workflow_dispatch")]
    if any(r["status"] != "completed" for r in workers):
        return "worker active"
    if sum(r["display_title"] == marker for r in workers) >= 2:
        return "retry limit"
    return "recover"


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, timeout=25)


def check(now, dispatch=None):
    local = now.astimezone(UK)
    day = str(local.date())
    if not time(9, 5) <= local.time() < time(13):
        return "outside UK recovery window"
    report = read_object(f"model-capture/v1/{day}/report.json")
    if report and report.get("day") == day and report.get("done") is True:
        return "model capture covered"
    if local.time() < time(9, 30):
        return "first run still due"            # the 09:00 and 09:25 scheduled runs come first
    stage = "capture"
    repo = os.environ["GITHUB_REPOSITORY"]
    endpoint = f"repos/{repo}/actions/workflows/{WORKFLOW}"
    if json.loads(gh("api", endpoint))["state"] != "active":
        return "workflow disabled"
    runs = json.loads(gh("api", f"{endpoint}/runs?branch=main&created={day}&per_page=100"))
    if runs["total_count"] > len(runs["workflow_runs"]):
        raise RuntimeError("Incomplete booking run history")
    marker = f"Booking clock {day} {stage}"
    state = dispatch_state(runs["workflow_runs"], marker)
    if state == "worker active":
        return state
    if state == "retry limit":
        if time(12, 45) <= local.time():
            raise RuntimeError("Booking deadline missed after two recovery attempts")
        return state
    if dispatch:
        if dispatch != marker:
            return "requested edition no longer due"
        gh("workflow", "run", WORKFLOW, "--repo", repo, "--ref", "main",
           "-f", "deliver_today=true", "-f", "clock_label=" + marker)
        return "requested " + marker
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            print("marker=" + marker, file=stream)
    return "missing " + marker


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dispatch")
    print(check(datetime.now(timezone.utc), parser.parse_args().dispatch))
