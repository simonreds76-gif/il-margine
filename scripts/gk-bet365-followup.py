"""One Bet365 follow-up message for each open GK pick, once the Bet365 keeper price is read.

GK picks (GK saves v1 and GK Saves Fable 5.2) usually go out the day before, at Grosvenor's
price. The Bet365 keeper ladder is read from MoviOdds' per-match feed only in the last
160 minutes before kickoff (budget), so the first alert rarely has it. When a fresh Bet365
price for the same match and line is on file, this sends one short follow-up. It is shown
as unconfirmed (check bet365.com) until the spot-check gate passes, and it never changes the
tracked price, the edge or the record.

    python scripts/gk-bet365-followup.py        # needs the ops Telegram bot; sends nothing new twice
"""
from __future__ import annotations

import csv
import importlib.util
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SAVES = ROOT / "data/goalkeeper-saves"
HELD = SAVES / "bet365-unconfirmed-latest.json"
V1 = SAVES / "gk-saves-v1-shadow-signals.csv"
FABLE = SAVES / "gk-saves-fable-shadow.csv"
STATE = SAVES / "gk-bet365-followup-state.json"
MAX_AGE = timedelta(hours=12)  # the scorer collector's saved reads can be up to 12 hours old
LONDON = ZoneInfo("Europe/London")


def when(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return moment if moment.tzinfo else None
    except (TypeError, ValueError):
        return None


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def person(value):
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z]+", text)


def same_keeper(a, b):
    left, right = person(a), person(b)
    return bool(left and right) and (left == right or left[-1] == right[-1])


def read_csv(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))
    except OSError:
        return []


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def picks(v1_rows, fable_rows):
    """Open picks in one shape: key, model name, event, kickoff, keeper, line, book, price, team contract."""
    for r in v1_rows:
        if str(r.get("status") or "").lower() == "pending" and str(r.get("side") or "over").lower() == "over":
            yield dict(key="v1|" + str(r.get("signal_id")), model="GK saves v1", event=str(r.get("event_id") or ""),
                       kickoff=when(r.get("kickoff_at")), keeper=r.get("goalkeeper") or "", line=number(r.get("line")),
                       book=r.get("bookmaker") or "", price=number(r.get("odds_decimal")),
                       team=str(r.get("contract_scope") or "").startswith("team_goalkeeper_"),
                       match=f"{r.get('home_team', '')} v {r.get('away_team', '')}")
    for r in fable_rows:
        if str(r.get("result") or "").lower() == "pending":
            yield dict(key="fable|" + str(r.get("pick_id")), model="GK Saves Fable 5.2", event=str(r.get("event_id") or ""),
                       kickoff=when(r.get("kickoff_utc")), keeper=r.get("goalkeeper") or "", line=number(r.get("line")),
                       book=r.get("bookmaker") or "", price=number(r.get("book_odds")), team=False,
                       match=str(r.get("match") or "").replace(" vs ", " v "))


def followups(v1_rows, fable_rows, held, state, now):
    """(messages, new state). One message per pick, ever."""
    state = dict(state)
    messages = []
    for p in picks(v1_rows, fable_rows):
        if p["key"] in state or not p["kickoff"] or p["kickoff"] <= now or p["line"] is None:
            continue
        fresh = {}
        for q in held:
            captured = when(q.get("captured_at"))
            if (str(q.get("event_id")) != p["event"] or number(q.get("line")) != p["line"]
                    or str(q.get("side") or "over").lower() != "over" or not captured
                    or not timedelta(0) <= now - captured <= MAX_AGE):
                continue
            if not p["team"] and not same_keeper(p["keeper"], q.get("player")):
                continue
            name = str(q.get("player") or "").strip()
            if name not in fresh or captured > fresh[name][0]:
                fresh[name] = (captured, number(q.get("odds_decimal")))
        fresh = {n: v for n, v in fresh.items() if v[1]}
        if not fresh:
            continue
        local = p["kickoff"].astimezone(LONDON)
        head = f"GK Bet365 check | {p['match']}\n{p['keeper']} over {p['line']:g} saves"
        if p["team"]:
            listed = ", ".join(f"{n} {v[1]:.2f}" for n, v in sorted(fresh.items(), key=lambda item: -item[1][1]))
            body = (f"Bet365 named keepers over {p['line']:g}: {listed}\n"
                    "MoviOdds feed, not confirmed: check bet365.com and which keeper starts before betting")
        else:
            read, price = next(iter(fresh.values()))
            body = (f"Bet365 {price:.2f} (read {read.astimezone(LONDON):%H:%M} UK) on the MoviOdds feed, "
                    "not confirmed: check bet365.com before betting")
        tracked = f"Tracked: {p['book']} {p['price']:.2f} ({p['model']})" if p["price"] else f"Tracked: {p['model']}"
        messages.append(f"{head}\n{body}\n{tracked}, kick-off {local.day} {local:%b %H:%M} UK")
        state[p["key"]] = now.isoformat()
    return messages, state


def run(held_path=HELD, v1_path=V1, fable_path=FABLE, state_path=STATE, now=None, send=None):
    now = now or datetime.now(timezone.utc)
    try:
        held = json.loads(Path(held_path).read_text(encoding="utf-8")).get("rows", [])
    except (OSError, ValueError, AttributeError):
        held = []
    try:
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    messages, new_state = followups(read_csv(v1_path), read_csv(fable_path), held, state, now)
    for text in messages:
        send(text)
    # Forget picks whose kickoff is long gone so the file stays small.
    cutoff = (now - timedelta(days=3)).isoformat()
    new_state = {k: v for k, v in new_state.items() if v >= cutoff}
    Path(state_path).write_text(json.dumps(new_state, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return len(messages)


def telegram_sender():
    spec = importlib.util.spec_from_file_location("gk_followup_shots", ROOT / "scripts/team-shots-fable-shadow.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "scripts"))
    spec.loader.exec_module(module)
    return module.telegram


def main():
    sent = run(send=telegram_sender())
    print(f"GK Bet365 follow-ups sent: {sent}")


if __name__ == "__main__":
    main()
