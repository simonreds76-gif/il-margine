"""List the leading foul committers in upcoming matches assigned to high-booking referees."""
import argparse
import json
from collections import Counter, deque
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite, sqrt
import os
from pathlib import Path
import re
from time import monotonic, sleep
from zoneinfo import ZoneInfo

import requests
from johnny_cards_calendar import CLOSED, ROW, senior_fixture
from statshub_daily_contracts import LEAGUES, PLAYER_PRICE_MIN, identity, norm, price_floor
from statshub_daily_io import Provider, RemoteError, Store, ToolUnavailable, http, payload, telegram_private

UK = ZoneInfo("Europe/London")
UTC = timezone.utc
MIN_REF_GAMES = 10
MIN_YELLOWS = 4.0
MIN_MINUTES = 270
PREFIX = "referee-bookings/v1"
SCREEN_VERSION = 2
DIGEST_VERSION = 4
DAILY_READ_LIMIT = 300
COVERAGE_REVISION = 1
UNPRICED = "no fresh player booking odds returned"
MARKET_UNKNOWN = "player booking market check incomplete"


def booking_query(reader, games, page, players=None):
    filters = {"players":players,"lineupFilterType":"predicted"} if players is not None else {
        "lineupFilterType":"all","sortColumn":"oddsValue","sortDirection":"desc"}
    return reader.read("getPropScreener", games=games, statTypes=["yellowCards"], type="over",
                       hitRateFrom=0, hitRateTo=100, oddsFrom=1.01, oddsTo=1000, includeStale=False,
                       useSupersub=False, pageSize=40, page=page, **filters)


def priced_booking(row):
    odds, book = row.get("bestOdds"), row.get("bestBookmakerName")
    return ((row.get("statType"),row.get("oddsType"),row.get("line")) == ("yellowCards","over",0.5)
            and bool(identity(row.get("playerId"))) and type(odds) in (int,float)
            and isfinite(odds) and odds>1 and isinstance(book,str) and bool(book.strip()))


def screen_markets(reader, fixtures):
    """Find a named bookmaker and a player booking price before doing any individual research."""
    upcoming = [f for f in fixtures if not f.get("carried") and datetime.fromisoformat(f["ko"])>datetime.now(UTC)]
    end = reader.calls + (reader.max_reads-reader.calls)//2
    queue = deque()
    for i in range(0,len(upcoming),10):
        batch = {identity(f["id"]):f for f in upcoming[i:i+10]}
        for f in batch.values():
            f["bookingMarket"] = "unknown"
        queue.append((batch,1,set(),None))
    while queue and not reader.stopped and reader.calls<end and monotonic()<reader.deadline:
        batch,page,seen,total = queue.popleft()
        try:
            doc = booking_query(reader,[f["id"] for f in batch.values()],page)
            rows, info = doc.get("data"), doc.get("pagination") or {}
            count = info.get("totalCount")
            if (not isinstance(rows,list) or info.get("currentPage")!=page or type(count) is not int or count<0
                    or type(info.get("hasNextPage")) is not bool or (total is not None and count!=total)):
                continue
            valid = True
            before = len(seen)
            for item in rows:
                row = {**(doc.get("everyRow") or {}),**item}
                f = batch.get(identity(row.get("matchId")))
                if not f or not identity(row.get("playerId")) or not row.get("statType") or not row.get("oddsType") or row.get("line") is None:
                    valid = False
                    continue
                key = (identity(row["matchId"]),identity(row["playerId"]),row["statType"],row["oddsType"],row["line"])
                seen.add(key)
                if priced_booking(row):
                    if norm(row.get("teamName")) not in (norm(f["home"]),norm(f["away"])):
                        valid = False
                        continue
                    f["bookingMarket"] = "priced"
                    # Keep the exact row the market check already paid for. The
                    # player stage independently verifies the starter and team.
                    if row.get("playerName") and (row.get("inPredictedLineup") or row.get("inConfirmedLineup")):
                        pid = identity(row["playerId"])
                        f.setdefault("bookingRows", {})[pid] = dict(
                            player=row["playerName"], team=row["teamName"], odds=row["bestOdds"],
                            book=row["bestBookmakerName"], observed=datetime.now(UTC).isoformat())
            if not valid or all(f["bookingMarket"]=="priced" for f in batch.values()):
                continue
            if info["hasNextPage"] and rows and len(seen)<count:
                remaining = {k:f for k,f in batch.items() if f["bookingMarket"]!="priced"}
                if len(remaining)<len(batch):
                    queue.append((remaining,1,set(),None))
                elif len(seen)>before:
                    queue.append((batch,page+1,seen,count))
            elif not info["hasNextPage"] and len(seen)==count:
                for f in batch.values():
                    if f["bookingMarket"]!="priced":
                        f["bookingMarket"] = "unpriced"
        except (Missing,KeyError,TypeError,ValueError):
            continue
    for f in upcoming:
        if f["bookingMarket"]!="priced":
            f["status"] = UNPRICED if f["bookingMarket"]=="unpriced" else MARKET_UNKNOWN
        elif f.get("status") in (UNPRICED,MARKET_UNKNOWN):
            f["status"] = "priced fixture awaiting referee review"


class Missing(Exception):
    """One fixture or data source could not be verified."""


class TemporaryLookup(Missing):
    """An explicitly transient response, eligible for one bounded retry."""


class Reads:
    def __init__(self, api, max_reads=220, seconds=1200):
        self.api = api
        self.calls = 0
        self.max_reads = max_reads
        self.deadline = monotonic() + seconds
        self.stopped = None
        self.by_tool = Counter()

    def read(self, name, **args):
        if self.stopped or self.calls >= self.max_reads or monotonic() >= self.deadline:
            raise Missing(self.stopped or "scan budget reached")
        self.calls += 1
        self.by_tool[name] += 1
        try:
            doc = self.api.read(name, args)
        except RemoteError as exc:
            if exc.status_code in (401, 403, 429):
                self.stopped = f"provider HTTP {exc.status_code}"
            if exc.status_code in (408,500,502,503,504):
                raise TemporaryLookup(f"{name} unavailable (HTTP {exc.status_code})") from None
            raise Missing(self.stopped or f"{name} unavailable (HTTP {exc.status_code})") from None
        except ToolUnavailable as exc:
            if exc.limited:
                self.stopped = "provider allowance reached"
            if exc.temporary:
                raise TemporaryLookup(f"{name} temporarily unavailable") from None
            raise Missing(self.stopped or f"{name} unavailable") from None
        except (requests.Timeout,requests.ConnectionError):
            raise TemporaryLookup(f"{name} temporarily unavailable") from None
        except (RuntimeError, ValueError, requests.RequestException, StopIteration) as exc:
            raise Missing(f"{name} unavailable ({type(exc).__name__})") from None
        if not isinstance(doc, dict):
            raise Missing(f"{name} did not return an object")
        if doc.get("error"):
            description = str(doc["error"]).lower()
            if any(term in description for term in ("rate limit", "quota exceeded", "daily limit", "too many requests")):
                self.stopped = "provider allowance reached"
            raise Missing(self.stopped or f"{name} returned an error")
        return doc


def edition_window(day):
    start = datetime.combine(day, time(9), UK)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def league_calendar(reader, league, cid, day):
    midnight = datetime.combine(day, time(), UTC)
    for args in ({"date":str(day)}, {"startOfDay":int(midnight.timestamp()),
                                     "endOfDay":int((midnight + timedelta(days=1)).timestamp())}):
        try:
            board = reader.read("getFixturesByDate", competitionId=cid, timeZone="UTC", **args)
            games = []
            seen = set()
            for line in board.get("fixturesSummary", "").splitlines():
                if "[competitionId " in line:
                    group = re.search(r"\[competitionId ([\w.-]+)\]", line)
                    if not group or identity(group[1]) != identity(cid):
                        raise Missing("calendar returned another competition")
                elif line.startswith("- "):
                    m = ROW.match(line)
                    if not m or identity(m[4]) in seen:
                        raise Missing("calendar row incomplete or duplicated")
                    seen.add(identity(m[4]))
                    if CLOSED.search(line):
                        continue
                    ko = datetime.fromisoformat(f"{day}T{m[1]}:00+00:00")
                    lineup = re.search(r"\| lineups (confirmed|predicted|none)\b", line, re.I)
                    games.append(dict(id=m[4], home=m[2], away=m[3], ko=ko.isoformat(),
                                      league=league, competitionId=cid, core=True,
                                      calendarLineup=lineup[1].lower() if lineup else None))
            if len(seen) != board.get("fixtureCount"):
                raise Missing("calendar count mismatch")
            return games
        except Missing:
            if "date" not in args:
                raise


