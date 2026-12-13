"""Summarize missing Matchday portraits and deliver scheduled Ops notices."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys


def messages(report):
    heading = f'Matchday thumbnails · {report["day"]} · {len(report["missing"])} missing'
    batch = []
    for row in report["missing"]:
        line = f'{row["name"]} · {row["club"]} ({row["kind"]})'
        if batch and len("\n".join([heading, *batch, line]).encode()) >= 3900:
            yield "\n".join([heading, *batch])
            batch.clear()
        batch.append(line)
    if batch:
        yield "\n".join([heading, *batch])


def publish(report):
    gaps = report["missing"]
    lines = [f'{report["coaches"]} coaches and {report["players"]} players checked. {len(gaps)} portraits missing.']
    if not report["coaches"] and not report["players"]:
        lines.append("INSUFFICIENT DATA · no current Matchday or Lab cards in the input.")
    for item in gaps:
        name = item["name"].replace("<", "&lt;")
        club = item["club"].replace("<", "&lt;")
        lines.append(f'- {name} · {club} ({item["kind"]})')
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write("## Matchday thumbnails\n\n" + "\n".join(lines) + "\n")
    if not gaps or os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        return
    token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("Missing Ops Telegram configuration")
    send = runpy.run_path(str(Path(__file__).with_name("ops-alert-check.py")))["post_telegram"]
    for message in messages(report):
        # The shared sender's error string can include its credential-bearing URL.
        with contextlib.redirect_stderr(io.StringIO()):
            delivered = send(token, chat, message)
        if not delivered:
            raise RuntimeError("Matchday thumbnail notice delivery failed")


if __name__ == "__main__":
    publish(json.loads(Path(sys.argv[1]).read_bytes()))
