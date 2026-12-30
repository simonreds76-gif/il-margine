"""Save Bet365 prices from OddsDirect into the private copy with budgeted restart discovery, a few requests at a time.

For every listed match of the chosen competitions that kicks off within seven days, the whole prices answer is
saved with the time it was read: once a day earlier in the week (from 06:00 UTC), then three times in the last
two days: the evening before when corners and team shots go up (17:00 to 22:00 UTC), on the morning of the
match from 07:30 UTC (the prices to bet from), and after line-ups (75 to 30 minutes before kick-off). Closing
prices are not collected: nothing is read in the last half hour.

Matches of the five leagues the team shots model covers get up to three more reads (Simone, 30 Dec 2026), each timed
just before a model scan: late the evening before (from 21:15 UTC), midday (from 11:30) and afternoon (from 15:30)
of the match day. Never within two hours of the last read, never inside 90 minutes of kick-off, and they stop
at 85% of the day's or month's budget so the three reads above always go through.

The provider's history is closed on the trial, so the history is built here by reading. Requests are counted in
a small ledger: a cap per run, per day and per month. The provider's own allowance count is written down on
every answer for information only (it has read 0 while requests were still answered) and holds nothing back.
The real limit is a refusal (HTTP 429 or 403): the run ends there and nothing is asked until the time the
provider names, or a quarter of an hour that doubles with each refusal in a row when it names none. The daily
saves stop early enough to leave part of the day's and the month's budget for the saves of the last two days.
Prints totals and market types only, never a key or a price.

A second small file holds only the match and team count markets (corners, shots) of the latest save of each
coming match, with no player prices, for the public models to read.

A third small file holds only the latest anytime goalscorer price of each player of each coming top-five-league
match, for the Fair Odds Lab board to show as Bet365: no first or last scorer, no other market and no history.
A match the board can already show (four days ahead or nearer) with no scorer prices on file is read once more,
no sooner than six hours after its last read, until they are up.
"""
import argparse
import gzip
import hashlib
import math
from statistics import median
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

BASE = "https://oddsdirect.dev/api"
COMPETITIONS = {"England Premier League": "epl", "Spain La Liga": "la-liga", "Italy Serie A": "serie-a",
                "Germany Bundesliga I": "bundesliga", "France Ligue 1": "ligue-1", "UEFA Champions League": "champions-league"}
COUNT_KEYS = ("total_corners", "total_shots", "total_shots_on_target")
BOARD_LEAGUES = ("epl", "la-liga", "serie-a", "bundesliga", "ligue-1")     # the leagues on the Fair Odds Lab board
SCORER_KEY, SCORER_MARKET = "player_goals", "anytime goalscorer"
SCORERS_AHEAD, SCORERS_EVERY = timedelta(days=4), timedelta(hours=6)
URGENT = ("morning", "lineups")
EXTRA = ("midday", "afternoon", "evening")
EXTRA_SHARE, EXTRA_GAP = 0.85, timedelta(hours=2)
ORDER = ("morning", "lineups", *EXTRA, "open", "scorers", "early")
HELD_BACK = ("early", "scorers")       # these wait when the budget kept for the last two days is reached
DAYS_AHEAD = 7
CLOSED = timedelta(minutes=30)         # the last half hour before kick-off: nothing is asked for and nothing is kept
REFUSALS = (429, 403)
FIRST_WAIT, LONGEST_UNNAMED_WAIT = 900, 6 * 3600
EARLY_DAY_SHARE, EARLY_MONTH_SHARE = 0.7, 0.85
LIST_EVERY = timedelta(hours=24)
COMPETITIONS_EVERY = timedelta(days=7)
LONGEST_WAIT = 48 * 3600


PRIORITY = ("epl", "championship", "champions-league")
CHAMPIONSHIP = {"england championship", "england the championship", "england efl championship",
                "england league championship", "england championship league"}