def discover(reader, start, end):
    games, gaps = {}, []
    for league, (cid, _) in LEAGUES.items():
        for day in dict.fromkeys([start.date(), end.date()]):
            try:
                for f in league_calendar(reader, league, cid, day):
                    if start <= datetime.fromisoformat(f["ko"]) < end:
                        games[identity(f["id"])] = f
            except Missing as exc:
                gaps.append(f"{league} {day}: {exc}")

    # The worldwide index covers each assigned referee's next advertised game.
    # An absent competition or a missing appointment is never a negative screen.
    page = 1
    while True:
        try:
            doc = reader.read("getRefereesList", upcomingFixturesOnly=True, last20GamesOnly=True,
                              sortField="next_game_timestamp", sortDirection="asc", minGames=0, limit=30, page=page)
            pagination = doc.get("pagination", {})
            if pagination.get("page") != page or not isinstance(doc.get("data"), list):
                raise Missing("assignment index incomplete")
            past_window = False
            for ref in doc["data"]:
                m = re.fullmatch(r"(.+?) v (.+) \((.+)\), (\w{3} \d{1,2} \w{3} \d{4}, \d\d:\d\d) UTC", ref.get("nextGame") or "")
                if not m or not ref.get("nextMatchId"):
                    gaps.append("worldwide assignment without a usable fixture or start")
                    continue
                ko = datetime.strptime(m[4], "%a %d %b %Y, %H:%M").replace(tzinfo=UTC)
                past_window |= ko >= end
                if start <= ko < end:
                    f = dict(id=ref["nextMatchId"], home=m[1], away=m[2], league=m[3],
                             ko=ko.isoformat(), core=False, indexYellows=ref.get("yellowsPerGame"))
                    if senior_fixture(f):
                        existing = games.setdefault(identity(f["id"]), f)
                        if existing["ko"] == f["ko"] and all(norm(existing[s]) == norm(f[s]) for s in ("home","away")):
                            existing["indexYellows"] = ref.get("yellowsPerGame")
                            if ref.get("id") and ref.get("name"):
                                previous = existing.get("appointment")
                                record = {"id":ref["id"], "name":ref["name"]}
                                if previous and previous != record:
                                    existing["appointmentConflict"] = True
                                existing["appointment"] = record
            if past_window or not pagination.get("hasNextPage"):
                break
            if not doc["data"]:
                raise Missing("empty assignment page")
            page += 1
        except (Missing, ValueError) as exc:
            gaps.append(f"worldwide appointments page {page}: {exc}")
            break
    return sorted(games.values(), key=lambda f:(not f["core"], -(f.get("indexYellows") or 0), f["ko"], f["id"])), gaps


def referee_sample(reader, ref, day, *, gate_only=False):
    cutoff = day - timedelta(days=365)
    low, high, n, best = 0, 51, 50, None
    inside, outside = day, None
    estimates = 0
    outside_yellows = None
    while high-low > 1:
        doc = reader.read("getReferee", refereeId=ref["id"], recentGames=n)
        profile = doc.get("profile", {}).get("data", {})
        recent = doc.get("record", {}).get("recentGames", {})
        totals = recent.get("totals", {})
        games, yellows = totals.get("games"), totals.get("yellowCards")
        if identity(profile.get("id")) != identity(ref["id"]) or type(games) is not int or not 0 <= games <= n:
            raise Missing("referee sample unavailable")
        if not games:
            break
        dates = re.search(r"(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)", recent.get("context",""))
        if dates:
            first, last = map(date.fromisoformat, dates.groups())
        else:
            rows = recent.get("games", [])
            if len(rows) != games or any(not v.get("kickoff") for v in rows):
                raise Missing("referee sample dates unavailable")
            first, last = min(date.fromisoformat(v["kickoff"][:10]) for v in rows), max(date.fromisoformat(v["kickoff"][:10]) for v in rows)
        if last > day or first > last or type(yellows) is not int or yellows < 0:
            raise Missing("referee sample inconsistent")
        # Where the published newest games cross the cutoff, the dated rows
        # determine the entire in-window sample in one read.
        rows = recent.get("games") or []
        dated = [(date.fromisoformat(r["kickoff"][:10]), r.get("yellowCards"), r.get("matchId"))
                 for r in rows if isinstance(r, dict) and r.get("kickoff")]
        if (first < cutoff and len(dated) == len(rows) and dated and dated[0][0] == last
                and len({r[2] for r in dated}) == len(dated) and all(r[2] for r in dated)
                and all(type(r[1]) is int and r[1]>=0 for r in dated)
                and all(a[0]>=b[0] for a,b in zip(dated,dated[1:])) and dated[-1][0] < cutoff
                and (len(rows)==games or "newest" in recent.get("context","").lower())):
            kept = [r for r in dated if r[0]>=cutoff]
            if not kept:
                return None
            count=sum(r[1] for r in kept)
            return dict(games=len(kept),yellows=count,mean=count/len(kept),
                        first=str(kept[-1][0]),last=str(kept[0][0]),capped=False)
        # The newest dated rows also give a verified lower bound. Keep that
        # sample if the exact year boundary falls immediately after it.
        if (first < cutoff and dated and len(dated) == len(rows) < games
                and "newest" in recent.get("context","").lower() and len(dated) > low
                and dated[0][0] == last and dated[-1][0] >= cutoff
                and all(a[0] >= b[0] for a,b in zip(dated,dated[1:]))
                and all(r[2] and type(r[1]) is int and r[1]>=0 for r in dated)
                and len({r[2] for r in dated}) == len(dated)):
            low, inside = len(dated), dated[-1][0]
            count = sum(r[1] for r in dated)
            best = dict(games=low,yellows=count,mean=count/low,first=str(inside),last=str(last),capped=False)
        if first >= cutoff:
            best = dict(games=games, yellows=yellows, mean=yellows/games, first=str(first), last=str(last), capped=games==50)
            low = n
            inside = first
            if n == 50:
                break
        else:
            high = min(n, games)
            outside = first
            outside_yellows = yellows
        if gate_only and best and outside_yellows is not None and high-low > 1:
            proof = referee_bounds(best["games"], best["yellows"], high, outside_yellows)
            if proof:
                return proof
        if high-low > 1 and outside and inside > outside and estimates < 3:
            # Dates choose the next probe only. Every accepted total comes
            # from verified dates and the adjacent out-of-window boundary.
            estimate = low + round((high-low)*(inside-cutoff).days/(inside-outside).days)
            n = max(low+1,min(high-1,estimate))
            estimates += 1
        else:
            n = (low+high)//2
    return best


def referee_bounds(inside, inside_yellows, outside, outside_yellows):
    """The year's count is in [inside, outside-1] and yellows are cumulative."""
    if not MIN_REF_GAMES <= inside < outside <= 50 or not 0 <= inside_yellows <= outside_yellows:
        return None
    lower, upper = inside_yellows / (outside-1), outside_yellows / inside
    if lower >= MIN_YELLOWS or upper < MIN_YELLOWS:
        return dict(minGames=inside, maxGames=outside-1, minMean=lower, maxMean=upper,
                    decision="qualified referee" if lower >= MIN_YELLOWS else "below referee threshold")


def referee_status(sample):
    if sample and "decision" in sample:
        return sample["decision"]
    if not sample or sample["games"] < MIN_REF_GAMES:
        return "insufficient dated referee history"
    return "qualified referee" if sample["mean"] >= MIN_YELLOWS else "below referee threshold"


def expected_elevens(reader, fixtures):
    """Fetch fixture-specific predicted or confirmed XIs in batches of four (at most 88 starters)."""
    result = {}
    for i in range(0,len(fixtures),4):
        if reader.stopped or reader.calls >= reader.max_reads:
            break
        batch = {identity(f["id"]): f for f in fixtures[i:i+4]}
        try:
            doc = reader.read("getLineups", games=[f["id"] for f in batch.values()], pageSize=100)
            players = doc.get("players") or {}
            if players.get("pagination",{}).get("hasNextPage") is not False:
                continue
            groups = {}
            for item in players.get("data",[]):
                row = {**(players.get("everyRow") or {}), **item}
                key = identity(row.get("matchId"))
                f = batch.get(key)
                if (not f or row.get("matchTime") != int(datetime.fromisoformat(f["ko"]).timestamp())
                        or any(norm(row.get(side+"TeamName","")) != norm(f[side]) for side in ("home","away"))):
                    continue
                side = next((s for s in ("home","away") if norm(row.get("teamName",""))==norm(f[s])), None)
                status = row.get("predictionType")
                if side and status in ("confirmed","predicted") and row.get("teamId") and row.get("playerId"):
                    groups.setdefault((key,side,status),set()).add((row["teamId"],row["playerId"]))
            for key,f in batch.items():
                xi = {"available":True,"matchId":f["id"]}
                for side in ("home","away"):
                    status = "confirmed" if (key,side,"confirmed") in groups else "predicted"
                    rows = groups.get((key,side,status),set())
                    if len(rows) == 11 and len({identity(t) for t,_ in rows}) == 1 and len({identity(p) for _,p in rows}) == 11:
                        xi[side] = {"teamId":next(iter(rows))[0],"status":status,
                                    "players":[{"id":p} for _,p in sorted(rows)]}
                if "home" in xi and "away" in xi:
                    result[key] = xi
        except (Missing,KeyError,TypeError,ValueError):
            continue
    return result


