"""Tells the private ops chat when Understat has real data again, and when its missing weeks are in.

Understat stopped at the end of October 2026. While it is down it answers every address, the data ones too, with a
normal 200 and a holding page, so only real finished matches with xG count as back. The refill itself is done by the
daily football job, which downloads the whole season each time. This only reads and tells: no model is changed.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

URL = "https://understat.com/getLeagueData/EPL/2026"
SEASON = "2026-2027"
STOPPED = "2026-10-29"      # the last day with Understat xG in our saved matches
DONE = 0.9                  # a few matches never pair up by name or score, so they are listed instead of waited for
SHOWN = 8
NEEDED = {"date", "league", "season", "home_team", "away_team", "home_xg", "away_xg"}


def number(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def latest_match(text):
    """Day of the last finished match that has xG, or None when the answer is not match data."""
    try:
        matches = json.loads(text)["dates"]
        days = [date.fromisoformat(m["datetime"][:10]) for m in matches
                if m["isResult"] is True and number(m["xG"]["h"]) and number(m["xG"]["a"])]
    except (ValueError, KeyError, TypeError):
        return None
    return max(days, default=None)


def gap(rows):
    """Finished matches we saved after Understat stopped, and those still without its xG."""
    since = [r for r in rows if r["season"] == SEASON and r["date"] > STOPPED]
    return len(since), [r for r in since if not (number(r["home_xg"]) and number(r["away_xg"]))]


def decide(latest, rows, told):
    """(stage, message), or (None, None) when there is nothing new to say."""
    if latest is None or latest.isoformat() <= STOPPED:
        return None, None
    total, missing = gap(rows)
    if "back" not in told:
        return "back", (f"Understat is back. Last finished Premier League match with xG: {latest:%-d %b}.\n"
                        f"Its xG for the {len(missing)} matches since 30 Oct, which our own feed covers today, comes in with the "
                        "daily football job. I will write again when that is done.\n"
                        "GK Saves v1 stays as it is. Nothing switches by itself.")
    if "filled" in told or not total or len(missing) > (1 - DONE) * total + 1e-9:
        return None, None
    text = f"Understat refill done: {total - len(missing)} of {total} matches since 30 Oct have its xG."
    if missing:
        text += "\nStill missing: " + "; ".join(f"{r['home_team']} v {r['away_team']} ({r['date']})" for r in missing[:SHOWN])
        text += f" and {len(missing) - SHOWN} more." if len(missing) > SHOWN else "."
    return "filled", text + "\nNext: tell Claude to compare GK Saves v1 with and without Understat, before any switch."


def ask():
    request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8", "replace")
    except OSError as problem:
        print(f"No answer from Understat: {type(problem).__name__}")
        return ""


def telegram(text):
    data = urllib.parse.urlencode({"chat_id": os.environ["OPS_ALERT_TELEGRAM_CHAT_ID"].strip(), "text": text}).encode()
    try:
        url = f"https://api.telegram.org/bot{os.environ['OPS_ALERT_TELEGRAM_BOT_TOKEN'].strip()}/sendMessage"
        with urllib.request.urlopen(url, data=data, timeout=15) as response:
            return json.load(response).get("ok") is True
    except (OSError, ValueError) as problem:
        print(f"Telegram send failed: {type(problem).__name__}")     # never the address: it holds the token
        return False


def run(saved, told, ask, send):
    with Path(saved).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not NEEDED <= set(reader.fieldnames or ()):
            raise ValueError("The saved Understat matches have other columns than expected")
        rows = list(reader)
    latest = latest_match(ask())
    total, missing = gap(rows)
    print(f"Understat: {f'data up to {latest}' if latest else 'still down'}. Without Understat xG since 30 Oct: "
          f"{len(missing)} of {total}, {dict(Counter(r['league'] for r in missing))}")
    stage, text = decide(latest, rows, {p.name for p in Path(told).glob("*")})
    if not stage:
        return 0
    print(text)
    if not send(text):
        return 1
    Path(told).mkdir(parents=True, exist_ok=True)
    (Path(told) / stage).write_text("told\n", encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"stage={stage}\n")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--saved", type=Path, required=True)
    parser.add_argument("--told", type=Path, required=True, help="folder with one empty file per message already sent")
    args = parser.parse_args()
    sys.exit(run(args.saved, args.told, ask, telegram))
