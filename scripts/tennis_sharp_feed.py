"""Private quarter-hour snapshots of the tennis sharp feed pre-match board: ATP, Challenger, WTA and ITF."""
import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import requests
import price_drop_watch as watch
import desk_games
import desk_davis

BOOK = "Pinnacle"
SOURCE = "Tennis sharp feed"
BUCKET = "tennis-price-moves-private"
VERSION = 1
MAX_GAP = timedelta(minutes=40)


def utc(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, OverflowError):
        return None


def quote(value):
    try:
        price = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return price if math.isfinite(price) and price > 1 else None


def valid_limit_amount(raw):
    if isinstance(raw, bool):
        return None
    try:
        amount = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(amount) or amount < 0:
        return None
    return amount


def reported_market_max(market):
    """Only a maximum attached to this exact priced object travels with a selection."""
    amount = valid_limit_amount(market.get("max"))
    if amount is None:
        return None
    limit = {"amount": amount}
    currency = market.get("currency")
    if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency):
        limit["currency"] = currency
    return limit


def period_limits(period):
    """Keep separately named period caps for later verification of their meaning and units."""
    metadata = period.get("meta")
    if not isinstance(metadata, dict):
        return {}
    limits = {}
    for field, raw in metadata.items():
        if field.startswith("max_"):
            amount = valid_limit_amount(raw)
            if amount is not None:
                limits[field] = amount
    return limits


def game_market_sample(board, matches, observed):
    parents={(m["league"],m["start"],frozenset((m["home"],m["away"]))):m for m in matches.values()
             if desk_davis.market(m["league"]) != "tie"}
    samples={}
    def odds(value):
        try: return math.isfinite(float(value)) and float(value)>1
        except (TypeError,ValueError): return False
    for event in board["events"]:
        if not isinstance(event,dict) or event.get("event_type")!="prematch" or str(event.get("sport_id"))!="2" or event.get("is_have_odds") is not True:continue
        names=[str(event.get(s) or "") for s in ("home","away")]
        if not all(n.endswith(" (Games)") for n in names):continue
        names=[n.removesuffix(" (Games)") for n in names]
        try:
            stamp=datetime.fromisoformat(event["starts"].replace("Z","+00:00"))
            if stamp.tzinfo is None or stamp<=observed:continue
            stamp=stamp.astimezone(timezone.utc).isoformat()
        except (TypeError,ValueError,KeyError,AttributeError):continue
        m=parents.get((event.get("league_name"),stamp,frozenset(names)))
        if not m:continue
        parent_id=str(event.get("parent_id") or "")
        if parent_id not in ("","0",m["id"]):continue
        periods=event.get("periods")
        p=periods.get("num_0") if isinstance(periods,dict) else None
        if not isinstance(p,dict) or str(p.get("number",0))!="0" or str(p.get("status","")).lower() not in ("o","open","1"):continue
        key=m["id"]
        if key in samples:
            samples[key]=None
            continue
        record={"home":names[0],"away":names[1],"start":m["start"],"tour":m["tour"],"games_id":str(event.get("event_id") or "")}
        caps = period_limits(p)
        if caps:
            record["period_limits"] = caps
        for market,field,first,second in (("spreads","hdp","home","away"),("totals","points","over","under")):
            lines={}
            ladder=p.get(market)
            for k,v in (ladder.items() if isinstance(ladder,dict) else ()):
                if not isinstance(v,dict) or v.get("is_suspended") or v.get("suspended"):continue
                try:line=float(v[field])
                except (ValueError,TypeError,KeyError):continue
                try: agrees=float(k)==line
                except (ValueError,TypeError):agrees=False
                if not agrees or not math.isfinite(line) or (market=="totals" and line<12) or not all(odds(v.get(s)) for s in (first,second)):continue
                lines[str(line)]=[float(v[first]),float(v[second])]
                limit = reported_market_max(v)
                if limit is not None:
                    record.setdefault("limits", {}).setdefault(market, {})[str(line)] = limit
            record[market]=lines
        samples[key]=record
    return {k:v for k,v in samples.items() if v and (v["spreads"] or v["totals"])}