RESTARTS = ("throw_ins", "free_kicks", "goal_kicks")
DISCOVERY_PER_RUN = 6
DISCOVERY_PER_DAY = 32
DISCOVERY_PER_MONTH = 520


def league_path(name):
    """No provider text in paths for newly discovered competitions."""
    if name in COMPETITIONS:
        return COMPETITIONS[name]
    if " ".join(name.casefold().split()) in CHAMPIONSHIP:
        return "championship"
    return "other-" + hashlib.sha256(name.encode()).hexdigest()[:16]


def rank(name):
    code = league_path(name)
    return PRIORITY.index(code) if code in PRIORITY else 3


def observe_restarts(index, fixture, when, rows):
    """One record per successful board read, including a board without a restart.
    Keep prices and individual lines in their original compressed private snapshot.
    """
    ko, at = parse(fixture["kickoff"]), parse(when)
    if not ko or not at or at >= ko:
        return
    markets = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("period") != "ft" or row.get("suspended") or row.get("player"):
            continue
        if row.get("team") not in (None, "", "home", "away") or row.get("name") not in ("Over", "Under"):
            continue
        if isinstance(row.get("odds"), bool) or isinstance(row.get("line"), bool):
            continue
        try:
            price, line = float(row["odds"]), float(row["line"])
        except (TypeError, KeyError, ValueError):
            continue
        if not (1 < price < math.inf and 0 <= line < math.inf):
            continue
        field = str(row.get("market_key") or "").removeprefix("total_")
        if field in RESTARTS:
            markets.add(field)
    fixtures = index.setdefault(fixture["competition"], {})
    identity = str(fixture["fixture_id"]) + "@" + stamp(ko)
    fixtures.setdefault(identity, {})[stamp(at)] = sorted(markets)


def restart_report(index):
    """First seen per fixture and market, never a claim of exact book opening time."""
    result = {}
    for name, fixtures in index.items():
        record = {"fixtures_read": len(fixtures)}
        for market in RESTARTS:
            leads, bounded, later = [], 0, 0
            for tag, snapshots in fixtures.items():
                hits = sorted(t for t, offers in snapshots.items() if market in offers)
                if hits:
                    ko = parse(tag.rsplit("@", 1)[1])
                    leads.append((ko - parse(hits[0])).total_seconds() / 3600)
                    bounded += int(min(snapshots) < hits[0])
                    later += int(len(hits) > 1)
            record[market] = dict(fixtures=len(leads), bounded=bounded, with_later=later,
                                  min_hours=round(min(leads), 2) if leads else None,
                                  median_hours=round(median(leads), 2) if leads else None,
                                  max_hours=round(max(leads), 2) if leads else None)
        result[name] = record
    return result


def restart_pending(state, now):
    """Coverage gaps among the most recent fixture lists, including missed windows."""
    status = {}
    for group in ("ids", "other"):
        for name in state["competitions"].get(group, {}):
            status[name] = dict(listed_at=state["lists"].get(name), fixtures=0, unread=0, missed=0)
    for item in state["fixtures"].values():
        row = status.setdefault(item["competition"], dict(listed_at=None, fixtures=0, unread=0, missed=0))
        row["fixtures"] += 1
        if not any(snapshot.get("file") for snapshot in item["captures"]):
            row["unread"] += 1
            row["missed"] += int(parse(item["kickoff"]) <= now + CLOSED)
    return status


def replay_restarts(out):
    """Offline only. Run on a full private checkout to include pre-upgrade history."""
    index = {}
    for file in sorted((out / "captures").glob("*/*/*/*.json.gz")):
        with gzip.open(file, "rt", encoding="utf-8") as stream:
            item = json.load(stream)
        observe_restarts(index, item["fixture"], item["captured_at"], item["rows"])
    return restart_report(index)


class Stop(Exception):
    """The run has to end now; the reason is the message."""


