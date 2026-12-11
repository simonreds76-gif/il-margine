"""Bet365 keeper saves ladders from the scorer collector's saved per-match reads.

The scorer collector (moviodds_scorer_prices.py) reads every board match's full Bet365
props from MoviOdds twice a day, then every 2 hours on match day, and saves them to the
private archive (prices/moviodds-bet365-props/<day>/). The GK job reads the latest saved
ladder for each target match, so the first GK alert can show Bet365 next to Grosvenor
without another MoviOdds request.

Shown only: proof version moviodds_snapshot_v1 is never a counted price (see
goalkeeper_quote_integrity). Each keeper's whole ladder must hold together (N+ on
handicap N-0.5, prices rising every rung) or that keeper is left out.
"""
from __future__ import annotations

import copy
import gzip
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from football_grosvenor import target_competition, team_key
from goalkeeper_quote_integrity import SNAPSHOT_VERSION

SOURCE = "moviodds_bet365_snapshot"
GROUP = "177703"
MAX_AGE = timedelta(hours=12)
LEAGUES = {"epl": "england-premier-league", "serie-a": "italy-serie-a", "la-liga": "spain-la-liga",
           "bundesliga": "germany-bundesliga", "ligue-1": "france-ligue-1"}


def when(value):
    text = str(value or "").replace("Z", "+00:00")
    if "." in text:  # MoviOdds stamps can carry nanoseconds
        head, tail = text.split(".", 1)
        digits = len(tail) - len(tail.lstrip("0123456789"))
        text = head + "." + tail[:min(digits, 6)] + tail[digits:]
    try:
        moment = datetime.fromisoformat(text)
        return moment if moment.tzinfo else None
    except ValueError:
        return None


def latest_snapshots(folder, now):
    """{fixture_id: snapshot} with a keeper market polled in the last 12 hours, before kickoff."""
    found = {}
    for day in {(now - timedelta(days=1)).date().isoformat(), now.date().isoformat()}:
        for path in sorted((Path(folder) / day).glob("*.json.gz")):
            try:
                snap = json.loads(gzip.decompress(path.read_bytes()))
            except (OSError, ValueError):
                continue
            polled = when(((snap.get("groups") or {}).get(GROUP) or {}).get("polled_at"))
            kickoff = when(snap.get("kickoff_utc"))
            if (not polled or not kickoff or (snap.get("groups") or {}).get(GROUP, {}).get("stale")
                    or not timedelta(0) <= now - polled <= MAX_AGE or kickoff <= now):
                continue
            old = found.get(str(snap.get("fixture_id")))
            if not old or when(old["groups"][GROUP]["polled_at"]) < polled:
                found[str(snap.get("fixture_id"))] = snap
    return found


def ladders(snap):
    """{player: [(line, price, sel_id)]} for keepers whose whole ladder holds together; and how many keepers were dropped."""
    fields = snap.get("fields") or []
    rungs, broken = {}, set()
    for raw in snap.get("quotes") or []:
        q = dict(zip(fields, raw))
        if str(q.get("group_id")) != GROUP or q.get("suspended"):
            continue
        player = str(q.get("line") or "").strip()
        milestone = re.fullmatch(r"([1-9]\d*)\+", str(q.get("side") or ""))
        price = q.get("odds")
        if not player:
            continue
        line = int(milestone[1]) - .5 if milestone else None
        try:
            ok = (line is not None and isinstance(price, (int, float)) and not isinstance(price, bool) and price > 1
                  and (q.get("handicap") is None or float(q["handicap"]) == line))
        except (TypeError, ValueError):
            ok = False
        if not ok:
            broken.add(player)
            continue
        rungs.setdefault(player, []).append((line, float(price), str(q.get("sel_id") or "")))
    good, dropped = {}, 0
    for player, items in rungs.items():
        items.sort()
        if player in broken or any(a[0] == b[0] or a[1] >= b[1] for a, b in zip(items, items[1:])):
            dropped += 1
            continue
        good[player] = items
    dropped += sum(1 for p in broken if p not in rungs)
    return good, dropped


def matches(snap, target):
    return (LEAGUES.get(snap.get("league")) == target_competition(target)
            and when(snap.get("kickoff_utc")) == when(target.get("date") or target.get("startTime"))
            and team_key(snap.get("home_team")) == team_key(target.get("home"))
            and team_key(snap.get("away_team")) == team_key(target.get("away")))


def add_to_payload(payload, targets, folder, now):
    """Add a display-only Bet365 'Player Saves' market to each target event with a saved ladder."""
    result = copy.deepcopy(payload)
    health = {"events_with_saved_ladder": 0, "ladders_dropped": 0, "source": SOURCE}
    if not folder or not Path(folder).is_dir():
        health["status"] = "NO_SNAPSHOT_FOLDER"
        return result, health
    snaps = latest_snapshots(folder, now)
    for target in targets:
        found = [s for s in snaps.values() if matches(s, target)]
        if len(found) != 1:
            continue
        event = next((e for e in result if str(e.get("id")) == str(target["id"])), None)
        if event is None:
            event = {**copy.deepcopy(target), "bookmakers": {}}
            result.append(event)
        books = event.setdefault("bookmakers", {})
        if any(m.get("name") == "Player Saves" for m in books.get("Bet365", [])):
            continue  # this run's own live read wins
        snap = found[0]
        good, dropped = ladders(snap)
        health["ladders_dropped"] += dropped
        if not good:
            continue
        polled = snap["groups"][GROUP]["polled_at"]
        odds = []
        for player, items in good.items():
            for line, price, sel in items:
                proof = {"version": SNAPSHOT_VERSION, "site": "com", "fixture_id": str(snap["fixture_id"]),
                         "event_id": str(target["id"]), "sel_id": sel, "player": player, "line": line,
                         "odds_decimal": round(price, 4), "polled_at": polled, "read_at": snap.get("read_at")}
                odds.append({"label": player, "hdp": line, "over": price,
                             "quote_verification": json.dumps(proof, separators=(",", ":"))})
        books.setdefault("Bet365", []).append({"name": "Player Saves", "odds": odds, "source": SOURCE,
                                              "source_event_id": str(snap["fixture_id"]), "captured_at": polled,
                                              "settlement_policy": "bet365_named_nonstarter_void_v1; standard_no_promotional_replacement"})
        health["events_with_saved_ladder"] += 1
    health["status"] = "OK"
    return result, health