def rank_players(reader, f, details, teams, xi=None):
    if xi is None:
        xi = reader.read("getLineups", matchId=f["id"]).get("lineups") or {}
    if not xi.get("available") or identity(xi.get("matchId")) != identity(f["id"]):
        raise Missing("expected or confirmed lineups unavailable")
    ranked = []
    for side in ("home", "away"):
        lineup, team = xi.get(side) or {}, teams[side]
        starters = {identity(p.get("id")):p for p in lineup.get("players", []) if p.get("id")}
        if (identity(lineup.get("teamId")) != identity(team["id"]) or len(starters) != 11
                or lineup.get("status") not in ("confirmed","predicted")):
            raise Missing("incomplete expected or confirmed XI")
        params = dict(stageId=details["competition"]["stageId"], seasonId=details["matches"]["seasonId"],
                      teamId=team["id"], stat="fouls", rankBy="perGame", minMinutes=MIN_MINUTES, minAppearances=3, limit=35)
        doc = reader.read("getTopStatLeaders", **params)
        filters = doc.get("filtersApplied") or {}
        if (filters.get("stat") != "fouls" or identity(filters.get("teamId")) != identity(team["id"])
                or identity(filters.get("seasonId")) != identity(params["seasonId"]) or not isinstance(doc.get("data"),list)):
            raise Missing("team foul history unverified")
        side_rows = []
        for p in doc["data"]:
            starter = starters.get(identity(p.get("playerId")))
            if not starter or identity(p.get("teamId")) != identity(team["id"]):
                continue
            minutes, apps, count = p.get("minutesPlayed"), p.get("appearances"), p.get("statValue")
            if not all(type(v) is int for v in (minutes, apps, count)) or minutes < MIN_MINUTES or apps < 3 or count < 0:
                continue
            side_rows.append(dict(id=p["playerId"], player=p["playerName"], team=team["name"], side=side,
                                  lineup=lineup["status"], fouls=count, apps=apps, minutes=minutes,
                                  perGame=count/apps, per90=90*count/minutes))
        if not side_rows:
            raise Missing("no eligible foul history on one side")
        ranked.extend(side_rows)
    return sorted(ranked, key=lambda p:(-p["perGame"], -p["per90"], -p["minutes"], p["id"]))[:3], len(ranked)


def exact_fixture(f, data):
    m = data.get("matches") or {}
    start = datetime.fromisoformat(f["ko"])
    return (identity(m.get("id")) == identity(f["id"]) and m.get("status") == "scheduled"
            and m.get("kickoffTimestamp") == int(start.timestamp())
            and (not f.get("competitionId") or identity(data.get("competition",{}).get("competitionId")) == identity(f["competitionId"]))
            and all(data.get(s+"Team",{}).get("id") and norm(data[s+"Team"]["name"]) == norm(f[s]) for s in ("home","away")))


def match_context(reader, f):
    data = reader.read("getMatchDetails", matchId=f["id"]).get("data") or {}
    if not exact_fixture(f,data):
        raise Missing("fixture identity, kickoff or pre-match status unverified")
    ref = data.get("referees") or {}
    if not ref.get("id"):
        raise Missing("no assigned referee")
    return data, ref


def matching_fixture(a, b):
    return (identity(a.get("id")) == identity(b.get("id")) and a["ko"] == b["ko"]
            and all(norm(a[s]) == norm(b[s]) for s in ("home","away")))


class RefereeReads:
    """Keep only the dated inputs needed to resume an edition's referee checks."""
    def __init__(self, reader, responses=None, *, retry_temporary=True):
        self.reader = reader
        self.responses = responses if responses is not None else {}
        self.retry_temporary = retry_temporary

    def read(self, name, refereeId, recentGames):
        key = f"{identity(refereeId)}/{recentGames}"
        if key not in self.responses:
            try:
                doc = self.reader.read(name, refereeId=refereeId, recentGames=recentGames)
            except TemporaryLookup:
                if not self.retry_temporary:
                    raise
                doc = self.reader.read(name, refereeId=refereeId, recentGames=recentGames)
            recent = doc.get("record", {}).get("recentGames") or {}
            self.responses[key] = {"profile":{"data":{"id":doc.get("profile",{}).get("data",{}).get("id")}},
                "record":{"recentGames":{"context":recent.get("context",""),
                "totals":{k:recent.get("totals",{}).get(k) for k in ("games","yellowCards")},
                "games":[{k:r.get(k) for k in ("kickoff","yellowCards","matchId")}
                         for r in recent.get("games",[]) if isinstance(r,dict)]}}}
        return self.responses[key]


class NeedsDates(Exception):
    pass


def saved_only(cache):
    class Saved:
        def read(self, name, refereeId, recentGames):
            key = f"{identity(refereeId)}/{recentGames}"
            if key not in cache.responses:
                raise NeedsDates
            return cache.responses[key]
    return Saved()


def saved_referee_gate(cache, ref, day):
    """Use this edition's verified snapshots without charging another provider call."""
    try:
        return True, referee_sample(saved_only(cache), ref, day, gate_only=True)
    except NeedsDates:
        pass
    inside, outside = [], []
    last_dates = set()
    for key, doc in cache.responses.items():
        if key.split("/")[0] != identity(ref["id"]) or identity(doc["profile"]["data"]["id"]) != identity(ref["id"]):
            continue
        recent = doc["record"]["recentGames"]
        match = re.search(r"(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)", recent["context"])
        if not match:
            continue
        first, last = map(date.fromisoformat, match.groups())
        n, cards = recent["totals"].get("games"), recent["totals"].get("yellowCards")
        if (not first <= last <= day or type(n) is not int or not 0<n<=int(key.split("/")[1])
                or type(cards) is not int or cards<0):
            continue
        last_dates.add(last)
        (inside if first>=day-timedelta(days=365) else outside).append((n,cards))
    if inside and outside and len(last_dates)==1:
        low, low_cards = max(inside)
        high, high_cards = min(outside)
        proof = referee_bounds(low, low_cards, high, high_cards)
        if proof:
            return True, proof
    return False, None


def read_referee_gate(cache, ref, day):
    resolved, sample = saved_referee_gate(cache, ref, day)
    return sample if resolved else referee_sample(cache, ref, day, gate_only=True)


def screen(reader, day, preview=False, previous=None, checkpoint=None, resume=None):
    now = datetime.now(UTC)
    if resume:
        reader.calls = resume["reads"]
        reader.by_tool.update(resume["readsByTool"])
        return finish_screen(reader,day,preview,resume["fixtures"],resume["calendarGaps"],{},
                             resume["started"],checkpoint,resume["stage"],resume.get("refProbes"))
    start, end = edition_window(day)
    fixtures, gaps = discover(reader, start, end)
    if preview:
        # Exercise both calendar routes without consuming a weekend's full allowance.
        fixtures = [f for core in (True, False) for f in [g for g in fixtures if g["core"] == core][:2]]
    old = {identity(f["id"]):f for f in (previous or {}).get("fixtures",[])}
    discovered = {identity(f["id"]) for f in fixtures}
    for key, prior in old.items():
        if key not in discovered:
            fixtures.append(dict(prior, status="absent from current fixture list", carried=True))
    screen_markets(reader,fixtures)
    contexts, qualified = {}, []
    cache = RefereeReads(reader, retry_temporary=False)
    def classify(f, ref_reader):
        sample = f["refSample"] = referee_sample(ref_reader, f["appointment"], day, gate_only=True)
        return referee_status(sample)

    def record_status(f, status):
        f["status"] = status
        if status == "qualified referee":
            qualified.append(f)

    for f in fixtures:
        try:
            if f.get("carried") or f.get("status") in (UNPRICED, MARKET_UNKNOWN):
                continue
            if datetime.fromisoformat(f["ko"]) <= now:
                raise Missing("kickoff passed")
            key = identity(f["id"])
            if not f.get("appointment") or f.get("appointmentConflict"):
                data, ref = match_context(reader,f)
                contexts[key], f["appointment"] = data, ref
            ref = f["appointment"]
            f["referee"] = ref["name"]
            prior = old.get(key)
            if prior and matching_fixture(prior,f) and norm(prior.get("referee","")) == norm(ref["name"]) and (
                    not prior.get("appointment") or identity(prior["appointment"]["id"]) == identity(ref["id"])):
                sample = prior.get("refSample")
                if sample:
                    f["refSample"] = sample
                    if prior["status"] == "reviewed":
                        f.update(status="reviewed", players=prior["players"], eligibleStarters=prior.get("eligibleStarters",0))
                        continue
                    if referee_status(sample) != "qualified referee":
                        record_status(f, referee_status(sample))
                        continue
                    record_status(f,"qualified referee")
                    continue
            cache.read("getReferee", refereeId=ref["id"], recentGames=50)
            try:
                record_status(f, classify(f,saved_only(cache)))
            except NeedsDates:
                f["status"] = "referee dates need verification"
        except Missing as exc:
            f["status"] = str(exc)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            f["status"] = "unexpected fixture data format"

    # A wide date search can take eight calls. Defer it until we know
    # whether any of this fixture's actual foul leaders passes at the odds.
    elevens = expected_elevens(reader,qualified) if len(qualified)>=4 else {}
    return finish_screen(reader,day,preview,fixtures,gaps,contexts,now.isoformat(),checkpoint,probes=cache.responses,elevens=elevens)