class Missing(Exception):
    """The provider has no such page for this match."""


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def wait_seconds(value, now):
    """A Retry-After header as seconds from now: it comes as a number or as a date."""
    text = str(value or "").strip()
    if text.isdigit():
        return int(text)
    try:
        return max(0, int((parsedate_to_datetime(text) - now).total_seconds()))
    except (TypeError, ValueError):
        return None


def sides(fixture):
    """(home, away) from the fixture's own fields, or from its 'Home v Away' name."""
    names = []
    for side in ("home", "away"):
        value = fixture.get(side) or fixture.get(side + "_team")
        names.append(str((value.get("name") if isinstance(value, dict) else value) or "").strip())
    if all(names):
        return names[0], names[1]
    for joiner in (" v ", " vs "):
        parts = str(fixture.get("name") or "").split(joiner)
        if len(parts) == 2 and all(part.strip() for part in parts):
            return parts[0].strip(), parts[1].strip()
    return "", ""


def slot_due(kickoff, captures, now, scorers_missing=False, extra=False):
    """Which save this match is owed now, or None: early (one a day), then open, morning and lineups.

    `scorers_missing`: a board match with no scorer prices on file. Where no other save is owed it is read again
    ("scorers") once it is four days ahead or nearer, six hours or more after its last read.
    `extra`: a match of the five leagues, which also gets the evening, midday and afternoon reads."""
    slot = _slot_due(kickoff, captures, now) or (_extra_due(kickoff, captures, now) if extra else None)
    if slot or not scorers_missing or not timedelta(minutes=90) < kickoff - now <= SCORERS_AHEAD:
        return slot
    last = max((parse(item["at"]) for item in captures if parse(item["at"])), default=None)
    return "scorers" if last is None or now - last >= SCORERS_EVERY else None


def _slot_due(kickoff, captures, now):
    if now >= kickoff - CLOSED or kickoff - now > timedelta(days=DAYS_AHEAD):
        return None                      # closing prices are not collected, and nothing is read near kick-off
    done = {item["slot"] for item in captures}
    if now >= kickoff - timedelta(minutes=75):
        return None if "lineups" in done else "lineups"
    if now >= kickoff - timedelta(minutes=90):
        return None
    match_day = kickoff.replace(hour=0, minute=0, second=0, microsecond=0)
    if now >= match_day + timedelta(hours=7, minutes=30):
        return None if "morning" in done else "morning"          # the prices to bet from, fresh for the first model scan
    if now >= match_day - timedelta(hours=7):
        # The evening before, when corners and team shots go up: 17:00 to 22:00 UTC, while the model scans
        # still run (they take no price older than three hours; a save in the night would be stale by morning).
        return "open" if "open" not in done and now < match_day - timedelta(hours=2) else None
    # Earlier in the week: one save a day, so the price history the provider does not give builds up by reading.
    if now.hour >= 6 and not any(str(item["at"])[:10] == now.strftime("%Y-%m-%d") for item in captures):
        return "early"
    return None


def _extra_due(kickoff, captures, now):
    """The added reads: from the time a slot opens until the next one does, once each."""
    match_day = kickoff.replace(hour=0, minute=0, second=0, microsecond=0)
    if match_day - timedelta(hours=2, minutes=45) <= now < match_day - timedelta(hours=2):
        slot = "evening"
    elif match_day + timedelta(hours=11, minutes=30) <= now < match_day + timedelta(hours=15, minutes=30):
        slot = "midday"
    elif now >= match_day + timedelta(hours=15, minutes=30):
        slot = "afternoon"
    else:
        return None
    last = max((parse(item["at"]) for item in captures if parse(item["at"])), default=None)
    if now >= kickoff - timedelta(minutes=90) or slot in {item["slot"] for item in captures} or (last and now - last < EXTRA_GAP):
        return None
    return slot


def read_json(path, default):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1) + "\n", "utf-8")


