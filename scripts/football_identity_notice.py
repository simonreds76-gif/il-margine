"""Count open decisions for displayed players with a kickoff today in London."""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
from zoneinfo import ZoneInfo

from football_identity_display import displayed_report, saved_signals
from football_identity_review import kickoff


def due(report, now):
    zone = ZoneInfo("Europe/London")
    today = now.astimezone(zone).date()
    result = {}
    for key, times in report["scheduled"].items():
        inside = [t for t in times if (at := kickoff(t)) and at >= now and at.astimezone(zone).date() == today]
        if inside:
            result[key] = inside
    return result


def message(current, names):
    """Private Telegram only: say who, and that it can wait."""
    count = len(current)
    line = ("Name check, not urgent. 1 player on today's boards is" if count == 1 else
            f"Name check, not urgent. {count} players on today's boards are")
    who = sorted(names[key] for key in current if key in names)
    line += " not matched yet between our sources"
    if who:
        line += ": " + ", ".join(who[:10]) + (f" and {len(who) - 10} more" if len(who) > 10 else "")
    return line + ". Send this to Claude to match them."


def deliver(report, now, receipt, send):
    current = due(report, now)
    signatures = {hashlib.sha256((key + "/" + t).encode()).hexdigest() for key, times in current.items()
                  for t in times}
    saved = set(json.loads(receipt.read_bytes())) if receipt.exists() else set()
    if not signatures - saved:
        return False
    line = message(current, report.get("names", {}))
    if not send(line):
        raise RuntimeError("Identity review Telegram delivery failed")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    pending = receipt.with_suffix(".tmp")
    pending.write_text(json.dumps(sorted(signatures)), encoding="utf-8")
    pending.replace(receipt)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--clubs", type=Path, required=True)
    parser.add_argument("--lab-board", type=Path, required=True)
    parser.add_argument("--saved-boards", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--ops-sender", type=Path, required=True)
    args = parser.parse_args()
    if not args.report.exists():
        print("Identity review report unavailable")
        return
    def send(line):
        token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN")
        chat = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID")
        if not token or not chat:
            raise RuntimeError("Missing ops Telegram configuration")
        with contextlib.redirect_stderr(io.StringIO()):
            return runpy.run_path(str(args.ops_sender))["post_telegram"](token, chat, line)
    try:
        saved = args.saved_boards
        report = displayed_report(
            json.loads(args.report.read_bytes()), json.loads(args.review.read_bytes()),
            json.loads(args.lab_board.read_bytes()), json.loads(args.clubs.read_bytes()),
            json.loads((saved / "data/goalscorer/pitchapi-upcoming-lineups.json").read_bytes()),
            saved_signals(saved),
        )
        sent = deliver(report, datetime.now(timezone.utc), args.receipt, send)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError):
        parser.exit(1, "Could not complete the identity review notice. Check the report and Telegram configuration.\n")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"sent={str(sent).lower()}", file=output)
    print(f"Identity review notices sent: {int(sent)}")


if __name__ == "__main__":
    main()
