"""Count open decisions on upcoming boards and send one aggregate through the ops Telegram sender."""
import argparse
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import runpy

from football_identity_review import fingerprint


def current_report(report, review):
    active = {fingerprint(k) for k, row in review.items() if row.get("status") != "resolved"}
    return dict(report, scheduled={k: v for k, v in report["scheduled"].items() if k in active})


def due(report, now):
    end = now + timedelta(hours=48)
    result = {}
    for key, times in report["scheduled"].items():
        inside = [t for t in times if now <= datetime.fromisoformat(t.replace("Z", "+00:00")) <= end]
        if inside:
            result[key] = inside
    return result


def deliver(report, now, receipt, send):
    current = due(report, now)
    signatures = {hashlib.sha256((key + "/" + t).encode()).hexdigest() for key, times in current.items()
                  for t in times}
    saved = set(json.loads(receipt.read_bytes())) if receipt.exists() else set()
    if not signatures - saved:
        return False
    count = len(current)
    line = ("1 name on today's boards needs a decision." if count == 1 else
            f"{count} names on today's boards need a decision.")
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
        report = current_report(json.loads(args.report.read_bytes()), json.loads(args.review.read_bytes()))
        sent = deliver(report, datetime.now(timezone.utc), args.receipt, send)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError):
        parser.exit(1, "Could not complete the identity review notice. Check the report and Telegram configuration.\n")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"sent={str(sent).lower()}", file=output)
    print(f"Identity review notices sent: {int(sent)}")


if __name__ == "__main__":
    main()