def write_gz(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
        handle.write(data)


def count_rows(rows):
    """Match and team count prices only: nothing about a player leaves the private copy."""
    return [row for row in rows if isinstance(row, dict) and row.get("market_key") in COUNT_KEYS and not row.get("player")]


def board_league(competition):
    return COMPETITIONS.get(competition) in BOARD_LEAGUES


def scorer_rows(rows):
    """[{name, team, odds}]: the live anytime goalscorer price of every named player, and nothing else."""
    found = []
    for row in rows:
        player = row.get("player") if isinstance(row, dict) else None
        name = str((player.get("name") if isinstance(player, dict) else "") or "").strip()
        odds = row.get("odds") if isinstance(row, dict) else None
        if (not name or row.get("market_key") != SCORER_KEY or str(row.get("market") or "").strip().lower() != SCORER_MARKET
                or row.get("suspended") or isinstance(odds, bool) or not isinstance(odds, (int, float)) or not odds > 1):
            continue
        found.append({"name": name, "team": row.get("team") if row.get("team") in ("home", "away") else "", "odds": odds})
    return found


def run(get, out, clock, max_requests=40, daily_budget=260, monthly_budget=4000, *, widen=False):
    now = clock()
    state_path, ledger_path, counts_path = out / "state" / "fixtures.json", out / "state" / "usage.json", out / "state" / "counts.json"
    scorers_path = out / "state" / "scorers.json"
    scorers = {str(item["fixture_id"]): item for item in read_json(scorers_path, {"fixtures": []})["fixtures"]}
    state = read_json(state_path, {"competitions": {}, "lists": {}, "fixtures": {}})
    ledger = read_json(ledger_path, {"days": {}, "months": {}, "runs": []})
    counts = {str(item["fixture_id"]): item for item in read_json(counts_path, {"fixtures": []})["fixtures"]}
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    spent_day, spent_month = int(ledger["days"].get(day, 0)), int(ledger["months"].get(month, 0))
    report = {"requests": 0, "saved": 0, "missed": 0, "late": 0, "prices": 0, "slots": {}, "listed": 0, "stopped": "finished",
              "allowance_left": None, "allowance_limit": None, "allowance_at_start": None, "retry_after": None}
    keys, refused, changed = set(), [False], [False]

    restart_path = out / "state" / "restart-observations.json"
    index = read_json(restart_path, {}) if widen else {}
    discovery = ledger.setdefault("discovery", {}) if widen else {}
    extra = False
    extra_calls = 0

    def ask(path, **params):
        nonlocal extra_calls
        if extra:
            if (extra_calls >= DISCOVERY_PER_RUN or discovery.get(day, 0) >= DISCOVERY_PER_DAY
                    or discovery.get(month, 0) >= DISCOVERY_PER_MONTH
                    or spent_day + report["requests"] >= daily_budget * EARLY_DAY_SHARE
                    or spent_month + report["requests"] >= monthly_budget * EARLY_MONTH_SHARE):
                raise Stop("discovery budget")
            if report["requests"] >= max_requests:
                raise Stop("cap")
            extra_calls += 1
            for period in (day, month):
                discovery[period] = discovery.get(period, 0) + 1
        if report["requests"] >= max_requests:
            raise Stop("cap")
        if spent_day + report["requests"] >= daily_budget:
            raise Stop("daily budget")
        if spent_month + report["requests"] >= monthly_budget:
            raise Stop("monthly budget")
        report["requests"] += 1
        status, body, head = get(path, **params)
        report["allowance_left"], report["allowance_limit"] = head.get("remaining"), head.get("limit")
        if report["allowance_at_start"] is None and status == 200 and head.get("remaining") is not None:
            report["allowance_at_start"] = head["remaining"] + 1
        if status in REFUSALS:               # the real limit: the run ends here and the wait is kept for the next runs
            wait = wait_seconds(head.get("retry_after"), clock())
            report["retry_after"] = wait
            ledger["refusals"] = int(ledger.get("refusals", 0)) + 1
            if wait is None:
                wait = min(FIRST_WAIT * 2 ** (ledger["refusals"] - 1), LONGEST_UNNAMED_WAIT)
            ledger["blocked_until"] = stamp(clock() + timedelta(seconds=min(wait, LONGEST_WAIT)))
            refused[0] = True
            raise Stop(f"refused by the provider (HTTP {status})")
        if status == 404:
            raise Missing(path)
        if status != 200 or not isinstance(body, dict):
            raise Stop(f"refused (HTTP {status})")
        return body

    def pages(path, most, **params):
        rows, cursor = [], None
        for _ in range(most):
            body = ask(path, **({**params, "cursor": cursor} if cursor else params))
            rows += body.get("data") or []
            cursor = (body.get("meta") or {}).get("next_cursor")
            if not cursor:
                return rows
        raise Stop("an answer had more pages than expected")

    def list_fixtures(name, identity):
        last = parse(state["lists"].get(name))
        if last and now - last < LIST_EVERY:
            return
        for row in pages("/football/fixtures", 3, competition_id=identity, limit=100):
            kickoff = parse(row.get("kickoff"))
            if (row.get("status") not in ("scheduled", "unknown", None) or not kickoff or row.get("fixture_id") is None
                    or not now < kickoff <= now + timedelta(days=DAYS_AHEAD + 1)):
                continue
            match_id = str(row["fixture_id"])
            if not match_id or any(not (c.isalnum() or c in "-_") for c in match_id):
                continue
            home, away = sides(row)
            known = state["fixtures"].setdefault(match_id, {"captures": []})
            if known.get("kickoff") != stamp(kickoff):
                known["captures"] = []
            known.update(competition=name, name=row.get("name"), home=home, away=away,
                         kickoff=stamp(kickoff), status=row.get("status"))
            report["listed"] += 1
        state["lists"][name] = stamp(now)
        changed[0] = True

    def refresh_lists():
        listed = state["competitions"]
        age = now - parse(listed["fetched_at"]) if listed.get("fetched_at") else None
        ids = listed.get("ids") or {}
        missing = not set(COMPETITIONS).issubset(ids) or (widen and not any(league_path(n) == "championship" for n in ids))
        if (age is None or (widen and "other" not in listed)
                or age >= (LIST_EVERY if widen else COMPETITIONS_EVERY) or (missing and age >= LIST_EVERY)):
            found = pages("/football/competitions", 10)
            ids, other = {}, {}
            for row in found:
                name = row.get("name")
                if not name or row.get("id") is None:
                    continue
                if name in COMPETITIONS or (widen and league_path(name) == "championship"):
                    ids[name] = row["id"]
                elif widen and row.get("fixtures") != 0:
                    other[name] = row["id"]
            state["competitions"] = {"fetched_at": stamp(now), "ids": ids}
            if widen:
                state["competitions"]["other"] = other
            changed[0] = True
        for name in sorted(ids, key=rank):
            list_fixtures(name, ids[name])

    def discover():
        """Give known offers another read, then rotate across the rest of the catalogue."""
        nonlocal extra
        extra = True
        other = state["competitions"].get("other", {})
        # When several fixtures are pending, protect later snapshots, and let
        # a new competition through before repeating speculative probes.
        save_due(URGENT, secondary=True, offered_only=True)
        rotation = sorted(other, key=lambda n: (state["lists"].get(n, ""), n))
        revisited = False
        for name in rotation:
            last = parse(state["lists"].get(name))
            if last and now - last < LIST_EVERY:
                continue
            try:
                list_fixtures(name, other[name])
            except Missing:
                state["lists"][name] = stamp(now)
                changed[0] = True
                continue
            if not revisited:
                save_due(ORDER, secondary=True)
                revisited = True
            else:
                save_due(ORDER, secondary=True, only=name)
        if not revisited:
            save_due(ORDER, secondary=True)

    def save_due(slots, secondary=False, only=None, offered_only=False):
        due = []
        for identity, fixture in state["fixtures"].items():
            name = fixture["competition"]
            if only and name != only:
                continue
            if (name not in COMPETITIONS and league_path(name) != "championship") != secondary:
                continue
            slot = slot_due(parse(fixture["kickoff"]), fixture["captures"], now,
                            scorers_missing=board_league(fixture.get("competition")) and identity not in scorers,
                            extra=board_league(fixture.get("competition")))
            if widen and not fixture["captures"] and not slot and "early" in slots and (
                    timedelta(minutes=90) < parse(fixture["kickoff"]) - now <= timedelta(days=DAYS_AHEAD)):
                slot = "early"
            if slot in slots:
                seen = any(x.get("restart") for x in fixture["captures"])
                if offered_only and not seen:
                    continue
                priority = (0 if seen else 1) if secondary else rank(name)
                due.append((priority, ORDER.index(slot), fixture["kickoff"], identity, slot))
        for _, _, _, identity, slot in sorted(due):
            fixture = state["fixtures"][identity]
            closes = parse(fixture["kickoff"]) - CLOSED
            if clock() >= closes:             # the queue was built when the run began; the clock is read again here
                continue
            day_spent, month_spent = spent_day + report["requests"], spent_month + report["requests"]
            if slot in EXTRA and (day_spent >= EXTRA_SHARE * daily_budget or month_spent >= EXTRA_SHARE * monthly_budget):
                continue
            if slot in HELD_BACK and day_spent < daily_budget and month_spent < monthly_budget and (
                    day_spent >= EARLY_DAY_SHARE * daily_budget or month_spent >= EARLY_MONTH_SHARE * monthly_budget):
                raise Stop("budget kept for the last two days")
            try:
                rows = pages(f"/football/fixtures/{identity}/odds", 6)
            except Missing:
                fixture["captures"].append({"at": stamp(clock()), "slot": slot, "prices": 0, "keys": [], "missed": True})
                report["missed"] += 1
                changed[0] = True
                continue
            taken = clock()
            if taken >= closes:               # the answer came inside the last half hour: it is not kept
                report["late"] += 1
                continue
            found = sorted({str(row.get("market_key")) for row in rows if isinstance(row, dict) and row.get("market_key")})
            match = {"fixture_id": identity, "competition": fixture["competition"], "name": fixture.get("name"), "home": fixture.get("home"),
                     "away": fixture.get("away"), "kickoff": fixture["kickoff"]}
            file = Path("captures") / league_path(fixture["competition"]) / fixture["kickoff"][:10] / identity / (taken.strftime("%Y%m%dT%H%M%SZ") + ".json.gz")
            write_gz(out / file, {"captured_at": stamp(taken), "slot": slot, "fixture": match, "source": "oddsdirect_bet365", "rows": rows})
            fixture["captures"].append({"at": stamp(taken), "slot": slot, "prices": len(rows), "keys": found, "file": str(file)})
            if widen:
                observe_restarts(index, match, stamp(taken), rows)
                tag = identity + "@" + fixture["kickoff"]
                fixture["captures"][-1]["restart"] = bool(index[fixture["competition"]][tag][stamp(taken)])
            if fixture["competition"] in COMPETITIONS:
                counts[identity] = {**match, "captured_at": stamp(taken), "slot": slot, "rows": count_rows(rows)}
            players = scorer_rows(rows) if board_league(fixture["competition"]) else []
            if players:                  # a read without scorer prices keeps the last ones
                scorers[identity] = {**match, "captured_at": stamp(taken), "players": players}
            keys.update(found)
            report["saved"] += 1
            report["prices"] += len(rows)
            report["slots"][slot] = report["slots"].get(slot, 0) + 1
            changed[0] = True

    try:
        blocked = parse(ledger.get("blocked_until"))
        if blocked and blocked > now:
            raise Stop("waiting after a refusal")
        save_due(URGENT)
        refresh_lists()
        save_due(EXTRA)                   # ahead of the daily saves, which end the run when their share is spent
        save_due(tuple(slot for slot in ORDER if slot not in URGENT + EXTRA))
        if widen:
            discover()
    except Stop as reason:
        report["stopped"] = str(reason)
    except Missing:
        report["stopped"] = "a page was not found"
    finally:
        if report["requests"]:
            ledger["days"][day] = spent_day + report["requests"]
            ledger["months"][month] = spent_month + report["requests"]
            if not refused[0]:
                ledger.pop("blocked_until", None)
                ledger.pop("refusals", None)
            ledger["runs"] = (ledger["runs"] + [{"at": stamp(now), "requests": report["requests"], "saved": report["saved"],
                                                 "allowance_at_start": report["allowance_at_start"], "allowance_left": report["allowance_left"],
                                                 "allowance_limit": report["allowance_limit"], "retry_after": report["retry_after"],
                                                 "stopped": report["stopped"]}])[-800:]
            write_json(ledger_path, ledger)
        if changed[0]:
            old = stamp(now - timedelta(days=2))
            state["fixtures"] = {identity: fixture for identity, fixture in state["fixtures"].items() if fixture["kickoff"] >= old}
            write_json(state_path, state)
            if widen:
                write_json(restart_path, index)
                write_json(out / "state" / "restart-coverage.json", restart_report(index))
                write_json(out / "state" / "restart-pending.json", restart_pending(state, clock()))
            write_json(counts_path, {"generated_at": stamp(clock()), "source": "oddsdirect_bet365", "bookmaker": "Bet365",
                                     "fixtures": sorted((item for item in counts.values() if item["kickoff"] > stamp(now - timedelta(hours=3))),
                                                        key=lambda item: (item["kickoff"], str(item["fixture_id"])))})
            write_json(scorers_path, {"generated_at": stamp(clock()), "source": "oddsdirect_bet365", "bookmaker": "Bet365",
                                      "market": "anytime_goalscorer",
                                      "fixtures": sorted((item for item in scorers.values() if item["kickoff"] > stamp(now)),
                                                         key=lambda item: (item["kickoff"], str(item["fixture_id"])))})
    if widen:
        report["discovery_requests"] = extra_calls
    report.update(spent_today=spent_day + report["requests"], spent_month=spent_month + report["requests"],
                  blocked_until=ledger.get("blocked_until"), market_keys=sorted(keys),
                  matches_known=sum(1 for fixture in state["fixtures"].values() if parse(fixture["kickoff"]) > now))
    return report


def provider(key, pause=time.sleep):
    def get(path, **params):
        pause(1.2)
        reply = requests.get(BASE + path, params=params, headers={"X-API-Key": key, "User-Agent": "IlMargineResearch/1.0"},
                             timeout=40, allow_redirects=False)
        number = lambda name: int(reply.headers[name]) if str(reply.headers.get(name, "")).isdigit() else None
        try:
            body = reply.json()
        except ValueError:
            body = None
        return reply.status_code, body, {"remaining": number("X-RateLimit-Remaining"), "limit": number("X-RateLimit-Limit"),
                                         "retry_after": reply.headers.get("Retry-After")}
    return get


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-requests", type=int, default=40)
    parser.add_argument("--daily-budget", type=int, default=260)
    parser.add_argument("--monthly-budget", type=int, default=4000)
    parser.add_argument("--restart-report", action="store_true", help="Read saved files only. No API calls.")
    args = parser.parse_args()
    if args.restart_report:
        print(json.dumps(replay_restarts(args.out), indent=2, sort_keys=True))
        return
    key = (os.environ.get("ODDSDIRECT_API_KEY") or "").strip()
    if not key:
        sys.exit("No OddsDirect key in the environment")
    try:
        report = run(provider(key), args.out, lambda: datetime.now(timezone.utc), args.max_requests,
                     args.daily_budget, min(args.monthly_budget, 4000), widen=True)
    except requests.RequestException as problem:
        sys.exit(f"The capture failed: {type(problem).__name__}")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