def event_tournament(event):
    """Retain optional feed identifiers and labels separately from the betting record."""
    def clean(value):
        if not isinstance(value, str) or len(value) > 120:
            return ""
        return " ".join(value.split())

    def identifier(value):
        if type(value) is int:
            value = str(value)
        return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value) else ""

    hints = {}
    for field in ("league", "tournament", "competition", "category"):
        raw = event.get(field)
        nested = raw if isinstance(raw, dict) else {}
        if value := identifier(event.get(field + "_id")) or identifier(nested.get("id")):
            hints[field + "_id"] = value
        if field != "league":
            if value := clean(event.get(field + "_name")) or clean(nested.get("name")) or clean(raw):
                hints[field + "_name"] = value

    tournament = event.get("tournament")
    city = (clean(event.get("venue_city")) or clean(event.get("tournament_city"))
            or (clean(tournament.get("city")) if isinstance(tournament, dict) else ""))
    name = next((label for field in ("tournament_name", "competition_name", "category_name")
                 if (label := hints.get(field)) and label.casefold() not in
                 {"atp", "atp challenger", "challenger", "wta", "wta 125", "wta 125k"}), "")
    hints.update({key: value for key, value in (("name", name), ("city", city)) if value})
    return hints


ITF = re.compile(r"^ITF\s+(Men|Women)\b", re.I)
NOT_SINGLES = r"doubles|outright|special|\(games\)|\(sets\)|/|\btbd\b|winner of|^qualifier$"


