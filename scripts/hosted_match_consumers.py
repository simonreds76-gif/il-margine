"""Cross-check private match evidence in the existing football jobs."""
import atexit
from collections import Counter
from datetime import date, timedelta, timezone
from functools import lru_cache
import os
import re

import requests

from soccer_data_feed import LEAGUES, Pending, StoppageUnread, dt, norm, opaque

SIDES = ("home", "away")
COMPETITIONS = {1: "epl", 3: "la-liga", 4: "serie-a", 5: "bundesliga", 6: "ligue-1"}
CLUB_SNAPSHOT = "identity/hosted-clubs.json"
HOLD = "Verified match records disagree; review required"
BAD = (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, Pending, requests.RequestException)


class Conflict(Exception):
    """Both reports identify the same regulation fixture but disagree."""


def require(condition):
    if not condition:
        raise ValueError("Insufficient verified match evidence")


def count(n):
    return type(n) is int and n >= 0


def side_for(home):
    require(type(home) is bool)
    return "home" if home else "away"


def clubs(name):
    from football_feed_consumers import team
    key = team(name)
    aliases = {"newcastleunited": "newcastle", "hullcity": "hull", "liverpoolfc": "liverpool",
               "arsenalfc": "arsenal", "fulhamfc": "fulham", "evertonfc": "everton",
               "asroma": "roma", "chelseafc": "chelsea", "brightonhovealbion": "brighton", "tottenhamhotspur": "tottenham",
               "wolverhamptonwanderers": "wolverhampton", "manchesterutd": "manchesterunited",
               # Archive spellings that left a fixture with no line-up at all (5 Dec 2026).
               "sscnapoli": "napoli", "losclille": "lille", "ajauxerre": "auxerre", "ogcnice": "nice",
               "malagacf": "malaga", "realracingclub": "racingsantander", "deportivodeacoruna": "deportivoacoruna"}
    return aliases.get(key, key)


def load_club_names(store, now):
    try:
        document = store.get(CLUB_SNAPSHOT)
        if document is not None and type(document["version"]) is int and document["version"] == 1:
            day = date.fromisoformat(document["as_of"])
            age = (now.astimezone(timezone.utc).date() - day).days
            names = document["clubs"]
            if day.isoformat() == document["as_of"] and 0 <= age <= 1 and names and all(
                league in COMPETITIONS.values() and isinstance(rows, dict) and rows and all(
                    name and norm(name) == name and re.fullmatch(r"IMC-[0-9]{5}", value)
                    for name, value in rows.items()
                ) for league, rows in names.items()
            ):
                return names
    except BAD:
        pass
    print("::warning::Hosted club snapshot unavailable, stale or invalid. Using the legacy matcher.")
    return {}


def session(feed):
    if os.environ.get("FOOTBALL_HOSTED_MATCH_EVIDENCE") != "1":
        return None
    if not hasattr(feed, "_hosted_match_reader"):
        from hosted_match_store import PREFIX, load_payload
        names = load_club_names(feed.store, feed.clock())
        reader = Reader(feed.store, feed.clock, PREFIX, load_payload, club_names=names)
        feed._hosted_match_reader = reader
        if names:
            atexit.register(reader.report_club_matches)
    return feed._hosted_match_reader


# Collections run about half an hour apart, so this is a second sighting of the confirmed flag.
CONFIRMED_SETTLES = timedelta(minutes=20)
# Team sheets are published inside the last hour and a quarter. A confirmed flag earlier than this
# window is the kind that has been wrong, so a second feed is only asked once kickoff is this close.
SECOND_FEED_WINDOW = timedelta(minutes=90)


def second_feed_agrees(feed, league, f, sides):
    """True when a second feed also flags this team sheet confirmed and names the same eleven on both sides."""
    kickoff = dt(f["utc_date"])
    if not timedelta(0) < kickoff - feed.clock() <= SECOND_FEED_WINDOW:
        return False
    try:
        from pitchapi_lineups import confirmed_elevens, same_eleven
        look = getattr(feed, "second_lineup", None) or confirmed_elevens
        other = look(league, kickoff, f["home_team"]["name"], f["away_team"]["name"])
        return bool(other) and all(same_eleven([p["name"] for p in sides[s]["players"]], other[s]) for s in SIDES)
    except Exception:
        # The second feed can only bring a confirmation forward. Any fault leaves the wait in charge.
        return False


