"""Archive football player returns, teamsheets and incident revisions on the hosted clock."""
import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import os
import re
import time

import requests

from hosted_match_store import PREFIX, checksum, current_path, load_payload, save_observation, save_receipt
from published_team_context_job import ORIGIN_HASH, dated
from soccer_data_feed import PrivateStore

UTC = timezone.utc
LEAGUES = (1, 3, 4, 5, 6, 7, 8, 83)
FINAL = ("lineups", "incidents", "player-stats", "stats")
DAILY_READS = 800
BLOCK = 5
RETRY_PAUSE_SECONDS = 3
FIELDS = ("id", "league_id", "season_id", "event_date", "home_team_id", "away_team_id",
          "home_team", "away_team", "status", "home_score", "away_score", "home_coach_id",
          "away_coach_id", "referee_id", "venue_id", "extra_time_score", "penalty_shootout",
          "round_number", "stage", "replaced_by")


class StopBudget(Exception):
    pass


class SourceFailure(Exception):
    pass


class Reader:
    def __init__(self, store, limit):
        self.store = store
        self.limit = limit
        self.used = self.credit = 0
        self.day = datetime.now(UTC).date().isoformat()
        self.ledger = PREFIX + "usage/" + self.day
        self.slot = (store.get(self.ledger + "/cursor.json") or {}).get("next", 0)
        config = store.get("published-team-xg-v1/connection.json") or {}
        self.origin = config.get("origin", "").rstrip("/")
        if checksum(self.origin.encode()) != ORIGIN_HASH:
            raise ValueError("Unexpected private connection")
        self.session = requests.Session()
        self.session.headers["Authorization"] = "Token " + os.environ["FOOTBALL_CONTEXT_KEY"]
        self.available = None

    def _spend(self):
        """Take one read from the run, the shared reserve and the day's hosted allowance, or stop."""
        if self.day != datetime.now(UTC).date().isoformat() or self.used >= self.limit:
            raise StopBudget("per-run allowance or UTC rollover")
        if self.available is not None and self.available <= 250:
            raise StopBudget("shared football reserve")
        if self.credit == 0:
            while self.slot < DAILY_READS // BLOCK:
                slot = self.slot
                self.slot += 1
                if self.store.put(self.ledger + f"/{slot:03}.json", {"size": BLOCK}, replace=False):
                    self.credit = BLOCK
                    self.store.put(self.ledger + "/cursor.json", {"next":self.slot})
                    break
            else:
                raise StopBudget("daily hosted allowance")
        self.credit -= 1
        self.used += 1

    def get(self, path, params=None):
        self._spend()
        try:
            res = self.session.get(self.origin + path, params=params, timeout=(5, 18), allow_redirects=False)
        except requests.RequestException:
            # One dropped request must not end the whole collection. Try once more after a short pause;
            # the second attempt is a read like any other and is counted the same way.
            self._spend()
            time.sleep(RETRY_PAUSE_SECONDS)
            try:
                res = self.session.get(self.origin + path, params=params, timeout=(5, 18), allow_redirects=False)
            except requests.RequestException:
                raise SourceFailure("football service connection failed") from None
        remaining = re.search(r'"football"\s*;\s*r=(\d+)', res.headers.get("ratelimit", ""))
        if remaining:
            self.available = int(remaining.group(1))
        if res.status_code == 429:
            raise StopBudget("provider rate limit")
        if res.status_code == 404 and path != "/api/v2/events/":
            return None
        if res.status_code != 200:
            raise SourceFailure("football service returned HTTP " + str(res.status_code))
        return res.json()


def list_fixtures(reader, league, start, end):
    results = []
    offset = 0
    while True:
        page = reader.get("/api/v2/events/", dict(league_id=league, date_from=str(start),
                          date_to=str(end), limit=200, offset=offset))
        for row in page["results"]:
            if (row["league_id"] != league or not start <= dated(row["event_date"]).date() <= end
                    or type(row["id"]) is not int or row["id"] <= 0 or not row["home_team_id"]
                    or not row["away_team_id"] or row["home_team_id"] == row["away_team_id"]):
                raise ValueError("Invalid calendar identity")
            results.append({k:row.get(k) for k in FIELDS})
        if not page.get("next"):
            return results
        if not page["results"] or offset >= 2000:
            raise ValueError("Invalid calendar pagination")
        offset += len(page["results"])


def fixture_phase(f, now):
    if f["replaced_by"]:
        return "inactive"
    status = f["status"]
    if status == "finished" and all(type(f[k]) is int and f[k]>=0 for k in ("home_score","away_score")):
        return "final"
    if status in ("live", "inprogress", "in_progress", "halftime"):
        return "live"
    if status in ("notstarted", "scheduled", "upcoming", "not_started"):
        return "prematch" if now < dated(f["event_date"]) else "awaiting-status"
    return "inactive"