def board_rows(board, observed):
    if not isinstance(board, dict) or str(board.get("sport_id")) != "2" or not isinstance(board.get("events"), list):
        raise ValueError("Missing full tennis board")
    rows, counts, conflicts, fixtures = {}, Counter(), set(), {}
    listings, tournament_hints = {}, {}
    period_status = Counter()
    explicit_live_ids, explicit_live_pairs = set(), set()
    for event in board["events"]:
        if not isinstance(event, dict):
            raise ValueError("Invalid board event")
        if str(event.get("sport_id")) == "2" and event.get("event_type") == "live":
            sides = tuple(sorted(str(event.get(k) or "").strip().casefold() for k in ("home", "away")))
            if all(sides) and sides[0] != sides[1]:
                explicit_live_pairs.add((str(event.get("league_name") or "").strip().casefold(), sides))
                if event.get("event_id"): explicit_live_ids.add(str(event["event_id"]))
        league = str(event.get("league_name") or "").strip()
        circuit = re.match(r"^(ATP|WTA)(?:\s|$)", league, re.I)
        itf = ITF.match(league)
        davis = desk_davis.market(league)
        united = bool(desk_davis.UNITED.match(league))
        if (desk_davis.DAVIS.match(league) and not davis) or not (circuit or davis or united or itf):
            counts["other_tour"] += 1
            continue
        names = [str(event.get(side) or "").strip() for side in ("home", "away")]
        if davis and not desk_davis.valid_sides(davis, names):
            counts["davis_unverified_sides"] += 1
            continue
        # Only singles that say whose tour they belong to. The log names the league, so a new spelling is seen.
        if united and not desk_davis.united_tour(league, [n.removesuffix(" (Games)") for n in names]):
            counts["united_cup_unclear"] += 1
            continue
        if (len(set(n.casefold() for n in names)) != 2 or not all(names)
                or re.search(NOT_SINGLES, " ".join([league, *names]), re.I)
                or (davis != "tie" and any(" & " in n for n in [league, *names]))
                or any(re.fullmatch(r"(?:qualifier|bye|q\d?|-)", n, re.I) for n in names)):
            counts["non_match_winner_or_placeholder"] += 1
            continue
        event_id, start = str(event.get("event_id") or ""), utc(event.get("starts"))
        if (not event_id.isdigit() or int(event_id) == 0 or str(event.get("sport_id")) != "2"
                or event.get("event_type") != "prematch" or not start or start <= observed):
            counts["unverified_prematch"] += 1
            continue
        identity = [league.casefold(), *sorted(n.casefold() for n in names)]
        uid = hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()[:32]
        tour = "ATP" if davis else desk_davis.united_tour(league) if united else "ITF " + itf[1].title() if itf else circuit[1].upper()
        if tour == "ATP" and "challenger" in league.lower():
            tour = "Challenger"
        elif tour == "WTA" and re.match(r"^WTA\s+125k?\b", league, re.I):
            tour = "WTA 125"
        listing = dict(id=event_id, fixture=uid, league=league, tour=tour,
                       home=names[0], away=names[1], start=start.isoformat())
        if event_id in listings and listings[event_id] != listing:
            conflicts.add(event_id)
        listings[event_id] = listing
        if hint := event_tournament(event):
            if event_id in tournament_hints and tournament_hints[event_id] != hint:
                tournament_hints[event_id] = {}
            else:
                tournament_hints[event_id] = hint
        p0 = (event.get("periods") or {}).get("num_0") or {}
        market = p0.get("money_line") or {}
        prices = [quote(market.get(side)) for side in ("home", "away")]
        status = str(p0.get("status", "")).lower()
        period_status[status[:24]] += 1
        if (event.get("is_have_odds") is not True or not all(prices) or quote(market.get("draw"))
                or str(p0.get("number", 0)) != "0" or status not in {"open", "o", "1"}
                or market.get("is_suspended") is True or market.get("suspended") is True):
            counts["unavailable_or_unverified_market"] += 1
            continue
        row = dict(id=event_id, fixture=uid, league=league, tour=tour,
                   home=names[0], away=names[1], home_price=prices[0], away_price=prices[1],
                   start=start.isoformat(), event_updated_at=event.get("updated_at"))
        limit = reported_market_max(market)
        if limit is not None:
            row["reported_market_max"] = limit
        caps = period_limits(p0)
        if caps:
            row["match_period_limits"] = caps
        if event_id in rows and rows[event_id] != row:
            conflicts.add(event_id)
        if uid in fixtures and fixtures[uid] != event_id:
            conflicts.update((event_id, fixtures[uid]))
        fixtures[uid]=event_id
        rows[event_id]=row
    in_play_fixtures = {
        hashlib.sha256(json.dumps([league, *pair], ensure_ascii=False).encode()).hexdigest()[:32]
        for league, pair in explicit_live_pairs
    }
    for eid, row in list(rows.items()):
        pair = tuple(sorted((row["home"].casefold(),row["away"].casefold())))
        if eid in explicit_live_ids or (row["league"].casefold(),pair) in explicit_live_pairs:
            in_play_fixtures.add(row["fixture"])
            del rows[eid]
            counts["confirmed_in_play"] += 1
    for eid, listing in listings.items():
        if eid in explicit_live_ids:
            in_play_fixtures.add(listing["fixture"])
    for eid in conflicts:
        rows.pop(eid, None)
        listings.pop(eid, None)
    # An inactive duplicate does not displace the single verified two-sided market.
    # Competing active IDs above are still quarantined.
    by_fixture = {}
    for eid, listing in listings.items():
        by_fixture.setdefault(listing["fixture"], []).append(eid)
    for ids in by_fixture.values():
        if len(ids) > 1:
            priced = [eid for eid in ids if eid in rows]
            keep = priced[0] if len(priced) == 1 else None
            for eid in ids:
                if eid != keep:
                    listings.pop(eid, None)
    counts["ambiguous_event_ids"]=len(conflicts)
    for eid, sample in game_market_sample(board, rows, observed).items():
        rows[eid]["contracts"] = desk_games.contracts(sample)
        if "period_limits" in sample:
            rows[eid]["games_period_limits"] = sample["period_limits"]
    hints = {eid: tournament_hints[eid] for eid in listings if tournament_hints.get(eid)}
    return {**({"tournament_hints": hints} if hints else {}),
            "schema":VERSION,"source":SOURCE,"bookmaker":BOOK,"observed":observed.isoformat(),
            "paper_minimum_usd":desk_games.PAPER_MINIMUM_USD,
            "events_received":len(board["events"]), "excluded":dict(counts),
            "listings":listings, "in_play_fixtures":sorted(in_play_fixtures), "period_status_counts":dict(period_status),"events":rows}


