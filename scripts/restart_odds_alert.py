"""Tell the private ops chat when Bet365's throw-in, goal kick and free kick odds stop being saved.

Reads only the state files the Bet365 price capture has just written. No odds requests. A capture that fails is already
reported; this covers the one that succeeds and saves none of these markets, because the feed renamed or dropped them.
Every Premier League match has had all three within two days of kick-off, so a gap there is a real one.
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from oddsdirect_capture import RESTARTS, parse, read_json, write_json

LEAGUE = "England Premier League"
KNOWN = (LEAGUE, "England EFL Cup")        # leagues where Bet365 already had them on 26 Dec 2026
WORDS = {"throw_ins": "throw-in", "goal_kicks": "goal kick", "free_kicks": "free kick"}
IN_A_ROW = 3
OPEN_BY = timedelta(hours=48)              # Bet365 has had them up by then for every match so far
READ_BY = timedelta(hours=12)              # a match still unread this close to kick-off is a gap too
LOOK_BACK = timedelta(days=21)


def words(markets, last="and"):
    names = [WORDS[m] for m in WORDS if m in markets]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {last} " + names[-1]


def due_matches(index, fixtures, now):
    """[(kick-off, markets in the last read)], oldest first, for matches where the markets should be up."""
    rows = {}
    for number, item in fixtures.items():
        ko = parse(item.get("kickoff"))
        if item.get("competition") == LEAGUE and ko and now - LOOK_BACK <= ko <= now + READ_BY:
            rows[str(number)] = (ko, set())
    for tag, reads in index.get(LEAGUE, {}).items():
        number, kickoff = tag.rsplit("@", 1)
        ko = parse(kickoff)
        late = [t for t in reads if ko - parse(t) <= OPEN_BY]
        if late and ko >= now - LOOK_BACK:
            rows[number] = (ko, set(reads[max(late)]))
    return sorted(rows.values(), key=lambda row: row[0])


def decide(index, fixtures, state, now):
    """(messages to send, new state)."""
    texts, state = [], dict(state)
    recent = due_matches(index, fixtures, now)
    if recent:
        told, last = set(state.get("missing", [])), recent[-IN_A_ROW:]
        gone = {m for m in RESTARTS if len(last) == IN_A_ROW and not any(m in seen for _, seen in last)}
        back = {m for m in told if m in recent[-1][1]}
        if gone - told:
            texts.append(f"no {words(gone, 'or')} odds from Bet365 were saved for the last {IN_A_ROW} Premier League matches. "
                         "The feed may have renamed or dropped them. Claude should check the Bet365 price capture.")
        if back:
            texts.append(f"Bet365 {words(back)} odds are back for the Premier League.")
        state["missing"] = sorted((told | gone) - back)
    leagues = set(state.get("leagues", KNOWN))
    for league in sorted(set(index) - leagues):
        found = {m for reads in index[league].values() for markets in reads.values() for m in markets}
        if found:
            texts.append(f"Bet365 now has {words(found)} odds in a new league: {league}. We are saving them.")
            leagues.add(league)
    state["leagues"] = sorted(leagues)
    return texts, state


def telegram(text):
    data = urllib.parse.urlencode({"chat_id": os.environ["OPS_ALERT_TELEGRAM_CHAT_ID"].strip(), "text": text}).encode()
    try:
        url = f"https://api.telegram.org/bot{os.environ['OPS_ALERT_TELEGRAM_BOT_TOKEN'].strip()}/sendMessage"
        with urllib.request.urlopen(url, data=data, timeout=15) as response:
            return json.load(response).get("ok") is True
    except (OSError, ValueError) as problem:
        print(f"Telegram send failed: {type(problem).__name__}")     # never the address: it holds the token
        return False


def run(out, send, now):
    folder = Path(out) / "state"
    path = folder / "restart-alert.json"
    before = read_json(path, {})
    texts, after = decide(read_json(folder / "restart-observations.json", {}),
                          read_json(folder / "fixtures.json", {}).get("fixtures", {}), before, now)
    if texts and not send("Il Margine ops: " + "\n".join(t[0].upper() + t[1:] for t in texts)):
        print("::warning::The restart odds message did not go out. The next run tries again.")
        return
    if after != before:
        write_json(path, after)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out, telegram, datetime.now(timezone.utc))