def lineup_horizon():
    return timedelta(days=3) if os.environ.get("FOOTBALL_HOSTED_MATCH_EVIDENCE") == "1" else timedelta(minutes=75)


class Reader:
    def __init__(self, store, clock, prefix, load_payload, *, club_names=None):
        self.store = store
        self.clock = clock
        self.prefix = prefix.rstrip("/") + "/"
        self.document = lru_cache(maxsize=300)(lambda key: self.private_read(store.get, key))
        self.load = load_payload
        self.payloads = {}
        self.read_error = False
        self.club_names = club_names or {}
        self.club_counts = Counter()
        self.fallback_names = set()

    def same_club(self, league, left, right):
        if self.club_names:
            names = self.club_names.get(league, {})
            first, second = names.get(norm(left)), names.get(norm(right))
            if first and second:
                self.club_counts["confirmed"] += 1
                return first == second
            self.club_counts["legacy_fallback"] += 1
            for name, matched in ((left, first), (right, second)):
                if name and not matched and name not in self.fallback_names:
                    self.fallback_names.add(name)
                    print("legacy-fallback: " + " ".join(name.split()))
        return clubs(left) == clubs(right)

    def report_club_matches(self):
        print(f"Hosted club comparisons: {self.club_counts['confirmed']} confirmed, "
              f"{self.club_counts['legacy_fallback']} legacy fallback")

    def private_read(self, fn, *args):
        require(not self.read_error)
        try:
            return fn(*args)
        except requests.RequestException:
            self.read_error = True
            raise

    def find(self, league, kickoff, home, away):
        day = kickoff.date().isoformat()
        directory = self.document(self.prefix + "calendar/" + day + ".json") or {}
        def identifies(f):
            return (COMPETITIONS.get(f.get("league_id")) == league and dt(f["event_date"]) == kickoff
                    and self.same_club(league, f["home_team"], home)
                    and self.same_club(league, f["away_team"], away))
        matches = [f for f in directory.get("fixtures", []) if identifies(f)]
        require(len(matches) == 1)
        native, = matches
        mid = native["id"]
        require(type(mid) is int and mid > 0)
        doc = self.document(self.prefix + f"fixtures/{mid}/current.json") or {}
        saved = doc.get("fixture", {})
        require(identifies(saved) and all(saved.get(k) == native.get(k) for k in
            ("id","league_id","season_id","home_team_id","away_team_id","status","home_score","away_score")))
        require(all(type(saved.get(s+"_team_id")) is int and saved[s+"_team_id"] > 0 for s in SIDES)
                and saved["home_team_id"] != saved["away_team_id"])
        return doc

    def payload(self, doc, family, stage=None, before=None):
        require(family not in doc.get("unverified_rechecks", {}))
        ref = (doc["lineup_stages"][stage] if stage else doc["resources"][family])
        seen, checked = dt(ref["first_seen"]), dt(ref["last_checked"])
        require(seen <= checked <= self.clock() and (before is None or seen <= before))
        key = ref["path"]
        if key not in self.payloads:
            self.payloads[key] = self.private_read(self.load, self.store, ref)
        result = self.payloads[key]
        require(type(result.get("event_id")) is int and result["event_id"] == doc["fixture"]["id"])
        return result

    def lineups(self, doc, observed_before=None, stage="confirmed"):
        raw = self.payload(doc, "lineups", stage=stage, before=observed_before)
        require(raw["lineup_status"] == stage)
        sides, seen_ids = {}, set()
        for side in SIDES:
            squad = raw["lineups"][side]
            require(squad["team_id"] == doc["fixture"][side+"_team_id"]
                    and self.same_club(COMPETITIONS.get(doc["fixture"]["league_id"]),
                                       squad["team_name"], doc["fixture"][side+"_team"]))
            starters = squad["players"]
            bench = squad.get("substitutes") or []
            require(len(starters) == 11 and sum(p.get("position") == "G" for p in starters) == 1)
            for p in starters + bench:
                require(type(p.get("id")) is int and p["id"] > 0 and p["id"] not in seen_ids
                        and isinstance(p.get("name"), str) and norm(p["name"]))
                seen_ids.add(p["id"])
            sides[side] = squad
        return sides

    def final(self, doc):
        f = doc["fixture"]
        require(f["status"] == "finished" and all(count(f[s+"_score"]) for s in SIDES))
        # A league fixture cannot be treated as a regulation result on an ET/shootout record.
        require(not any(v is not None and v is not False for k,v in f.items()
                        if any(token in k for token in ("extra_time","shootout","penalt"))))
        incidents = self.payload(doc, "incidents")["incidents"]
        end = [e for e in incidents if e.get("type") == "period" and e.get("text") == "FT"]
        require(len(end) == 1 and end[0].get("is_live") is False and end[0].get("minute") == 90
                and all(count(end[0].get(s+"_score")) and end[0][s+"_score"] == f[s+"_score"] for s in SIDES))
        require(not any(e.get("minute", 0) > 90 or e.get("type") == "penaltyShootout" for e in incidents))
        return incidents

    def shots(self, doc):
        stats = self.payload(doc, "stats")
        shots = stats["shotmap"]
        require(isinstance(shots, list) and shots)
        sides = Counter()
        for shot in shots:
            side = side_for(shot.get("home"))
            if shot.get("gtype") == "own":
                require(shot.get("type") == "goal")
            else:
                sides[side] += 1
            require(shot.get("sit") in {"assisted","regular","corner","fast-break","set-piece","free-kick",
                    "throw-in-set-piece","penalty","direct-free-kick","throw-in","individual-play"}
                    and shot.get("type") in {"goal","save","block","blocked-off-line","miss","post"}
                    and type(shot.get("min")) is int and 1 <= shot["min"] <= 90)
        for side in SIDES:
            total = stats["stats"][side].get("total_shots")
            require(count(total) and sides[side] == total)
        return shots, stats["stats"]

    def penalties(self, doc, external):
        lineup = self.lineups(doc)
        incidents = self.final(doc)
        f = doc["fixture"]
        shots, _ = self.shots(doc)
        incident_goals = Counter()
        for event in incidents:
            if event.get("type") != "goal":
                require("penal" not in str(event.get("type","")).lower()
                        and "penal" not in str(event.get("incident_class","")).lower())
            if event.get("type") == "goal" and event.get("goal_type") == "penalty":
                incident_goals[side_for(event["is_home"]),event["player_id"],event["minute"],event.get("added_time") or 0] += 1
        require(all(sum(sh["type"]=="goal" and side_for(sh["home"])==side for sh in shots) == f[side+"_score"]
                    for side in SIDES))
        penalties, goals, clocks = [], Counter(), []
        for sh in shots:
            require(sh.get("gtype") != "penalty" or sh["sit"] == "penalty")
            if sh["sit"] != "penalty":
                continue
            side, minute, added = side_for(sh["home"]), sh["min"], sh.get("added")
            # A missing stoppage figure at the end of either half cannot identify the incident.
            require((count(added) or added is None and minute not in (45,90))
                    and (not added or minute in (45,90)))
            added = added or 0
            require(not any(s == side and abs(m-minute) <= 2 for s,m in clocks))
            clocks.append((side,minute))
            pid = sh["player_id"]
            people = lineup[side]["players"] + (lineup[side].get("substitutes") or [])
            hits = [p for p in people if p["id"] == pid]
            require(len(hits) == 1)
            outcome = {"goal":"scored","miss":"missed","save":"saved","post":"woodwork"}.get(sh["type"])
            require(outcome)
            if outcome == "scored":
                require(sh.get("gtype") == "penalty")
                goals[side,pid,minute,added] += 1
            penalties.append(dict(id=opaque("penalty", f["id"], side, pid, minute, added),
                minute=minute, label=str(minute) + (f"+{added}" if added else ""),
                player_name=hits[0]["name"], team_id=external[side+"_team"]["id"], outcome=outcome))
        require(goals == incident_goals)
        return penalties

    def verified_counts(self, doc):
        squads = self.lineups(doc)
        incidents = self.final(doc)
        stats = self.payload(doc,"player-stats")
        rows = stats["player_stats"]
        require(stats["count"] == len(rows) and len({p["player_id"] for p in rows}) == len(rows))
        by_id = {p["player_id"]:p for p in rows}
        goals = Counter()
        scores = Counter()
        for e in incidents:
            if e.get("type") == "goal":
                side = side_for(e["is_home"])
                require(e["goal_type"] in ("regular","penalty","own","owngoal","ownGoal"))
                scores[side] += 1
                if e["goal_type"] in ("regular","penalty"):
                    goals[e["player_id"]] += 1
        players = {}
        for side in SIDES:
            f = doc["fixture"]
            require(scores[side] == f[side+"_score"])
            for group in ("players", "substitutes"):
                for p in squads[side].get(group, []):
                    pid = p["id"]
                    item = by_id.get(pid)
                    if item is None:
                        require(group != "players" and not goals[pid])
                        continue
                    require(item["event_id"] == f["id"] and item["team_id"] == f[side+"_team_id"] and
                            count(item["minutes_played"]) and count(item["goals"]) and item["goals"] == goals[pid]
                            and (not goals[pid] or item["minutes_played"] > 0))
                    players[pid] = dict(side=side, name=p["name"], started=group=="players",
                        position=p.get("position"), minutes=item["minutes_played"], goals=item["goals"], saves=item.get("saves"))
        require(set(by_id) == set(players) and set(goals) <= set(players))
        return players