def limit_field_summary(board):
    """Names of the limit fields the feed sends (never their values), so a format change shows in the log."""
    events = board.get("events") if isinstance(board, dict) else None
    events = events if isinstance(events, list) else []
    with_max, meta_keys = 0, Counter()
    for event in events:
        periods = event.get("periods") if isinstance(event, dict) else None
        p0 = periods.get("num_0") if isinstance(periods, dict) else None
        p0 = p0 if isinstance(p0, dict) else {}
        money_line = p0.get("money_line")
        if isinstance(money_line, dict) and "max" in money_line:
            with_max += 1
        meta = p0.get("meta")
        if isinstance(meta, dict):
            meta_keys.update(str(k)[:40] for k in meta if "max" in str(k) or "limit" in str(k))
    meta_text = ", ".join(f"{k} {v}" for k, v in sorted(meta_keys.items())) or "none"
    return f"Tennis sharp feed limit fields: money_line max {with_max}/{len(events)}; meta {meta_text}."



def limit_value_summary(board):
    """How many limit fields carry a usable amount (counts only, never values), to see when the feed stops filling them."""
    events = board.get("events") if isinstance(board, dict) else None
    events = events if isinstance(events, list) else []
    sent, usable = Counter(), Counter()
    lines = {"spreads": [0, 0], "totals": [0, 0]}
    def ok(raw):
        amount = valid_limit_amount(raw)
        return amount is not None and amount > 0
    for event in events:
        periods = event.get("periods") if isinstance(event, dict) else None
        p0 = periods.get("num_0") if isinstance(periods, dict) else None
        p0 = p0 if isinstance(p0, dict) else {}
        meta = p0.get("meta")
        for k, raw in (meta.items() if isinstance(meta, dict) else ()):
            if str(k).startswith("max_"):
                sent[str(k)[:40]] += 1
                usable[str(k)[:40]] += ok(raw)
        for market in lines:
            ladder = p0.get(market)
            for v in (ladder.values() if isinstance(ladder, dict) else ()):
                if isinstance(v, dict):
                    lines[market][1] += 1
                    lines[market][0] += ok(v.get("max"))
    meta_text = ", ".join(f"{k} {usable[k]}/{n}" for k, n in sorted(sent.items())) or "none"
    return (f"Tennis sharp feed usable limits: meta {meta_text}; spreads lines with max {lines['spreads'][0]}/{lines['spreads'][1]}; "
            f"totals lines with max {lines['totals'][0]}/{lines['totals'][1]}.")

def other_tour_summary(board):
    """Names and counts of the tours the desk leaves out. No players, no odds: what we could still add, and how well it is priced."""
    events = board.get("events") if isinstance(board, dict) else None
    found = {}
    for e in events if isinstance(events, list) else []:
        league = str(e.get("league_name") or "").strip() if isinstance(e, dict) else ""
        if not league or re.match(r"^(ATP|WTA)(?:\s|$)", league, re.I) or ITF.match(league) or desk_davis.DAVIS.match(league) or desk_davis.UNITED.match(league):
            continue
        row = found.setdefault(league[:80], [0, 0, 0, 0])
        row[0] += 1
        if re.search(NOT_SINGLES, " ".join([league, str(e.get("home")), str(e.get("away"))]), re.I):
            continue
        row[1] += 1
        p0 = (e.get("periods") or {}).get("num_0") or {}
        line = p0.get("money_line") or {}
        if e.get("is_have_odds") is not True or not quote(line.get("home")) or not quote(line.get("away")):
            continue
        row[2] += 1
        row[3] += any(valid_limit_amount(raw) for raw in (line.get("max"), (p0.get("meta") or {}).get("max_money_line")))
    listed = "; ".join(f"{k} {'/'.join(map(str, v))}" for k, v in sorted(found.items())[:60]) or "none"
    return f"Other tours on the board (events/singles/with odds/with max bet): {listed}."


def team_event_summary(board):
    """Names and counts of team events, so the log shows how the feed spells one before it is needed."""
    events = board.get("events") if isinstance(board, dict) else None
    leagues = (str(e.get("league_name") or "").strip()[:80] for e in (events if isinstance(events, list) else []) if isinstance(e, dict))
    found = Counter(name for name in leagues if re.search(r"\bcup\b", name, re.I))
    return "Team events on the board: " + (", ".join(f"{k} {v}" for k, v in sorted(found.items())[:12]) or "none") + "."


def board_summary(snap):
    """One log line that says why a capture is empty: no events sent, or events without open prices."""
    def listed(counts):
        return ", ".join(f"{k} {v}" for k, v in sorted(counts.items()) if v) or "none"
    return (f"Tennis sharp feed board: {snap.get('events_received', 0)} events received; "
            f"{len(snap.get('events', {}))} priced pre-match; excluded {listed(snap.get('excluded', {}))}; "
            f"period status {listed(snap.get('period_status_counts', {}))}.")