def finish_screen(reader,day,preview,fixtures,gaps,contexts,started,checkpoint,stage=None,probes=None,elevens=None):
    def snapshot(stage):
        report=dict(day=str(day),preview=preview,screenVersion=SCREEN_VERSION,started=started,
                    fixtures=fixtures,calendarGaps=gaps,reads=reader.calls,readsByTool=dict(reader.by_tool),stage=stage,refProbes=probes or {})
        if checkpoint:
            checkpoint(stage,report)
        return report

    if stage is None:
        snapshot("referees")
    qualified=[f for f in fixtures if f.get("status")=="qualified referee" and stage!="players"]
    for f in sorted(qualified,key=lambda f:(not f["core"],f.get("calendarLineup")=="none",-(f.get("indexYellows") or 0),f["ko"])):
        try:
            if datetime.fromisoformat(f["ko"]) <= datetime.now(UTC):
                raise Missing("kickoff passed")
            data = contexts.get(identity(f["id"]))
            if data is None:
                data,ref = match_context(reader,f)
                if identity(ref["id"]) != identity(f["appointment"]["id"]):
                    f.pop("refSample",None)
                    raise Missing("referee appointment changed")
            teams = {s:data[s+"Team"] for s in ("home","away")}
            players,count = rank_players(reader,f,data,teams,(elevens or {}).get(identity(f["id"])))
            f.update(players=players,eligibleStarters=count,status="reviewed")
        except (Missing, KeyError, TypeError, ValueError) as exc:
            f["status"] = str(exc) if isinstance(exc,Missing) else "player evidence format unavailable"
    if stage!="players":
        snapshot("players")
    check_cards(reader,fixtures)
    return dict(day=str(day),preview=preview,screenVersion=SCREEN_VERSION,started=started,providerStop=reader.stopped,
                completed=datetime.now(UTC).isoformat(),fixtures=fixtures,calendarGaps=gaps,
                reads=reader.calls,readsByTool=dict(reader.by_tool),refProbes=probes or {})


NO_PLAYER = "no foul leader passed at the recorded odds"
PLAYER_GAP = "player checks incomplete"


def assess_priced_fixture(reader, f, day, cache, elevens):
    """Match identity first; spend extra date probes only on a possible qualifier."""
    data, ref = None, f.get("appointment")
    if not ref or f.get("appointmentConflict"):
        data, ref = match_context(reader, f)
        if identity((f.get("appointment") or {}).get("id")) != identity(ref["id"]):
            f.pop("refSample", None)
        f.update(appointment=ref, referee=ref["name"], appointmentConflict=False)
    if not f.get("refSample"):
        cache.read("getReferee", refereeId=ref["id"], recentGames=50)
        resolved, sample = saved_referee_gate(cache, ref, day)
        if resolved:
            f["refSample"] = sample
            f["status"] = referee_status(sample)
            if f["status"] != "qualified referee":
                return
    if data is None:
        data, current = match_context(reader, f)
        if identity(current["id"]) != identity(ref["id"]):
            f.update(appointmentConflict=True)
            f.pop("refSample", None)
            raise Missing("referee appointment changed")
    f["referee"] = ref["name"]
    teams = {side:data[side+"Team"] for side in ("home","away")}
    players, count = rank_players(reader,f,data,teams,elevens.get(identity(f["id"])))
    old_players = {identity(p["id"]):p for p in f.get("players",[])}
    for p in players:
        prior = old_players.get(identity(p["id"]),{})
        if prior.get("cards") and norm(prior["team"])==norm(p["team"]) and norm(prior["player"])==norm(p["player"]):
            p["cards"] = prior["cards"]
    f.update(players=players, eligibleStarters=count, status=PLAYER_GAP)
    # A transient fixture object lets the shared, exact player/odds validator
    # run before the referee decision. The fixture cannot yet enter shortlist().
    check_cards(reader,[dict(f,status="reviewed")])
    if f.get("refSample"):
        f["status"] = referee_status(f["refSample"])
    elif any(p.get("cardAssessment")=="possible value" for p in players):
        f["refSample"] = read_referee_gate(cache,ref,day)
        f["status"] = referee_status(f["refSample"])
    elif players and all(p.get("cardAssessment") not in (None,"incomplete") for p in players):
        f["status"] = NO_PLAYER
    if f["status"] == "qualified referee":
        f["status"] = "reviewed"


def use_remaining(reader,report):
    """Reclaim unused player lookups when lineups or foul records were unavailable."""
    reader.calls=report["reads"]
    reader.by_tool.update(report["readsByTool"])
    reader.stopped=report.get("providerStop")
    fixtures=report["fixtures"]
    now=datetime.now(UTC)
    for f in fixtures:
        if datetime.fromisoformat(f["ko"])<=now or f["status"]!="reviewed":
            continue
        for p in f["players"]:
            if p.get("cardPrice") and not p.get("cards") and "unavailable" in p.get("historyStatus",""):
                try:
                    p["cards"]=card_record(reader,p,now)
                    p.pop("historyStatus",None)
                    p["cardAssessment"]=assess_card(p["cards"],p.get("cardPrice"))
                except (Missing,KeyError,TypeError,ValueError):
                    pass

    pending=[f for f in fixtures if f.get("status") in ("referee dates need verification","getReferee unavailable (HTTP 502)","getReferee temporarily unavailable")
             and f.get("appointment") and datetime.fromisoformat(f["ko"])>now]
    cache=RefereeReads(reader,report.setdefault("refProbes",{}))
    priced = [f for f in pending if f.get("bookingMarket")=="priced"]
    if priced:
        elevens = expected_elevens(reader,priced)
        priced.sort(key=lambda f:(identity(f["id"]) not in elevens,
                                 f.get("calendarLineup") not in ("confirmed","predicted"),
                                 not f["core"], -(f.get("indexYellows") or 0), f["ko"]))
        for f in priced:
            if reader.stopped or reader.calls>=reader.max_reads or monotonic()>=reader.deadline:
                break
            try:
                assess_priced_fixture(reader,f,date.fromisoformat(report["day"]),cache,elevens)
            except (Missing,ValueError,KeyError,TypeError) as exc:
                f["status"] = str(exc) if isinstance(exc,Missing) else "player evidence format unavailable"
        pending = [f for f in pending if f.get("bookingMarket")!="priced"]
    while pending and reader.max_reads-reader.calls>=8 and not reader.stopped:
        ready=[]
        while pending and reader.max_reads-reader.calls>=8*(len(ready)+1) and not reader.stopped:
            f=pending.pop(0)
            try:
                sample=f["refSample"]=read_referee_gate(cache,f["appointment"],date.fromisoformat(report["day"]))
                f["status"]=referee_status(sample)
                if f["status"]=="qualified referee":
                    ready.append(f)
            except (Missing,ValueError,KeyError,TypeError) as exc:
                f["status"]=str(exc) if isinstance(exc,Missing) else "referee history format unavailable"
        if ready:
            # Only newly qualified fixtures enter the player and card checks.
            finish_screen(reader,date.fromisoformat(report["day"]),report["preview"],ready,[],{},report["started"],None,"referees")
    report.update(remainingChecked=True,reads=reader.calls,readsByTool=dict(reader.by_tool),providerStop=reader.stopped,completed=datetime.now(UTC).isoformat())
    return report


def recover_lookups(reader, report, checkpoint):
    """Continue the morning edition within a single cumulative daily allowance."""
    day = date.fromisoformat(report["day"])
    reader.calls = report["reads"]
    reader.by_tool.update(report["readsByTool"])
    reader.stopped = report.get("providerStop")
    probes = RefereeReads(reader,report.setdefault("refProbes",{}))
    work = report.setdefault("lookupRecovery", {"done":False,"handled":[]})
    # A completed older pass may have stopped solely on our edition cap.
    # Re-evaluate its saved evidence, including started fixtures, without
    # refetching the slate or making a started fixture eligible for delivery.
    if work.get("revision") != COVERAGE_REVISION:
        work.update(revision=COVERAGE_REVISION, handled=[], done=False)
    def save():
        report.update(reads=reader.calls,readsByTool=dict(reader.by_tool),providerStop=reader.stopped,completed=datetime.now(UTC).isoformat())
        checkpoint(report)
    def available():
        return not reader.stopped and reader.calls < reader.max_reads and monotonic() < reader.deadline
    terminal = {"reviewed","below referee threshold","insufficient dated referee history",NO_PLAYER}
    for f in report["fixtures"]:
        if (f.get("bookingMarket") != "priced" or f.get("status") in terminal or f.get("refSample")
                or not f.get("appointment") or f.get("appointmentConflict")):
            continue
        try:
            resolved, sample = saved_referee_gate(probes, f["appointment"], day)
        except (ValueError, KeyError, TypeError, Missing):
            continue
        if resolved:
            f["refSample"] = sample
            f["referee"] = f["appointment"]["name"]
            f["status"] = referee_status(sample)

    upcoming = [f for f in report["fixtures"] if not f.get("carried")
                and datetime.fromisoformat(f["ko"]) > datetime.now(UTC)]
    reviewed = [f for f in upcoming if f.get("status")=="reviewed" and f.get("bookingMarket")=="priced"]
    if available():
        check_cards(reader, reviewed, missing_only=True)
    pending = [f for f in upcoming if f.get("status") not in terminal and f["id"] not in work["handled"]]
    # Existing priced fixtures have first claim on the remaining allowance.
    # Only try the unresolved odds board once those fixtures have had a turn.
    for known in (True, False):
        batch = [f for f in pending if (f.get("bookingMarket")=="priced") == known]
        if not batch or not available():
            continue
        if not known:
            screen_markets(reader,batch)
            batch = [f for f in batch if f.get("bookingMarket")=="priced"]
        elevens = work.setdefault("elevens",{})
        need_xi = [f for f in batch if identity(f["id"]) not in elevens]
        if need_xi:
            elevens.update(expected_elevens(reader,need_xi))
        batch.sort(key=lambda f:(not bool(f.get("refSample")), identity(f["id"]) not in elevens,
                                 not f["core"], -(f.get("indexYellows") or 0), f["ko"]))
        for f in batch:
            if not available():
                break
            if datetime.fromisoformat(f["ko"]) <= datetime.now(UTC):
                continue
            try:
                assess_priced_fixture(reader,f,day,probes,elevens)
            except (Missing,KeyError,TypeError,ValueError) as exc:
                f["status"] = str(exc) if isinstance(exc,Missing) else "referee history format unavailable"
            if available() or f["status"] in terminal:
                work["handled"].append(f["id"])
            save()
    stop = reader.stopped or ("edition read ceiling" if reader.calls>=reader.max_reads else
                              "time limit" if monotonic()>=reader.deadline else "upcoming lookups complete")
    work.update(done=stop!="time limit", stop=stop)
    save()
    return report