def scope(f):
    return next(lg for lg, ids in LEAGUES.items() if ids[0] == f["competition_id"])


def matched_final(reader, league, f):
    doc = reader.find(league, dt(f["utc_date"]), f["home_team"]["name"], f["away_team"]["name"])
    require(f["status"] == "finished" and f["score"].get("went_to_extra_time") is False
            and f["score"].get("went_to_penalties") is False
            and all(count(f["score"].get(s)) and f["score"].get("regulation",{}).get(s) == f["score"][s]
                    for s in SIDES))
    reader.final(doc)
    if not all(doc["fixture"][s+"_score"] == f["score"][s] for s in SIDES):
        raise Conflict(HOLD)
    return doc


def atlas_agrees(feed, league, f):
    """An incomplete cross-check never suppresses an independently verified result."""
    reader = session(feed)
    if reader:
        try:
            matched_final(reader, league, f)
        except Conflict:
            return False
        except BAD:
            pass
    return True


def checked_penalties(f, feed, primary):
    """Keep primary proof; only use complete archived final data for an unavailable shot map."""
    partial = None
    try:
        original = primary(f, feed)
    except StoppageUnread as exc:
        original, pending, partial = None, exc, exc.partial
    except Pending as exc:
        text = str(exc).lower()
        if not any(t in text for t in ("unavailable","allowance","reserved","no verified final shot map")):
            raise
        original, pending = None, exc
    reader = session(feed)
    if reader:
        try:
            scoped = matched_final(reader, scope(f), f)
            other = reader.penalties(scoped, f)
        except Conflict as exc:
            raise Pending(HOLD) from exc
        except (StopIteration, *BAD):
            pass
        else:
            key = lambda p: (p["team_id"], norm(p["player_name"]), p["label"], p["outcome"])
            if original is not None and Counter(map(key, original)) != Counter(map(key, other)):
                raise Pending(HOLD)
            if partial is not None:
                # The archive may supply an added time the timeline lacks, but only where it tells the
                # same story as the shot map: same side, taker, minute and result for every penalty.
                known = lambda p: (p["team_id"], norm(p["player_name"]), p["minute"], p["outcome"])
                if Counter(map(known, partial)) != Counter(map(known, other)):
                    raise Pending(HOLD)
            return other if original is None else original
    if original is None:
        raise pending
    return original