def detection(previous, current, before, observed):
    if not previous or previous["fixture"] != current["fixture"] or previous["id"] != current["id"] or previous["start"] != current["start"]:
        return None
    start=utc(current["start"])
    if not (0 < (observed-before).total_seconds() <= MAX_GAP.total_seconds()
            and start-timedelta(hours=2) <= before < observed < start):
        return None
    if previous["home"]==current["home"] and previous["away"]==current["away"]:
        old=[previous["home_price"],previous["away_price"]]
    elif previous["away"]==current["home"] and previous["home"]==current["away"]:
        old=[previous["away_price"],previous["home_price"]]
    else:
        return None
    new=[current["home_price"],current["away_price"]]
    old_p=old[1]/sum(old)
    new_p=new[1]/sum(new)
    side=0 if new_p>old_p else 1
    delta=abs(new_p-old_p)*100
    if delta+1e-10 < 3 or new[side]>=old[side]:
        return None
    return dict(source=SOURCE,bookmaker=BOOK,event_id=current["id"],league=current["league"],tour=current["tour"],
                player=current[("home","away")[side]],opponent=current[("away","home")[side]],
                start=current["start"], before=before.isoformat(), after=observed.isoformat(),
                old=old[side],new=new[side],old_opponent=old[1-side],new_opponent=new[1-side],
                old_p=old_p if side==0 else 1-old_p,new_p=new_p if side==0 else 1-new_p,
                move_pp=round(delta,6),minutes_to_start=round((start-observed).total_seconds()/60,3),
                result="Pending", cohort="prospective observation",telegram_sent=False)


def revision_guard(last, row, now, legacy, *, verify_revision=True):
    guard = dict(last)
    old = last.get("start")
    if last.get("blocked") and "play_state" not in last:
        # Old projections used the same bit for confirmed play and a missed start.
        # Only independently audited legacy schedules can leave that quarantine.
        guard["legacy_hold"] = True
    if guard.get("legacy_hold"):
        review = legacy.get(row["fixture"], {})
        if review.get("start") == row["start"] and review.get("event") == row["id"]:
            guard.pop("legacy_hold", None)
            guard["previous_start"] = review["previous_start"]
        guard["needs_check"] = True
    if old and old != row["start"]:
        guard["previous_start"] = old
        if verify_revision or now >= utc(old):
            guard["needs_check"] = True
    guard["start"] = row["start"]
    return guard


def pending_checks(state, snap, legacy):
    now = utc(snap["observed"])
    due = []
    for row in snap.get("listings", snap["events"]).values():
        uid = row["fixture"]
        guard = revision_guard(state.get("guards", {}).get(uid, {}), row, now, legacy)
        if (guard.get("needs_check") and not guard.get("legacy_hold") and
                guard.get("play_state") != "started" and uid not in snap.get("in_play_fixtures", [])):
            due.append(row)
    return due