def booking_odds(reader, batch):
    prices = {}
    page = 1
    wanted = {(identity(f["id"]), identity(p["id"])):(f,p) for f,p in batch}
    while True:
        doc = booking_query(reader,list(dict.fromkeys(f["id"] for f,p in batch)),page,
                            list(dict.fromkeys(p["id"] for f,p in batch)))
        info=doc.get("pagination",{})
        if info.get("currentPage")!=page or not isinstance(doc.get("data"),list):
            raise Missing("booking odds response incomplete")
        for item in doc["data"]:
            row={**(doc.get("everyRow") or {}),**item}
            key=identity(row.get("matchId")),identity(row.get("playerId"))
            if key not in wanted or not priced_booking(row):
                continue
            f,p=wanted[key]
            if (norm(row.get("teamName",""))!=norm(p["team"]) or norm(row.get("playerName",""))!=norm(p["player"])
                    or (row.get("inPredictedLineup") is False and not row.get("inConfirmedLineup"))):
                continue
            odds,book=row.get("bestOdds"),row.get("bestBookmakerName")
            if key not in prices or odds>prices[key]["odds"]:
                prices[key]=dict(odds=odds,book=book,observed=datetime.now(UTC).isoformat())
        if info.get("hasNextPage") is False:
            return prices
        if info.get("hasNextPage") is not True or not doc["data"] or page>=5:
            raise Missing("booking odds pagination incomplete")
        page+=1


def card_record(reader,p,now):
    doc=reader.read("getPlayerStats",playerId=p["id"],statType="yellowCards",line=0.5,
                    appearances="played",clubOnly=True,limit=20)
    stat=doc.get("requestedStat",{})
    games=doc.get("games")
    cols=doc.get("matchColumns",[])
    rows=[dict(zip(cols,r)) for r in doc.get("matchRows",[]) if len(r)==len(cols)]
    if (stat.get("statType")!="yellowCards" or type(games) is not int or not 0<games<=20
            or len(rows)!=games or len({r.get("matchId") for r in rows if r.get("matchId")})!=games
            or any(not r.get("date") or date.fromisoformat(r["date"])>=now.date()
                   or type(r.get("yellowCards")) is not int or r["yellowCards"]<0
                   or type(r.get("started")) is not bool or not (r.get("minutes") or 0)>0 for r in rows)):
        raise Missing("dated yellow-card appearances unavailable")
    hits=sum(r["yellowCards"]>0 for r in rows)
    cards=sum(r["yellowCards"] for r in rows)
    if (cards!=stat.get("total") or hits!=stat.get("overLine",{}).get("over")
            or stat.get("overLine",{}).get("line")!=0.5):
        raise Missing("yellow-card totals disagree")
    starts=[r for r in rows if r["started"]]
    return dict(games=games,cards=cards,booked=hits,perAppearance=cards/games,
                starts=len(starts),bookedStarts=sum(r["yellowCards"]>0 for r in starts))


def assess_card(record,price):
    if not record or not price:
        return "incomplete"
    n,h=record["games"],record["booked"]
    if n<10 or record["starts"]<5:
        return "small sample"
    p=h/n
    required=1/price["odds"]
    if min(p,record["bookedStarts"]/record["starts"]) <= required:
        return "record below or level with odds"
    # One-sided 90% Wilson bound on the observed booking frequency.
    z=1.281552
    lower=(p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)
    return "possible value" if lower>required else "uncertain edge"


def check_cards(reader,fixtures,missing_only=False):
    candidates=[(f,p) for f in fixtures if f.get("status")=="reviewed" and datetime.fromisoformat(f["ko"])>datetime.now(UTC)
                for p in f["players"] if not missing_only or not (p.get("cardPrice") and p.get("cards"))]
    # When coverage runs out, start with the strongest foul records.
    candidates.sort(key=lambda row:(-row[1]["perGame"],row[0]["ko"],row[1]["id"]))
    now = datetime.now(UTC)
    need_prices = []
    for f,p in candidates:
        offer = f.get("bookingRows",{}).get(identity(p["id"]))
        if (offer and norm(offer["player"]) == norm(p["player"]) and norm(offer["team"]) == norm(p["team"])
                and timedelta() <= now-datetime.fromisoformat(offer["observed"]) <= timedelta(minutes=15)):
            p["cardPrice"] = {k:offer[k] for k in ("odds","book","observed")}
            p["priceStatus"] = "checked"
        else:
            need_prices.append((f,p))
    for start in range(0,len(need_prices),12):
        batch=need_prices[start:start+12]
        try:
            prices=booking_odds(reader,batch)
            missing_price="no fresh booking odds listed"
        except (Missing,KeyError,TypeError,ValueError) as exc:
            prices={}
            missing_price=str(exc) if isinstance(exc,Missing) else "booking odds incomplete"
        for f,p in batch:
            p["cardPrice"]=prices.get((identity(f["id"]),identity(p["id"])))
            p["priceStatus"]="checked" if p["cardPrice"] else missing_price
    for f,p in candidates:
        if not p.get("cardPrice"):
            p["historyStatus"]="history check deferred until booking odds are available"
            p["cardAssessment"]="incomplete"
            continue
        try:
            if not p.get("cards"):
                p["cards"]=card_record(reader,p,datetime.now(UTC))
            p.pop("historyStatus",None)
        except (Missing,KeyError,TypeError,ValueError) as exc:
            p["cards"]=None
            p["historyStatus"]=str(exc) if isinstance(exc,Missing) else "yellow-card history incomplete"
        p["cardAssessment"]=assess_card(p["cards"],p["cardPrice"])


def estimated_ev(player):
    cards = player["cards"]
    return player["cardPrice"]["odds"] * cards["booked"] / cards["games"] - 1


FOUL_RECHECK_MINUTES = 15


def foul_market_page(reader, fixture, page, player=None):
    doc=reader.read("getOutliers", matchId=fixture["id"], market=["fouls"], minBookmakers=1,
                    includeStale=False, minOdds=PLAYER_PRICE_MIN, maxOdds=100, limit=30, page=page,
                    **({"search":player["player"]} if player else {}))
    filters, info=doc.get("filtersApplied") or {}, doc.get("pagination") or {}
    if (identity(filters.get("matchId"))!=identity(fixture["id"]) or filters.get("market")!=["fouls"]
            or "prices older than 6 hours are left out" not in str(filters.get("prices","")).lower()
            or info.get("currentPage")!=page or type(info.get("hasNextPage")) is not bool
            or not isinstance(doc.get("data"),list) or type(info.get("totalCount")) is not int):
        raise Missing("foul odds coverage unverified")
    doc["_oddsRetrievedUtc"]=datetime.now(UTC).isoformat()
    return doc


def foul_prices(reader, fixture, players, first):
    if first["pagination"]["hasNextPage"] and len(players)>1:
        return [offer for p in players for offer in foul_prices(
            reader, fixture, [p], foul_market_page(reader,fixture,1,p))]
    people={identity(p["id"]):p for p in players}
    offers={}
    doc=first
    page=1
    seen=0
    while True:
        observed=doc.get("_oddsRetrievedUtc") or datetime.now(UTC).isoformat()
        for row in doc["data"]:
            seen+=1
            pid=identity(row.get("playerId"))
            if pid not in people or row.get("marketKey")!="fouls":
                continue
            if any(norm(row.get(s+"Team",""))!=norm(fixture[s]) for s in ("home","away")):
                raise Missing("foul market fixture mismatch")
            side=str(row.get("marketType","")).lower()
            line=row.get("line")
            if side not in ("over","under") or type(line) not in (int,float) or line<0 or line%1!=0.5:
                continue
            book,odds=row.get("bestBookmaker"),row.get("bestOdds")
            if (not book or type(odds) not in (int,float) or not PLAYER_PRICE_MIN<=odds<=100 or
                    not any(b.get("bookmaker")==book and b.get("odd")==odds for b in row.get("bookmakers",[]))):
                continue
            key="|".join((identity(fixture["id"]),pid,"fouls",side,str(float(line))))
            if key not in offers or odds>offers[key]["odds"]:
                offers[key]=dict(id=key,player=people[pid]["id"],playerName=people[pid]["player"],stat="fouls",
                                 ko=fixture["ko"],fixture=fixture["home"]+" v "+fixture["away"],side="player",
                                 direction=side,line=float(line),odds=odds,book=book,observed=observed)
        if not doc["pagination"]["hasNextPage"]:
            if seen!=first["pagination"]["totalCount"]:
                raise Missing("foul odds pages changed during scan")
            return list(offers.values())
        if not doc["data"] or seen>=first["pagination"]["totalCount"]:
            raise Missing("foul odds pagination incomplete")
        page+=1
        doc=foul_market_page(reader,fixture,page,players[0])
        if doc["pagination"]["totalCount"]!=first["pagination"]["totalCount"]:
            raise Missing("foul odds pages changed during scan")

