"""Weekly check of the GK Saves v1 record, to the private ops chat. Sums only: nothing is changed and no AI is used.

Reads the saved bets as they were issued (chance, stake, result) and compares wins with what the model expected.
Windows end at midnight UK before the Monday it runs.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
NEEDED = {"signal_id", "kickoff_at", "status", "model_probability", "stake_units", "pnl_units", "integrity_status"}
FEW = 50            # below this a bad run says little
CLEAR = 2.0         # this many standard deviations under the expected wins is a warning
QUIET_DAYS = 10


def end_of(now):
    return datetime.combine(now.astimezone(UK).date(), time(), UK)


def valid(rows, end):
    """Each bet once, without the ones whose odds were never confirmed."""
    seen = {}
    for row in rows:
        at = datetime.fromisoformat(row["kickoff_at"].replace("Z", "+00:00"))
        if at < end and row["integrity_status"] != "quote_quarantined":
            seen.setdefault(row["signal_id"], (at, row))
    return list(seen.values())


def window(rows, now, days):
    end = end_of(now)
    start = end - timedelta(days=days)
    bets = [row for at, row in valid(rows, end) if at >= start]
    settled = [row for row in bets if row["status"] in ("won", "lost")]
    chances = [float(row["model_probability"]) for row in settled]
    stake = sum(float(row["stake_units"]) for row in settled)
    pnl = sum(float(row["pnl_units"]) for row in settled)
    return dict(bets=len(settled), won=sum(row["status"] == "won" for row in settled), expected=sum(chances),
                spread=sum(p * (1 - p) for p in chances) ** 0.5, pnl=pnl, roi=pnl / stake if stake else None,
                void=sum(row["status"] == "void" for row in bets), pending=sum(row["status"] == "pending" for row in bets))


def line(name, w):
    if not w["bets"]:
        return f"{name}: no settled bets"
    text = f"{name}: {w['bets']} bets, {w['won']} won, model expected {w['expected']:.1f}, {w['pnl']:+.2f}u, ROI {w['roi']:+.1%}"
    return text + (f" ({w['pending']} still to settle)" if w["pending"] else "")


def message(rows, now):
    end = end_of(now)
    lines = [f"GK Saves v1, weekly check to {end - timedelta(days=1):%a %-d %b}"]
    kickoffs = [at for at, _ in valid(rows, end)]
    if not kickoffs:
        return "\n".join(lines + ["No bets on record. Claude should check the GK saves job."])
    month, quarter = window(rows, now, 28), window(rows, now, 84)
    lines += [line("4 weeks", month), line("12 weeks", quarter)]
    short = quarter["expected"] - quarter["won"]
    if quarter["bets"] >= FEW and short > CLEAR * quarter["spread"]:
        lines.append(f"WARNING: {short:.0f} fewer wins than the model expected in 12 weeks. That is more than bad luck "
                     "usually explains. Claude should look at the model.")
    elif quarter["bets"] < FEW:
        lines.append("Too few bets to judge the model.")
    else:
        lines.append("No sign of drift: wins are in line with what the model expected.")
    last = max(kickoffs)
    if end - last > timedelta(days=QUIET_DAYS):
        lines.append(f"No new bet since {last.astimezone(UK):%-d %b}.")
    return "\n".join(lines)


def telegram(text):
    data = urllib.parse.urlencode({"chat_id": os.environ["OPS_ALERT_TELEGRAM_CHAT_ID"].strip(), "text": text}).encode()
    try:
        url = f"https://api.telegram.org/bot{os.environ['OPS_ALERT_TELEGRAM_BOT_TOKEN'].strip()}/sendMessage"
        with urllib.request.urlopen(url, data=data, timeout=15) as response:
            return json.load(response).get("ok") is True
    except (OSError, ValueError) as problem:
        print(f"Telegram send failed: {type(problem).__name__}")     # never the address: it holds the token
        return False


def run(path, send, now, force=False):
    if now.astimezone(UK).weekday() != 0 and not force:
        print("Not Monday: nothing to send.")
        return 0
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not NEEDED <= set(reader.fieldnames or ()):
            raise ValueError("The GK saves record has other columns than expected")
        rows = list(reader)
    text = message(rows, now)
    print(text)
    return 0 if send(text) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--force", action="store_true", help="send today, whatever the day")
    args = parser.parse_args()
    sys.exit(run(args.ledger, telegram, datetime.now(timezone.utc), args.force))