def validate(family, doc, f):
    if doc is None:
        return "unavailable"
    if doc.get("event_id") != f["id"]:
        raise ValueError("Mismatched football event")
    if family == "lineups":
        kind = doc.get("lineup_status")
        if kind not in ("predicted", "confirmed"):
            return "unavailable"
        for side in ("home", "away"):
            team = (doc.get("lineups") or {}).get(side) or {}
            players = team.get("players") or []
            if team.get("team_id") != f[side + "_team_id"] or len(players) != 11:
                return "incomplete"
            ids = [p.get("id") for p in players]
            if not all(ids) or len(set(ids)) != 11:
                return "incomplete"
        return kind
    if family == "player-stats":
        rows = doc.get("player_stats") or []
        teams = {f["home_team_id"], f["away_team_id"]}
        if not rows or doc.get("count",len(rows)) != len(rows):
            return "incomplete"
        if any(p.get("event_id") != f["id"] or p.get("team_id") not in teams or not p.get("player_id") for p in rows):
            raise ValueError("Mismatched player-stat identity")
        if {p["team_id"] for p in rows if (p.get("minutes_played") or 0) > 0} != teams:
            return "incomplete"
    if family == "incidents" and not doc.get("incidents"):
        return "incomplete"
    if family == "stats" and not all((doc.get("stats") or {}).get(s) for s in ("home", "away")):
        return "incomplete"
    return "available"


def tasks_for(f, checks, now, replay=False):
    phase = fixture_phase(f,now)
    minutes = (dated(f["event_date"]) - now).total_seconds()/60
    if phase == "final":
        families = FINAL
    elif phase == "live":
        families = ("incidents","lineups")
    elif phase == "prematch" and minutes <= 48*60:
        families = ("lineups",)
    else:
        return []
    tasks = []
    for family in families:
        old = checks.get(family,{})
        status = old.get("status")
        age = (now-dated(old["last_checked"])).total_seconds()/60 if old else float("inf")
        if phase == "final":
            good = status == ("confirmed" if family=="lineups" else "available") and old.get("phase")=="final"
            if good:
                if replay or minutes < -4*1440 or age < 1440:
                    continue
                priority = 6
            else:
                if old.get("phase")=="final" and age < 120:
                    continue
                priority = 4
        elif phase == "live":
            if family=="lineups" and status=="confirmed":
                continue
            if age < 18 and old.get("phase")==phase:
                continue
            priority = 1
        else:
            if age < (18 if minutes <= 100 else 90 if minutes <= 360 else 360):
                continue
            if minutes <= 100:
                priority = 0
            elif minutes <= 24 * 60:
                priority = 2
            else:
                priority = 3 if not old else 5
        tasks.append((priority,old.get("last_checked",""),abs(minutes),f["id"],family))
    return tasks


def fetch_calendars(store, reader, leagues, start, end):
    rows = {}
    for league in leagues:
        for f in list_fixtures(reader,league,start,end):
            rows[f["id"]] = f
    day = start
    while day <= end:
        path = PREFIX + "calendar/" + str(day) + ".json"
        saved = store.get(path)
        before = saved or {"fixtures":[]}
        by_id = {r["id"]:r for r in before["fixtures"] if r["league_id"] not in leagues}
        by_id.update({k:f for k,f in rows.items() if dated(f["event_date"]).date() == day})
        after = {"fixtures":sorted(by_id.values(),key=lambda f:(f["event_date"],f["id"]))}
        # A day with no fixtures is still written: readers need to know it was checked and empty.
        if saved is None or before != after:
            store.put(path,after)
        day += timedelta(days=1)
    return rows


def unresolved_final(item):
    checks = item["checks"]
    return [family for family in FINAL if checks.get(family,{}).get("phase") != "final"
            or checks[family].get("status") != ("confirmed" if family == "lineups" else "available")]


def verify_replay(store, listed, now):
    totals = Counter()
    missing = 0
    for f in listed.values():
        if fixture_phase(f, now) != "final":
            continue
        totals["finals"] += 1
        state = store.get(current_path(f["id"])) or {}
        good = state.get("fixture") == f
        for family in FINAL:
            ref = state.get("resources",{}).get(family) or {}
            expect = "confirmed" if family == "lineups" else "available"
            if (ref.get("phase") != "final" or ref.get("status") != expect
                    or family in state.get("unverified_rechecks",{})):
                good = False
                continue
            body = load_payload(store, ref)
            if validate(family, body, f) != expect:
                good = False
                continue
            totals[family] += 1
            if family == "player-stats":
                totals["player_rows"] += len(body["player_stats"])
        if good:
            totals["complete"] += 1
        else:
            missing += 1
    return {**totals, "incomplete": missing}