def foul_counts(history, player, day):
    context=(history.get("context") or "").split(" · ")
    stat=history.get("requestedStat") or {}
    if (len(context)<3 or norm(context[0].split(" (",1)[0])!=norm(player["player"])
            or not re.fullmatch(r"last \d+ starts?",context[1],re.I)
            or stat.get("statType")!="fouls" or stat.get("column")!="fouls"):
        raise Missing("foul history unverified")
    cols, rows = history.get("matchColumns") or [], history.get("matchRows") or []
    teams=(history.get("span") or {}).get("teams") or []
    if len(rows)!=history.get("games") or not 10<=len(rows)<=20:
        raise Missing("insufficient foul history")
    counts={}
    for row in rows:
        if len(row)!=len(cols):
            raise Missing("foul history incomplete")
        r=dict(zip(cols,row))
        if norm(r.get("team") or (teams[0] if len(teams)==1 else ""))!=norm(player["team"]):
            continue
        mid=identity(r.get("matchId"))
        if (not mid or mid in counts or date.fromisoformat(r["date"])>=day or type(r.get("fouls")) is not int
                or r["fouls"]<0 or not 0<(r.get("minutes") or 0)<=130 or r.get("started",True) is not True):
            raise Missing("foul match count unverified")
        counts[mid]=r["fouls"]
    if len(counts)<10:
        raise Missing("insufficient current-club starts")
    return list(counts.values())

def assess_fouls(reader, fixture, cache, day, check):
    if fixture.get("refSample") and not fixture.get("appointmentConflict") and referee_status(fixture["refSample"]) != "qualified referee":
        return "referee outside watch"
    first = foul_market_page(reader, fixture, 1)
    observed = datetime.now(UTC)
    if not first["data"] and first["pagination"]["totalCount"]==0:
        return "no fresh foul market"
    data, ref = match_context(reader, fixture)
    same_ref = not fixture.get("appointmentConflict") and identity(ref["id"]) == identity((fixture.get("appointment") or {}).get("id"))
    sample = (fixture.get("refSample") if same_ref else None) or read_referee_gate(cache, ref, day)
    check.update(referee=ref["name"], refSample=sample)
    if referee_status(sample) != "qualified referee":
        return "referee outside watch"
    teams = {s:data[s+"Team"] for s in ("home","away")}
    try:
        players, _ = rank_players(reader, fixture, data, teams)
    except Missing as exc:
        if not any(word in str(exc).lower() for word in ("lineup","xi")):
            raise
        xi=expected_elevens(reader,[fixture]).get(identity(fixture["id"]))
        if not xi:
            raise
        players, _ = rank_players(reader, fixture, data, teams, xi)
    people = {identity(p["id"]):p for p in players}
    prices = foul_prices(reader,fixture,players,first)
    check.update(leaders=len(people), lines=len(prices), pricedPlayers=len({identity(p["player"]) for p in prices}),
                 checkedAt=observed.isoformat(), historyGaps=0, historyChecked=0, assessments=[], missingHistory=[])
    comp = data["competition"]["competitionId"]
    for pid, player in people.items():
        lines = [p for p in prices if identity(p["player"])==pid]
        if not lines:
            continue
        try:
            history=reader.read("getPlayerStats",playerId=player["id"],statType="fouls",appearances="starts",
                                clubOnly=True,competitionId=comp,limit=20)
            counts=foul_counts(history, player, day)
            for p in lines:
                hits=sum(n>p["line"] if p["direction"]=="over" else n<p["line"] for n in counts)
                floor=price_floor(hits,len(counts))
                p.update(lineup=player["lineup"],hits=hits,starts=len(counts),ev=p["odds"]*hits/len(counts)-1,
                         minimum=max(PLAYER_PRICE_MIN,floor) if isfinite(floor) else None)
                check["assessments"].append(p)
                if p["ev"]>1e-9:  # discard floating-point noise on a break-even line
                    check["picks"].append(p)
            check["historyChecked"]+=1
        except (Missing,ValueError,KeyError,TypeError) as exc:
            check["historyGaps"]+=1
            check["missingHistory"].append({"player":player["player"],"reason":str(exc) if isinstance(exc,Missing) else "history incomplete"})
    return "checked" if check["historyChecked"]==len(people) else "partial player coverage"