def archived_lineup(feed, league, f):
    reader = session(feed)
    if not reader:
        return None
    try:
        kickoff = dt(f["utc_date"])
        require(kickoff - timedelta(days=3) <= feed.clock() < kickoff)
        doc = reader.find(league, kickoff, f["home_team"]["name"], f["away_team"]["name"])
        require(doc["fixture"]["status"] in ("notstarted","scheduled","not_started"))
        stage = doc["resources"]["lineups"]["status"]
        require(stage in ("confirmed", "predicted"))
        sides = reader.lineups(doc, observed_before=feed.clock(), stage=stage)
        ref = doc["lineup_stages"][stage]
        settled = False
        if stage == "confirmed":
            require(kickoff - timedelta(hours=6) <= dt(ref["first_seen"])
                    and feed.clock() - dt(ref["last_checked"]) <= timedelta(minutes=60))
            # The provider has flagged a provisional XI as confirmed before the team sheet was
            # published. The flag counts once it has stood across two collections; until then
            # the newest XI is offered as expected and is read again on the next run.
            # A second feed showing the same confirmed elevens is that second sighting without the wait.
            settled = (feed.clock() - dt(ref.get("stage_first_seen") or ref["first_seen"]) >= CONFIRMED_SETTLES
                       or second_feed_agrees(feed, league, f, sides))
        else:
            require(feed.clock() - dt(ref["last_checked"]) <= timedelta(hours=6))
        packet = dict(match_id=f["id"], confirmed=settled, type="confirmed" if settled else "predicted")
        for side,g in sides.items():
            starters = list(g["players"])
            require(starters[0].get("position") == "G")
            # The fallback source does not document within-line player order. Omit
            # the formation so the existing formatter cannot invent tactical roles.
            packet[side] = dict(id=f[side+"_team"]["id"], starting_xi=starters, formation="")
        return packet
    except BAD:
        return None