def collect(store, reader, start, end, leagues, replay=False):
    now = datetime.now(UTC)
    path = PREFIX + "queue.json"
    queue = store.get(path) or {}
    try:
        listed = fetch_calendars(store,reader,leagues,start,end)
    except (StopBudget, SourceFailure) as exc:
        return dict(window=[str(start),str(end)],listed=None,requested_families=None,
                    counts={},deferred=None,invalid=0,provider_reads=reader.used,stop=str(exc))
    for key,f in listed.items():
        item = queue.setdefault(str(key),{"checks":{}})
        old = item.get("fixture") or {}
        if old and any(old[k]!=f[k] for k in ("event_date","home_team_id","away_team_id")):
            item["checks"] = {}
        item["fixture"] = f
        item.pop("missing_from_calendar",None)
    if not replay:
        for item in queue.values():
            f = item["fixture"]
            if f["id"] not in listed and start <= dated(f["event_date"]).date() <= end and f["league_id"] in leagues:
                item["missing_from_calendar"] = True
            elif f["id"] in listed:
                item.pop("missing_from_calendar",None)
    store.put(path,queue)
    selected = [queue[str(k)] for k in listed] if replay else list(queue.values())
    tasks = sorted(t for item in selected if not item.get("missing_from_calendar")
                   for t in tasks_for(item["fixture"],item["checks"],now,replay))
    counts = Counter()
    states = {}
    errors = 0
    stop = None
    try:
        for _,_,_,key,family in tasks:
            f = queue[str(key)]["fixture"]
            if key not in states:
                state = store.get(current_path(key)) or {"resources":{}, "lineup_stages":{}}
                old = state.get("fixture") or {}
                if old and any(old[k]!=f[k] for k in ("event_date","home_team_id","away_team_id")):
                    state = {"resources":{}, "lineup_stages":{}}
                state["fixture"] = f
                states[key] = state
            state = states[key]
            try:
                doc = reader.get(f"/api/v2/events/{key}/{family}/")
                status = validate(family,doc,f)
            except (ValueError,KeyError,TypeError):
                errors += 1
                counts["invalid_"+family] += 1
                seen = datetime.now(UTC).isoformat()
                rejected = dict(status="invalid",phase=fixture_phase(f,dated(seen)),last_checked=seen)
                state.setdefault("unverified_rechecks",{})[family] = rejected
                queue[str(key)]["checks"][family] = rejected
                store.put(current_path(key),state)
                continue
            seen = datetime.now(UTC).isoformat()
            phase = fixture_phase(f,dated(seen))
            # Keep a verified body available if a recheck later comes back blank.
            if doc is not None:
                save_observation(store,state,family,doc,seen,phase,status)
            else:
                state.setdefault("unverified_rechecks",{})[family] = dict(status=status,last_checked=seen,phase=phase)
                store.put(current_path(key),state)
            queue[str(key)]["checks"][family] = dict(status=status,phase=phase,last_checked=seen)
            counts[family+"_"+status] += 1
    except (StopBudget, SourceFailure) as e:
        stop = str(e)
    finally:
        # Bodies and per-match pointers were already committed even if this run is interrupted.
        for key in list(queue):
            item = queue[key]
            f = item["fixture"]
            if dated(f["event_date"]) >= now - timedelta(days=18):
                continue
            pending = unresolved_final(item)
            if item.get("missing_from_calendar") or (pending and fixture_phase(f, now) != "inactive"):
                store.put(PREFIX+"review/"+key+".json",dict(fixture=f, outstanding=pending,
                          missing_from_calendar=bool(item.get("missing_from_calendar")), flagged_at=now.isoformat()))
            del queue[key]
        store.put(path,queue)
    result = dict(window=[str(start),str(end)],listed=len(listed),requested_families=len(tasks),
                  counts=dict(counts),deferred=len(tasks)-sum(counts.values()), invalid=errors,
                  provider_reads=reader.used,stop=stop)
    if replay:
        result["readback"] = verify_replay(store, listed, now)
    return result


def main():
    import json
    p = argparse.ArgumentParser()
    p.add_argument("--replay-from", default="")
    p.add_argument("--replay-to", default="")
    p.add_argument("--league", type=int, choices=LEAGUES)
    args = p.parse_args()
    now = datetime.now(UTC)
    replay = bool(args.replay_from or args.replay_to)
    if replay:
        start,end = date.fromisoformat(args.replay_from),date.fromisoformat(args.replay_to)
        if not args.league or not 0 <= (end-start).days <= 6 or not now.date()-timedelta(days=16) <= start <= end <= now.date():
            p.error("Replay requires one competition and up to seven recent dates")
    else:
        start,end = now.date()-timedelta(days=(8 if now.hour<7 else 3)),now.date()+timedelta(days=2)
    store = PrivateStore()
    reader = Reader(store,96 if replay else 64)
    result = collect(store,reader,start,end,[args.league] if args.league else LEAGUES,replay)
    result.update(at=datetime.now(UTC).isoformat(),mode="replay" if replay else "daily")
    key = os.environ.get("GITHUB_RUN_ID",str(time.time_ns())) + "-" + os.environ.get("GITHUB_RUN_ATTEMPT","1")
    save_receipt(store,key,result)
    print(json.dumps(result))
    if result["stop"]:
        print("::warning::Football collection stopped early. Outstanding coverage is recorded in the private receipt.")
    if (result["invalid"] or (result["stop"] and str(result["stop"]).startswith("football service"))
            or (replay and (result["stop"] or result["deferred"] or not result.get("readback",{}).get("finals")
                            or result["readback"]["incomplete"]))):
        raise SystemExit("Match evidence requires coverage review")


if __name__ == "__main__":
    main()