def advance(state, snap, *, track_first=True, checks=None, legacy=None):
    now = utc(snap["observed"])
    prior_observed = utc(state.get("observed"))
    if prior_observed and now <= prior_observed:
        return state, []
    if checks is None:
        checks = snap.get("schedule_checks", {})
    if legacy is None:
        legacy = snap.get("legacy_reviews", {})
    old = state.get("events", {})
    guards = {k:v for k,v in state.get("guards", {}).items() if utc(v["start"]) + timedelta(days=7) > now}
    for uid in snap.get("in_play_fixtures", []):
        guard = guards.get(uid, {"start":snap["observed"], "issued":False})
        guards[uid] = {**guard, "blocked":True, "play_state":"started"}
    moves, listings, open_rows = [], {}, {}
    for eid, row in snap.get("listings", snap["events"]).items():
        uid = row["fixture"]
        last = guards.get(uid, {})
        guard = revision_guard(last, row, now, legacy or {}, verify_revision="listings" in snap)
        play = guard.get("play_state")
        proof = (checks or {}).get(uid, {})
        verified_until = None
        if play != "started" and guard.get("needs_check"):
            play = "unknown"
            checked = utc(proof.get("checked"))
            if (not guard.get("legacy_hold") and proof.get("start") == row["start"] and
                    proof.get("event") == eid and checked and now <= checked <= now + timedelta(minutes=3)):
                if proof.get("status") == "started":
                    play = "started"
                elif proof.get("status") == "unplayed" and utc(proof.get("until")) and checked < utc(proof["until"]):
                    play, verified_until = "unplayed", proof["until"]
        guard["play_state"] = play or "scheduled"
        guard["blocked"] = play in ("started", "unknown")
        listing = {k:row[k] for k in ("id","fixture","league","tour","home","away","start")}
        listing["play_state"] = guard["play_state"]
        if guard.get("previous_start"):
            listing["previous_start"] = guard["previous_start"]
        if verified_until:
            listing["start"] = verified_until
            listing["verified_until"] = verified_until
            listing["checked"] = proof["checked"]
        listings[eid] = listing
        priced = snap["events"].get(eid)
        issued = bool(last.get("issued"))
        if priced and not guard["blocked"]:
            open_rows[eid] = {**priced, **({"start":verified_until, "verified_until":verified_until} if verified_until else {})}
            if track_first and not issued and prior_observed:
                move = detection(old.get(eid), open_rows[eid], prior_observed, now)
                if move:
                    moves.append((uid,move))
                    issued = True
        guard["issued"] = issued
        guards[uid] = guard
    return dict(schema=VERSION,observed=snap["observed"],source=SOURCE,bookmaker=BOOK,
                events=open_rows,listings=listings,guards=guards),moves


class TemporaryStorageError(RuntimeError):
    pass


RETRYABLE_STORAGE = (TemporaryStorageError, requests.Timeout, requests.ConnectionError)


def retry_report_request(request, *args, **kwargs):
    """Retry a repeatable reporting request, including timeouts while reading the body."""
    for attempt in range(3):
        try:
            response = request(*args, **kwargs)
            if response.status_code not in (408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524) or attempt == 2:
                return response
            response.close()
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)


class Store:
    def __init__(self):
        url=os.environ["SUPABASE_URL"].rstrip("/")
        u=urlsplit(url)
        if u.scheme!="https" or not (u.hostname or "").endswith(".supabase.co") or u.path or u.username or u.query:
            raise ValueError("Unexpected private store")
        self.base=url+"/storage/v1"
        key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        self.headers={"apikey":key,"Authorization":"Bearer "+key}
        meta=self.request("GET","/bucket/"+BUCKET)
        if self.missing(meta):
            result=self.request("POST","/bucket",json={"id":BUCKET,"name":BUCKET,"public":False})
            self.require(result)
            meta=self.request("GET","/bucket/"+BUCKET)
        self.require(meta)
        obj=meta.json()
        if obj.get("public") is not False or obj.get("id")!=BUCKET:
            raise ValueError("Unverified private bucket")

    def request(self,verb,path,headers=None,**args):
        options = dict(headers={**self.headers, **(headers or {})}, timeout=20, allow_redirects=False, **args)
        if verb == "GET":
            return retry_report_request(requests.request, verb, self.base + path, **options)
        return requests.request(verb, self.base + path, **options)

    @staticmethod
    def require(r):
        if r.status_code in (408, 500, 502, 503, 504, 520, 521, 522, 523, 524):
            raise TemporaryStorageError(f"Private storage HTTP {r.status_code}")
        if not 200<=r.status_code<300: raise RuntimeError(f"Private storage HTTP {r.status_code}")

    @staticmethod
    def missing(r):
        if r.status_code not in (400,404): return False
        try: obj=r.json()
        except ValueError: return False
        return str(obj.get("statusCode"))=="404" or obj.get("error") in {"not_found","NoSuchKey","NoSuchBucket"} or str(obj.get("message","")).lower() in {"object not found","bucket not found"}

    def get(self,path,*,fresh=False):
        options = {"params":{"verify":uuid4().hex}, "headers":{"Cache-Control":"no-cache"}} if fresh else {}
        r=self.request("GET","/object/authenticated/"+BUCKET+"/"+path,**options)
        if self.missing(r): return None
        self.require(r)
        return r.json()

    def put(self,path,data,replace=False):
        r=self.request("POST","/object/"+BUCKET+"/"+path,headers={"x-upsert":str(replace).lower(),"cache-control":"no-store"},json=data)
        if not replace and r.status_code in (400,409) and any(s in r.text.lower() for s in ("duplicate","already exists")): return False
        self.require(r)
        return True

    def save_latest(self, previous, updated):
        # The snapshot job is serialized. A gateway error can arrive after a successful write.
        try:
            self.put("latest.json", updated, replace=True)
            return
        except RETRYABLE_STORAGE:
            pass
        delays = (1, 3, 6)
        for attempt, delay in enumerate(delays, start=1):
            time.sleep(delay)
            try:
                saved = self.get("latest.json", fresh=True)
                if saved == updated:
                    return
                if ({} if saved is None else saved) != previous:
                    raise RuntimeError("Latest snapshot state changed during recovery")
                if attempt < len(delays):
                    self.put("latest.json", updated, replace=True)
                    return
            except RETRYABLE_STORAGE:
                if attempt == len(delays):
                    raise
        raise TemporaryStorageError("Latest snapshot state still at previous capture after retries")

    def verify_snapshot(self, path, snap):
        if self.get(path) != snap:
            raise RuntimeError("Authenticated snapshot read-back failed")
        with requests.get(self.base+"/object/public/"+BUCKET+"/"+path, stream=True,
                          timeout=15, allow_redirects=False) as response:
            if response.status_code not in (400,401,403,404):
                raise RuntimeError(f"Unexpected anonymous storage status {response.status_code}")
        print("Private snapshot read-back verified. Anonymous read denied.")


