"""Progress of the OddsPapi backfill to the private ops Telegram chat: hourly counts, and one message when each
batch (ATP, football, Challenger) is finished. Counts only. Never prints the bot token or the chat id.
Remembers what it sent in notify.json beside progress.json, which is saved to the archive with the rest.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

LABELS = {"atp": "ATP", "football": "Football", "challenger": "Challenger", "wta": "WTA", "wta-125": "WTA 125"}
DONE_NOTE = {"atp": " Tennis data is in: Astra can start the Drop Shot Desk replay.",
             "football": " Football is in: Step 2 scoring can start.",
             "challenger": " Men's tennis is complete."}


def settings(progress):
    """Labels, done notes and title: the progress file's own "telegram" block when it has one (props backfill)."""
    t = progress.get("telegram") or {}
    labels = t.get("labels") or {b: name for b, name in LABELS.items() if b in progress["batches"]}
    return labels, t.get("done_notes") or DONE_NOTE, t.get("title") or "OddsPapi backfill"


def line(progress):
    parts = []
    for b, label in settings(progress)[0].items():
        v = progress["batches"][b]
        text = f"{label} {v['pulled']}/{v['listed']}"
        if v.get("failed"):
            text += f" ({v['failed']} failed)"
        parts.append(text)
    return ", ".join(parts)


def decide(progress, state, now):
    """(messages to send, new state)."""
    state, texts = dict(state), []
    labels, notes, title = settings(progress)
    done = set(state.get("done", []))
    for b, label in labels.items():
        v = progress["batches"][b]
        if v["listed"] and v["pending"] == 0 and b not in done:
            texts.append(f"{title}: {label} done ({v['pulled']} pulled, {v['failed']} failed).{notes.get(b, '')}")
            done.add(b)
    state["done"] = sorted(done)
    if done >= set(labels):
        return texts, state  # Everything is in: no more hourly progress messages.
    last = state.get("last_progress")
    if last is None or now - datetime.fromisoformat(last) >= timedelta(minutes=60):
        texts.append(f"{title} {now.strftime('%H:%M')} UK: {line(progress)}")
        state["last_progress"] = now.isoformat()
    state["done"] = sorted(done)
    return texts, state


def send(token, chat, text):
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat, "text": text}, timeout=20)
        ok = r.status_code == 200
    except requests.RequestException:
        ok = False
    if not ok:
        print("Telegram message not sent")
    return ok


def main(argv=None):
    root = Path((argv or sys.argv[1:])[0])
    token, chat = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", ""), os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "")
    if not token or not chat or not (root / "progress.json").exists():
        return
    progress = json.loads((root / "progress.json").read_text())
    file = root / "notify.json"
    state = json.loads(file.read_text()) if file.exists() else {}
    texts, new = decide(progress, state, datetime.now(timezone.utc))
    if all(send(token, chat, t) for t in texts):
        file.write_text(json.dumps(new, indent=1))


if __name__ == "__main__":
    main()