def check_foul_edition(reader, report, *, retry=False):
    reader.calls=report["reads"]
    reader.by_tool.update(report["readsByTool"])
    reader.stopped=report.get("providerStop")
    cache=RefereeReads(reader,report.setdefault("refProbes",{}))
    day=date.fromisoformat(report["day"])
    for f in sorted(report["fixtures"],key=lambda f:(not f["core"],f["ko"])):
        if datetime.fromisoformat(f["ko"])<=datetime.now(UTC) or f.get("carried"):
            continue
        prior=f.get("foulCheck",{})
        if retry and (prior.get("picks") or prior.get("status") in ("checked","referee outside watch")):
            continue
        if reader.stopped or reader.calls>=reader.max_reads or monotonic()>=reader.deadline:
            break
        check=f["foulCheck"]={"picks":[]}
        try:
            check["status"]=assess_fouls(reader,f,cache,day,check)
        except (Missing, KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
            check["status"]=str(exc) if isinstance(exc,Missing) else "foul evidence incomplete"
    report.update(foulsChecked=True,reads=reader.calls,readsByTool=dict(reader.by_tool),
                  providerStop=reader.stopped,completed=datetime.now(UTC).isoformat())
    return report


def selected_fouls(report, now, previous=()):
    picks=[]
    for f in report["fixtures"]:
        for p in f.get("foulCheck",{}).get("picks",[]):
            elapsed=(now-datetime.fromisoformat(p["observed"])).total_seconds()/60
            if p["id"] in previous or (datetime.fromisoformat(f["ko"])>now and 0<=elapsed and elapsed<=FOUL_RECHECK_MINUTES):
                picks.append(p)
    return sorted(picks,key=lambda p:(-p["ev"],p["ko"],p["id"]))


def reviewed_players(report):
    return [(p,f) for f in report["fixtures"] for p in f.get("players",[])]


def shortlist(report,now,previous=()):
    pairs = [(p,f) for p,f in reviewed_players(report) if f.get("status")=="reviewed" and
             (datetime.fromisoformat(f["ko"]) > now or (f["id"],p["id"]) in previous)]
    if report.get("screenVersion",1)<2:
        return sorted(pairs,key=lambda x:(-x[0]["perGame"],-x[0]["per90"],-x[0]["minutes"],x[1]["ko"],x[0]["id"]))[:3]
    return sorted((x for x in pairs if x[0].get("cardAssessment")=="possible value"),
                  key=lambda x:(-estimated_ev(x[0]), -x[0]["perGame"], x[1]["ko"], x[1]["id"], x[0]["id"]))


def fixture_gap(status):
    reason = status.lower()
    if "referee" in reason:
        return "referee evidence"
    if "lineup" in reason or " xi" in reason:
        return "lineups"
    return "other fixture gaps"


def display_reason(reason):
    return re.sub(r"\bget[A-Z][a-zA-Z]+\b", "Lookup", reason)


def ranked_row(rank, player, fixture, now):
    cards, price = player["cards"], player["cardPrice"]
    kickoff = datetime.fromisoformat(fixture["ko"]).astimezone(UK)
    return (f"{rank}. {player['player']} to be booked · {price['odds']:.2f} {price['book']}\n"
            f"{fixture['home']} v {fixture['away']} · {kickoff:%H:%M UK} · "
            f"{'previously sent, kickoff passed' if kickoff<=now else player['lineup']+' XI'}\n"
            f"Booked {cards['booked']}/{cards['games']} ({cards['booked']/cards['games']:.0%}) · "
            f"break-even {1/price['odds']:.1%} · est. EV {estimated_ev(player):+.1%}")


def booking_digest(report, now, heading, details, previous=()):
    selected = shortlist(report, now, previous)
    rows = [ranked_row(i, p, f, now) for i, (p, f) in enumerate(selected, 1)]
    players = [p for p, _ in reviewed_players(report)]
    checked = sum(bool(p.get("cards") and p.get("cardPrice")) for p in players)
    no_odds = sum(not p.get("cardPrice") for p in players)
    no_history = sum(not p.get("cards") for p in players)
    gaps = Counter(fixture_gap(f["status"]) for f in report["fixtures"]
                   if f["status"] not in ("reviewed", NO_PLAYER, "below referee threshold","insufficient dated referee history",UNPRICED,MARKET_UNKNOWN))
    summary = [*heading]
    markets=Counter(f["bookingMarket"] for f in report["fixtures"] if "bookingMarket" in f)
    if markets:
        summary.append(f"Booking markets · {markets['priced']} priced · {markets['unpriced']} without fresh odds · {markets['unknown']} unverified")
        priced = [f for f in report["fixtures"] if f.get("bookingMarket")=="priced"]
        finished = sum(f["status"] in ("below referee threshold","insufficient dated referee history",NO_PLAYER)
                       or (f["status"]=="reviewed" and bool(f.get("players")) and all(
                           p.get("cards") and p.get("cardPrice") for p in f["players"])) for f in priced)
        summary.append(f"Priced fixtures · {finished} fully decided · {len(priced)-finished} incomplete")
    if gaps:
        summary.append("Incomplete fixtures · " + " · ".join(f"{n} {why}" for why, n in sorted(gaps.items())))
    summary.extend([f"{checked}/{len(players)} foul leaders had both booking history and odds · {len(rows)} selections",
                    f"{no_odds} without verified odds · {no_history} without verified booking history",
                    "Estimated EV uses the recent booking rate at the listed odds."])
    footer = "Full fixture and player breakdown attached."
    caption = "\n".join(summary)
    for i, row in enumerate(rows, 1):
        suffix = footer if i == len(rows) else f"All {len(rows)} ranked selections and coverage in the attachment."
        proposed = caption + "\n\n" + row
        if len((proposed + "\n\n" + suffix).encode("utf-16-le")) // 2 > 1024:
            footer = f"All {len(rows)} ranked selections and coverage in the attachment."
            break
        caption = proposed
    if not rows:
        caption += "\nNo upcoming booking passed the value screen."
    return caption + "\n\n" + footer, "\n\n".join(["\n".join(summary), *rows, details]), len(rows)


def value_digest(report, now, previous, previous_fouls):
    bookings=shortlist(report,now,previous)
    fouls=selected_fouls(report,now,previous_fouls)
    title=f"Player fouls & bookings · {date.fromisoformat(report['day']):%a %d %b}"
    rows=[]
    for p in fouls:
        start=datetime.fromisoformat(p["ko"]).astimezone(UK)
        strength="clears uncertainty check" if p.get("minimum") and p["odds"]>=p["minimum"] else "uncertain edge"
        rows.append(f"{p['playerName']} · {p['direction']} {p['line']:g} fouls committed\n"
                    f"{p['odds']:.2f} {p['book']} · est. EV {p['ev']:+.1%} · {p['hits']}/{p['starts']} starts · {strength}\n"
                    f"{p['fixture']} · {start:%H:%M UK} · {p['lineup']} XI · odds checked {p['observed'][11:16]} UTC")
    cards=[ranked_row(i,p,f,now) for i,(p,f) in enumerate(bookings,1)]
    checks=[f.get("foulCheck",{}) for f in report["fixtures"]]
    incomplete=sum(c.get("status") not in ("checked","referee outside watch","no fresh foul market") for c in checks)
    missing_prices=sum(c.get("status")=="no fresh foul market" for c in checks)
    booking_gaps=sum(f["status"] not in ("reviewed",NO_PLAYER,"below referee threshold","insufficient dated referee history")
                     or (f["status"]=="reviewed" and any(not p.get("cards") or not p.get("cardPrice") for p in f.get("players",[])))
                     for f in report["fixtures"])
    header=f"{title}\nFouls {len(rows)} · Bookings {len(cards)}"
    coverage=(f"{len(checks)} fixtures · foul checks incomplete for {incomplete}, no qualifying-priced foul market for {missing_prices}"
              f" · booking evidence or odds incomplete for {booking_gaps}.")
    if report.get("calendarGaps"):
        coverage+=" Calendar coverage partial."
    entries=[*rows,*cards]
    full="\n\n".join([header,*entries,coverage])
    if len(full.encode("utf-16-le"))//2<=1024:
        return full,full+"\n",len(entries)
    caption=header
    footer="All qualifying lines are in the attached shortlist.\n"+coverage
    for row in entries:
        proposed=caption+"\n\n"+row
        if len((proposed+"\n\n"+footer).encode("utf-16-le"))//2>1024:
            break
        caption=proposed
    return caption+"\n\n"+footer,full+"\n",len(entries)


def digest(report, now, previous=(), previous_fouls=()):
    if report.get("foulsChecked"):
        return value_digest(report,now,previous,previous_fouls)
    leaders = []
    statuses = Counter()
    details = []
    for fixture in report["fixtures"]:
        kickoff = datetime.fromisoformat(fixture["ko"])
        statuses[fixture["status"]] += 1
        details.extend(["", f"{kickoff.astimezone(UK):%a %H:%M UK} · {fixture['league']} · "
                        f"{fixture['home']} v {fixture['away']}", display_reason(fixture["status"])])
        sample = fixture.get("refSample")
        if sample and "decision" in sample:
            details.append(f"{fixture['referee']} · verified range {sample['minMean']:.2f}–{sample['maxMean']:.2f} "
                           f"yellows per match over {sample['minGames']}–{sample['maxGames']} dated matches")
        elif sample:
            details.append(f"{fixture['referee']} · {sample['yellows']} yellows in {sample['games']} matches "
                           f"({sample['mean']:.2f}/match), {sample['first']} to {sample['last']}")
        if "eligibleStarters" in fixture:
            details.append(f"{fixture['eligibleStarters']}/22 starters with qualifying foul records")
        if not fixture.get("players"):
            continue
        for player in fixture["players"]:
            if kickoff > now:
                leaders.append((player, fixture))
            details.append(f"  {player['player']} ({player['team']}, {player['lineup']} XI) · "
                           f"{player['fouls']} fouls committed in {player['apps']} appearances · "
                           f"{player['perGame']:.2f}/appearance · {player['per90']:.2f}/90 · {player['minutes']} min")

    leaders.sort(key=lambda entry: (-entry[0]["perGame"], -entry[0]["per90"], -entry[0]["minutes"],
                                    entry[1]["ko"], entry[0]["id"]))
    current = report.get("screenVersion",1)>=2
    title = f"{'Player booking watch' if current else 'Player foul watch'} · {date.fromisoformat(report['day']):%a %d %b}"
    if report["preview"]:
        title += " · rehearsal"
    reviewed = statuses["reviewed"]
    below = statuses["below referee threshold"]
    thin = statuses["insufficient dated referee history"]
    unpriced = statuses[UNPRICED]
    missing = len(report["fixtures"]) - reviewed - below - thin - unpriced - statuses[NO_PLAYER]
    history = f" · {thin} below referee sample minimum" if thin else ""
    odds_gap = f" · {unpriced} without a priced market" if unpriced else ""
    coverage = f"{len(report['fixtures'])} fixtures · {reviewed} reviewed · {below} below referee cutoff{history}{odds_gap} · {missing} incomplete"
    caption = [title, coverage]
    if report["calendarGaps"]:
        caption.append("Calendar coverage incomplete.")
    if not current and not leaders:
        caption.append("No upcoming player foul leaders with verified data.")
    for player, fixture in ([] if current else leaders[:3]):
        kickoff = datetime.fromisoformat(fixture["ko"]).astimezone(UK)
        sample = fixture["refSample"]
        caption.extend(["", f"{player['player'][:50]} · {player['fouls']} fouls in {player['apps']} appearances "
                        f"({player['perGame']:.2f}/game)",
                        f"{fixture['home'][:28]} v {fixture['away'][:28]} · {kickoff:%H:%M UK} · {player['lineup']} XI",
                        f"Ref {fixture['referee'][:35]} · {sample['mean']:.2f} yellows/game ({sample['games']} games)"])
    if current:
        details.extend(["","Booking prices and player records",
                        "Last 20 club appearances with minutes. A booking is one or more yellows. Odds are the best returned for that player at over 0.5 with stale markets excluded (12-hour provider window).",
                        "Possible value is a historical screen: at least ten appearances, five starts, both booking rates above the odds-implied chance and the one-sided 90% Wilson lower bound for appearances also above it. It is not a calibrated match probability."])
        for p, f in reviewed_players(report):
            c,price=p.get("cards"),p.get("cardPrice")
            rec=(f"{c['cards']} yellows in {c['games']} appearances ({c['perAppearance']:.2f}/app); "
                 f"booked in {c['booked']}/{c['games']} appearances and {c['bookedStarts']}/{c['starts']} starts"
                 if c else display_reason(p.get("historyStatus","history unavailable")))
            market=(f"{price['odds']:.2f} {price['book']} ({100/price['odds']:.1f}% implied)" if price else display_reason(p.get("priceStatus","odds unavailable")))
            details.append(f"{f['home']} v {f['away']} · {p['player']} · {rec} · {market} · {p.get('cardAssessment','unchecked')}")
    body = [title, coverage,
            f"Referee screen: at least {MIN_YELLOWS:.1f} yellow cards per match in {MIN_REF_GAMES}+ dated games "
            "over the past year (up to 50 games, all competitions).",
            f"Up to three likely starters per match, ranked across both teams by season fouls committed per appearance. "
            f"Minimum {MIN_MINUTES} minutes and three appearances. Ties use fouls per 90, then minutes.",
            "Coverage includes the five major domestic leagues and other senior fixtures listed with a referee appointment.",
            "Calendar gaps: " + ("; ".join(map(display_reason,report["calendarGaps"])) or "none identified in the checked lists"),
            *details]
    if current:
        return booking_digest(report, now, caption, "\n".join(body[2:])+"\n",previous)
    caption.append("\nFull match-by-match list attached.")
    return "\n".join(caption), "\n".join(body)+"\n", len(leaders)


def deliver(store, report, now):
    if report["preview"] or date.fromisoformat(report["day"]) != now.astimezone(UK).date():
        raise ValueError("Only today's live edition can be delivered")
    key = f"{PREFIX}/{report['day']}/delivery.json"
    previous = store.get(key)
    if previous and previous.get("state") == "sent":
        if report.get("screenVersion", 1) < 2:
            return
        edit_key=f"{PREFIX}/{report['day']}/booking-amendment.json"
        receipt=store.get(edit_key) or previous
        if receipt.get("digestVersion")==DIGEST_VERSION and receipt.get("reportCompleted")==report.get("completed"):
            return
        displayed = {tuple(k) for k in receipt.get("selection",[])}
        displayed_fouls=set(receipt.get("foulSelection",[]))
        foul_after=[p["id"] for p in selected_fouls(report,now,displayed_fouls)]
        after = [[f["id"], p["id"]] for p,f in shortlist(report,now,displayed)]
        if report.get("lookupRecovery") and receipt.get("digestVersion")==DIGEST_VERSION and not (
                ({tuple(k) for k in after} - displayed) or (set(foul_after) - displayed_fouls)):
            return
        caption,body,_=digest(report,now,displayed,displayed_fouls)
        endpoint,chat=telegram_private()
        mid=previous["message_id"]
        response=http.post(endpoint+"/editMessageMedia",data={"chat_id":chat,"message_id":mid,
            "media":json.dumps({"type":"document","media":"attach://report","caption":caption})},
            files={"report":(f"booking-watch-{report['day']}.txt",body.encode("utf-8"),"text/plain")}, timeout=30)
        msg=payload(response)
        result=msg.get("result") or {}
        if not msg.get("ok") or result.get("message_id")!=mid or str((result.get("chat") or {}).get("id"))!=chat:
            raise RuntimeError("Original digest edit not acknowledged")
        save_report(store,edit_key,{"state":"edited","selection":after,"at":now.isoformat(),"message_id":mid,
                                  "foulSelection":foul_after,"digestVersion":DIGEST_VERSION,"reportCompleted":report.get("completed")})
        return
    caption, body, _ = digest(report, now)
    endpoint, chat = telegram_private()
    if not store.put(key, {"state":"sending", "at":now.isoformat()}, replace=False):
        if store.get(key, {}).get("state") == "sent":
            return
        raise RuntimeError("Uncertain delivery; verify original message before repeating")
    # Keep network retries outside sendDocument: an unacknowledged send may already be visible.
    response = http.post(endpoint+"/sendDocument", data={"chat_id":chat,"caption":caption},
                         files={"document":(f"player-foul-watch-{report['day']}.txt",body.encode("utf-8"),"text/plain")}, timeout=30)
    msg = payload(response)
    if not msg.get("ok") or not msg.get("result",{}).get("message_id"):
        raise RuntimeError("Digest delivery not acknowledged")
    save_report(store,key, {"state":"sent","at":now.isoformat(),"message_id":msg["result"]["message_id"],
                            "digestVersion":DIGEST_VERSION if report.get("screenVersion",1)>=2 else 1,
                            "reportCompleted":report.get("completed"),
                            "foulSelection":[p["id"] for p in selected_fouls(report,now)],
                            "selection":[[f["id"],p["id"]] for p,f in shortlist(report,now)]})


def save_report(store,key,value,replace=True):
    for attempt in range(3):
        try:
            return store.put(key,value,replace=replace)
        except (requests.Timeout,requests.ConnectionError,RemoteError) as error:
            if isinstance(error,RemoteError) and error.status_code not in (408,429,500,502,503,504):
                raise
            try:
                actual=store.get(key)
            except (requests.Timeout,requests.ConnectionError):
                actual=None
            if actual==value:
                return True
            if actual is not None and not replace:
                return False
            if attempt==2:
                raise
            sleep(1+2*attempt)


def runner_edition_path():
    if os.environ.get("GITHUB_ACTIONS")=="true":
        run=os.environ["GITHUB_RUN_ID"]
        attempt=os.environ["GITHUB_RUN_ATTEMPT"]
        return Path(os.environ["RUNNER_TEMP"])/f"referee-edition-{run}-{attempt}.json"
    return None


def read_runner_edition(path, day):
    report=json.loads(path.read_text(encoding="utf-8"))
    if (report.get("day")!=str(day) or report.get("preview") is not False or
            report.get("foulsChecked") is not True or not report.get("completed")):
        raise ValueError("The runner has no completed live foul and booking edition for today")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["scan","deliver","preview"])
    parser.add_argument("--day", type=date.fromisoformat)
    args = parser.parse_args()
    today = datetime.now(UK).date()
    day = args.day or today
    preview = args.mode == "preview"
    if day != today and not preview:
        parser.error("Only a rehearsal accepts a different date")
    folder = f"{PREFIX}/rehearsals/{os.environ.get('GITHUB_RUN_ID','local')}-{os.environ.get('GITHUB_RUN_ATTEMPT','1')}" if preview else PREFIX
    key = f"{folder}/{day}/report.json"
    stage_key=f"{folder}/{day}/booking-v{SCREEN_VERSION}"
    store = Store()
    handoff=runner_edition_path()
    if args.mode=="deliver" and handoff is not None:
        deliver(store,read_runner_edition(handoff,day),datetime.now(UTC))
        print("Private delivery acknowledged for this run's saved edition")
        return
    report = store.get(key)
    final=store.get(stage_key+"-final.json")
    completed=store.get(stage_key+"-complete.json")
    recovery_key=stage_key+"-lookup-recovery.json"
    recovery=store.get(recovery_key) if not preview and completed else None
    if args.mode == "deliver":
        report=(recovery if recovery and recovery["lookupRecovery"]["done"] else None) or completed or final or report
        if report is None:
            raise RuntimeError("Edition missing from private storage")
        deliver(store, report, datetime.now(UTC))
        print("Private delivery acknowledged")
        return
    if completed and not preview and (store.get(f"{folder}/{day}/delivery.json") or {}).get("state")=="sent":
        if (not recovery or not recovery["lookupRecovery"]["done"]
                or recovery["lookupRecovery"].get("revision") != COVERAGE_REVISION):
            recovery=recover_lookups(Reads(Provider(store),max_reads=DAILY_READ_LIMIT),recovery or completed,
                                     lambda data: save_report(store,recovery_key,data))
        report=recovery
        if not report.get("foulFollowup"):
            check_foul_edition(Reads(Provider(store),max_reads=DAILY_READ_LIMIT),report,retry=report.get("foulsChecked",False))
            report["foulFollowup"]=True
            save_report(store,recovery_key,report)
        if store.get(key)!=report:
            save_report(store,key,report)
    upgrade = bool(report and not preview and report.get("screenVersion",1)<SCREEN_VERSION)
    if report is None or upgrade or not report.get("remainingChecked"):
        if upgrade:
            save_report(store,f"{folder}/{day}/original.json",report,replace=False)
        if final is None and completed is None:
            progress=store.get(stage_key+"-players.json") or store.get(stage_key+"-referees.json")
            def checkpoint(name,data):
                save_report(store,stage_key+"-"+name+".json",data,replace=False)
            final=screen(Reads(Provider(store)),day,preview,previous=report,checkpoint=checkpoint,resume=progress)
            if not save_report(store,stage_key+"-final.json",final,replace=False):
                final=store.get(stage_key+"-final.json")
                if not final:
                    raise RuntimeError("Private revision could not be verified")
        if completed is None:
            completed=use_remaining(Reads(Provider(store)),final)
            check_foul_edition(Reads(Provider(store),max_reads=260),completed)
            if not save_report(store,stage_key+"-complete.json",completed,replace=False):
                completed=store.get(stage_key+"-complete.json")
                if not completed:
                    raise RuntimeError("Completed report could not be verified")
        replace=report is not None
        report=completed
        if not save_report(store,key,report,replace=replace):
            report = store.get(key)
    _, _, count = digest(report, datetime.now(UTC))
    if args.mode=="scan" and handoff is not None:
        scratch=handoff.with_suffix(".tmp")
        scratch.write_text(json.dumps(report,allow_nan=False),encoding="utf-8")
        scratch.replace(handoff)
    statuses = Counter(f["status"] for f in report["fixtures"])
    print(f"Private report saved. Fixtures={len(report['fixtures'])}, reviewed={statuses['reviewed']}, "
          f"below={statuses['below referee threshold']}, upcoming_leaders={count}, calendar gaps={len(report['calendarGaps'])}, reads={report['reads']}")
    if preview and (not report["fixtures"] or (not any(f.get("refSample") for f in report["fixtures"])
                        and not all(f.get("bookingMarket")=="unpriced" for f in report["fixtures"]))):
        raise RuntimeError("Rehearsal could not verify a dated referee record")


if __name__ == "__main__":
    main()