def requested_quarter(now, requested):
    slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    if not requested:
        return slot
    target = utc(requested)
    if (target is None or target.minute % 15 or
            target.strftime("%Y-%m-%dT%H:%M:00Z") != requested):
        raise ValueError("Expected an exact UTC quarter-hour")
    return slot if target == slot else None


def record_schedule_checks(store, last, snap):
    # Freeze only evidence obtained during this capture so every replay uses the same facts.
    guards = last.get("guards", {})
    listed = snap["listings"]
    old_holds = {row["fixture"] for row in listed.values()
                 if (g := guards.get(row["fixture"], {})).get("legacy_hold") or
                 g.get("blocked") and "play_state" not in g}
    if old_holds:
        try:
            reviewed = store.get("schedule-verification/legacy-v1.json") or {}
            snap["legacy_reviews"] = {uid:reviewed[uid] for uid in old_holds if uid in reviewed}
        except (requests.RequestException, RuntimeError, ValueError):
            print("Legacy schedule audit unavailable; affected fixtures remain on hold.")
    due = pending_checks(last, snap, snap.get("legacy_reviews", {}))
    if due:
        from desk_reschedules import check
        snap["schedule_checks"] = check(due)
    projection, _ = advance(last, snap, track_first=False)
    snap["held_fixtures"] = sorted({r["fixture"] for eid,r in listed.items()
                                    if eid in snap["events"] and eid not in projection["events"]})


def fetch_board():
    """One read of the tennis pre-match board. Address and key come from the workflow's secrets."""
    response=requests.get(os.environ["TENNIS_SHARP_FEED_URL"].rstrip("/")+"/kit/v1/prematch/fixtures",params={"sport_id":2},
                          headers={"x-portal-apikey":os.environ["TENNIS_SHARP_FEED_KEY"]},
                          timeout=25,allow_redirects=False)
    if response.status_code!=200: raise RuntimeError(f"Tennis sharp feed HTTP {response.status_code}. No same-slot retry.")
    return response.json()