def fixture_lineup(feed, league, fixture):
    if dt(fixture["utc_date"])-feed.clock() > timedelta(minutes=75):
        alternative = archived_lineup(feed, league, fixture)
        if alternative is None:
            raise Pending("Awaiting proposed or confirmed lineups")
        return alternative
    try:
        original = feed.read("matches/" + fixture["id"] + "/lineups",
                             ttl=timedelta(minutes=30))["body"]["data"]
    except (Pending, requests.RequestException) as error:
        secondary = archived_lineup(feed, league, fixture)
        if secondary is None:
            if isinstance(error, Pending):
                raise
            raise Pending("Lineup service unavailable") from error
        return secondary
    if original.get("match_id") != fixture["id"]:
        raise Pending("Lineup fixture mismatch")
    if original.get("confirmed") is True:
        return original
    alternative = archived_lineup(feed, league, fixture)
    if alternative and (alternative["confirmed"] or original.get("type") not in ("expected","predicted","provisional")):
        return alternative
    return original


def verify_selected(feed, league, f, mode, row, value, names=(), kickoff=None):
    """Veto only a proven disagreement with an already eligible settlement."""
    reader = session(feed)
    if not reader:
        return
    try:
        if f is None:
            require(kickoff)
            doc = reader.find(league,kickoff,row["home_team"],row["away_team"])
            reader.final(doc)
        else:
            doc = matched_final(reader, league, f)
        players = reader.verified_counts(doc)
        sides = [s for s in SIDES if reader.same_club(league, row["team"], doc["fixture"][s+"_team"])]
        require(len(sides) == 1)
        side, = sides
        roster = [p for p in players.values() if p["side"] == side]
        if mode == "keeper":
            shots, counts = reader.shots(doc)
            keepers = [p for p in roster if p["position"] == "G" and p["minutes"] > 0]
            require(len(keepers) == 1 and keepers[0]["started"] and keepers[0]["minutes"] == 90)
            p, = keepers
            total = counts[side].get("goalkeeper_saves")
            if row["contract_scope"] == "named_player":
                require(norm(p["name"]) == norm(row["goalkeeper"]))
            else:
                require(row["contract_scope"] == "team_goalkeeper_"+side)
            require(count(p["saves"]) and count(total))
            credited = sum(s["type"] == "save" and side_for(s["home"]) != side for s in shots)
            if len({p["saves"],total,credited}) != 1:
                raise Conflict("Named keeper, team total and opposing shot record disagree")
            actual = total
            agrees = value == actual
        else:
            hits = [p for p in roster if norm(p["name"]) in {norm(n) for n in names if n}]
            require(len(hits) == 1)
            player, = hits
            outcome, actual, _ = value
            # Replacement coverage stays with the existing ticket logic.
            require(outcome in ("won","lost","void") and (outcome == "void" or player["started"]))
            agrees = (not player["started"] if outcome == "void" else player["goals"] == actual)
    except Conflict as exc:
        raise Pending(HOLD) from exc
    except BAD:
        return
    if not agrees:
        raise Pending(HOLD)