def run():
    requested = os.getenv("DROP_SHOT_SCHEDULED_SLOT")
    now = datetime.now(timezone.utc)
    slot = requested_quarter(now, requested)
    if slot is None:
        print("Skipped delayed clock request outside its quarter-hour.")
        return
    store = Store()
    path=slot.strftime("%Y/%m/%d/%H%M.json")
    last=store.get("latest.json") or {}
    snap=store.get("snapshots/"+path)
    if snap is None:
        if requested_quarter(datetime.now(timezone.utc), slot.strftime("%Y-%m-%dT%H:%M:00Z")) is None:
            print("Storage check finished after this quarter. Deferring capture to the current slot.")
            return
        attempt = {
            "utc": now.isoformat(), "slot": slot.isoformat(),
            "trigger": "hosted_clock" if requested else os.getenv("GITHUB_EVENT_NAME", "local"),
            "run_id": os.getenv("GITHUB_RUN_ID"),
        }
        if not store.put("attempts/"+path, attempt):
            raise RuntimeError("Quarter hour already attempted without a stored snapshot. Next slot can retry.")
        board=fetch_board()
        snap=board_rows(board,datetime.now(timezone.utc))
        print(limit_field_summary(board))
        print(limit_value_summary(board))
        print(team_event_summary(board))
        print(other_tour_summary(board))
        record_schedule_checks(store, last, snap)
        if not store.put("snapshots/"+path,snap): snap=store.get("snapshots/"+path)
    else:
        print("Reusing the saved quarter-hour snapshot. No provider call.")
    if os.getenv("VERIFY_PRIVATE_SNAPSHOT")=="true":
        store.verify_snapshot("snapshots/"+path,snap)
    print(board_summary(snap))
    if snap["excluded"].get("unavailable_or_unverified_market",0) and not snap["events"] and not snap.get("listings"):
        raise ValueError(f"No verified match-winner rows; period status counts: {snap['period_status_counts']}")
    # Recover a saved snapshot if a prior job stopped between storage and projection.
    last_seen=utc(last.get("observed"))
    backlog=[]
    for offset in (2,1):
        past=slot-timedelta(minutes=15*offset)
        if last_seen is None or last_seen<past+timedelta(minutes=15):
            prior=store.get("snapshots/"+past.strftime("%Y/%m/%d/%H%M.json"))
            if prior and (not last_seen or utc(prior["observed"])>last_seen): backlog.append(prior)
    for item in [*backlog,snap]:
        fresh_pilot=utc(item["observed"])>=watch.START
        next_state,moves=advance(last,item,track_first=not fresh_pilot)
        if next_state is last: continue
        if fresh_pilot:
            blocked={k for k,v in next_state["guards"].items() if v["blocked"]}
            opening_book = last.get("desk_first_prices")
            if opening_book is None:
                from drop_desk_history import restore_first_prices
                try:
                    opening_book = restore_first_prices(store, last.get("observed") or item["observed"])
                except (requests.RequestException, RuntimeError, ValueError, KeyError) as exc:
                    # Optional context must never prevent a valid alert. Retry the upgrade next scan.
                    print(f"First recorded odds unavailable this scan ({type(exc).__name__}).")
            batch=desk_games.compare(last,item,next_state,blocked,opening_book=opening_book)
            store.put("drop-scans-v2/"+watch.object_key(item["observed"]),batch)
        for fixture,move in moves:
            store.put(f"moves/{move['start'][:4]}/{fixture}.json",move)
        store.save_latest(last,next_state)
        last=next_state
    counts=Counter(v["tour"] for v in snap["events"].values())
    print(f"Private capture {snap['observed']}: ATP {counts['ATP']}, Challenger {counts['Challenger']}, WTA {counts['WTA']}, WTA 125 {counts['WTA 125']}, "
          f"ITF men {counts['ITF Men']}, ITF women {counts['ITF Women']}.")
    davis_counts = Counter(desk_davis.market(row["league"]) for row in snap["events"].values())
    print(f"Davis Cup captured: {davis_counts['tie']} country ties, {davis_counts['singles']} singles.")
    if utc(snap["observed"])>=watch.START:
        key="drop-scans-v2/"+watch.object_key(snap["observed"])
        batch=store.get(key)
        if batch is None:
            raise RuntimeError("Saved scan lacks its committed movement batch; cannot deliver.")
        mode=os.getenv("PRIVATE_DROP_DELIVERY","off")
        delivery="off"
        if mode=="verify":
            watch.private_chat()
            delivery="private direct chat verified"
        elif mode=="send":
            delivery=watch.deliver({**batch, "moves":desk_games.dispatch_moves(batch,store)},store,
                                   now=datetime.now(timezone.utc),dispatch_clock=lambda: datetime.now(timezone.utc))
        print(f"Matched fixtures {batch['compared_pairs']}; observed shortenings {len(batch['moves'])}; Telegram {delivery}.")


if __name__=="__main__":
    run()
