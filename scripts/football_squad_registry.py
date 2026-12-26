"""Build our master list of football leagues, clubs and players from the private football feed.

Lists every league the feed covers, the clubs in each, each club's current squad and the World Cup squads, and
writes them into the private repo (registry/). Order: top five leagues, World Cup, rest of Europe, South
America, everything else. Squads are refreshed weekly. Each run takes a fixed slice of the feed's shared
allowance and always leaves a reserve for the live jobs. Prints totals only.
"""
import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

TOP_FIVE = {("england", "premier league"), ("italy", "serie a"), ("spain", "laliga"), ("spain", "la liga"),
            ("germany", "bundesliga"), ("france", "ligue 1")}
EUROPE = {"albania", "andorra", "armenia", "austria", "azerbaijan", "belarus", "belgium", "bosnia and herzegovina",
          "bulgaria", "croatia", "cyprus", "czech republic", "czechia", "denmark", "england", "estonia",
          "faroe islands", "finland", "france", "georgia", "germany", "gibraltar", "greece", "hungary", "iceland",
          "ireland", "republic of ireland", "israel", "italy", "kazakhstan", "kosovo", "latvia", "liechtenstein",
          "lithuania", "luxembourg", "malta", "moldova", "montenegro", "netherlands", "north macedonia",
          "northern ireland", "norway", "poland", "portugal", "romania", "russia", "san marino", "scotland", "serbia",
          "slovakia", "slovenia", "spain", "sweden", "switzerland", "turkey", "türkiye", "ukraine", "wales",
          "europe", "international"}
SOUTH_AMERICA = {"argentina", "bolivia", "brazil", "chile", "colombia", "ecuador", "paraguay", "peru", "uruguay",
                 "venezuela", "south america"}
REFRESH = timedelta(days=7)


class Stop(Exception):
    pass


def rows(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("results", "data", "players", "squad", "teams", "leagues"):
            if isinstance(body.get(key), list):
                return body[key]
    return []


def text(value):
    return str(value or "").strip().lower()


def league_country(league):
    country = league.get("country")
    return text(country.get("name") if isinstance(country, dict) else country)


def ordered_leagues(leagues):
    def rank(league):
        country, name = league_country(league), text(league.get("name"))
        if (country, name) in TOP_FIVE:
            return 0
        if country in EUROPE:
            return 2
        if country in SOUTH_AMERICA:
            return 3
        return 4
    kept = [l for l in leagues if not l.get("is_women") and type(l.get("id")) is int]
    return sorted(kept, key=lambda l: (rank(l), l["id"]))


class Budget:
    def __init__(self, api, max_requests, reserve):
        self.api, self.max, self.reserve = api, max_requests, reserve
        self.used, self.remaining = 0, None

    def get(self, path, params=None):
        if self.used >= self.max:
            raise Stop("request limit")
        if self.remaining is not None and self.remaining <= self.reserve:
            raise Stop("provider reserve")
        self.used += 1
        body, remaining = self.api(path, params)
        if remaining is not None:
            self.remaining = remaining
        return body


def due(stamp, now):
    return not stamp or now - datetime.fromisoformat(stamp.replace("Z", "+00:00")) >= REFRESH


def read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=0) + "\n", encoding="utf-8")


class InvalidFinals(Exception):
    """Hold just this tournament. Network and budget stops still halt the entire crawl."""


def worldcup_teams(budget):
    """The 2026 finals are complete. The squads index lists players under multiple team IDs."""
    events, teams = set(), set()
    while len(events) < 104:
        page = budget.get("/api/v2/events/", dict(league_id=27, season_id=188,
                          date_from="2026-01-01", date_to="2026-12-31", limit=200, offset=len(events)))
        if not isinstance(page, dict) or page.get("count") != 104 or not rows(page):
            raise InvalidFinals("incomplete World Cup calendar")
        for game in rows(page):
            event = game.get("id")
            home, away = game.get("home_team_id"), game.get("away_team_id")
            if (game.get("league_id") != 27 or game.get("season_id") != 188
                    or game.get("status") != "finished" or game.get("replaced_by")
                    or any(type(n) is not int or n <= 0 for n in (event, home, away))
                    or home == away or event in events):
                raise InvalidFinals("inconsistent World Cup fixture")
            events.add(event)
            teams.update((home, away))
    if len(events) != 104 or len(teams) != 48:
        raise InvalidFinals("incomplete World Cup field")
    return sorted(teams)


def refresh_worldcup(budget, base, state, now):
    # Stage all 48 in memory. A stopped/invalid read must not replace any saved roster.
    pending = {}
    for team in worldcup_teams(budget):
        body = budget.get(f"/api/v2/worldcup/squads/{team}/")
        roster = rows(body)
        if (not roster or any(p.get("team_id") != team for p in roster)
                or not any(p.get("status") == "official" for p in roster)
                or isinstance(body, dict) and (body.get("next") or body.get("count", len(roster)) != len(roster))):
            raise InvalidFinals("incomplete World Cup squad")
        pending[team] = roster
    for team, roster in pending.items():
        write(base / "worldcup" / f"{team}.json", roster)
    state["worldcup"] = dict(ids=list(pending), listed_at=now, season_id=188)
    return len(pending)


def national_players(base, state):
    return worldcup_registrations(base, state)[0]


def worldcup_registrations(base, state, people=None, clubs=None):
    """Only a unique official player_id can identify a player. A row id belongs to the roster."""
    claims = {}
    conflicts = {}
    field = state.get("worldcup", {}).get("ids", [])
    for team in sorted(set(field)):
        for p in read(base / "worldcup" / f"{team}.json", []):
            pid = p.get("player_id")
            if (type(pid) is not int or pid <= 0 or p.get("team_id") != team
                    or p.get("status") != "official"):
                continue
            prior = claims.setdefault(pid, {}).setdefault(team, p)
            if prior != p:
                slots = conflicts.setdefault((pid, team), [prior])
                if p not in slots:
                    slots.append(p)
    selected = {pid: next(iter(by_team.values())) for pid, by_team in claims.items() if len(by_team) == 1}
    # Before the first complete refresh, the old listing repeats roster aliases.
    # Preserve an existing, evidenced assignment if the refresh ran out of budget.
    if len(field) != len(set(field)):
        previous = read(base / "players.json", {})
        for pid, by_team in claims.items():
            prior = previous.get(str(pid), {}).get("national_team_id")
            if prior in by_team:
                selected[pid] = by_team[prior]
    retired = reviewed_callups(base, state, selected, claims, conflicts, people, clubs)
    for pid, team in conflicts:
        if selected.get(pid, {}).get("team_id") == team:
            del selected[pid]
    return selected, retired, conflicts


def reviewed_slot(roster, proof, conflicts):
    """A repeated source ID needs explicit evidence for the two distinct slots."""
    fields = ("team_id", "id", "player_id", "jersey_number", "name", "date_of_birth", "club")
    official = [r for r in roster if r.get("status") == "official"]
    other = proof.get("other_slot")
    if conflicts:
        if not other or len(conflicts) != 2 or other.get("jersey_number") == proof.get("jersey_number"):
            return None
        fields += ("position",)
    elif other:
        return None
    def match(evidence):
        matches = [r for r in official if r.get("id") == evidence.get("id")
                   or r.get("jersey_number") == evidence.get("jersey_number")]
        if len(matches) == 1 and all(evidence.get(k) and evidence[k] == matches[0].get(k) for k in fields):
            return matches[0]
    if conflicts and match(other) not in conflicts:
        return None
    return match(proof)


def reviewed_callups(base, state, selected, claims, conflicts, people=None, clubs=None):
    """Apply exact private finals decisions. Return stale assignments safe to retire in the map."""
    identity = base.parent / "identity"
    ledger = identity / "decisions.jsonl"
    field = state.get("worldcup", {})
    if not ledger.exists() or field.get("season_id") != 188:
        return []
    decisions = [r for r in map(json.loads, ledger.read_bytes().splitlines())
                 if r.get("scope") == "worldcup-registration" and r["season_id"] == 188]
    if not decisions:
        return []
    if people is None:
        people = read(identity / "players.json", {})
    if clubs is None:
        clubs = read(identity / "clubs.json", {})

    def confirmed(records, key):
        item = records.get(key, {})
        if item.get("status") != "confirmed" or item.get("merged_into"):
            return {}
        return item

    retired = []
    for d in decisions:
        proof = d["evidence"]
        source = proof["player_id"]
        target = confirmed(people, d["player_id"])
        old = confirmed(people, d["previous_player"])
        team = confirmed(clubs, d["team"])
        prior = confirmed(clubs, d["previous_team"])
        dest = target.get("ids", {}).get("feed")
        stale = old.get("ids", {}).get("feed")
        slot = selected.get(source)
        if not slot or not target or not old or not team.get("national") or not prior.get("national"):
            continue
        roster = read(base / "worldcup" / f"{slot['team_id']}.json", [])
        collision = conflicts.get((source, slot["team_id"]))
        slot = reviewed_slot(roster, proof, collision)
        if not slot or (collision and (slot not in collision or d["previous_team"] != d["team"])):
            continue
        if (not proof.get("reference") or team["ids"]["feed"] != slot["team_id"]
                or any(not d.get(k) or target.get(k) != d[k] for k in ("name", "date_of_birth"))
                or not any(all(old.get(k) == r[k] for k in ("name", "date_of_birth")) for r in collision or [slot])
                or any(type(v) is not int or v <= 0 for v in (dest, stale)) or dest == stale
                or target.get("national_team") not in (None, d["team"])):
            continue
        if d["previous_team"] == d["team"]:
            # Replace a misidentified roster entry, never another active player claim.
            if source != stale or dest in claims or dest in selected:
                continue
        else:
            # Obsolete team listing used the roster row number as a player ID.
            previous = prior["ids"]["feed"]
            if (source != dest or previous in field["ids"] or stale in claims
                    or prior.get("name") != team.get("name")):
                continue
            alias = read(base / "worldcup" / f"{previous}.json", [])
            if not any(r.get("id") == stale and r.get("team_id") == previous
                       and all(r.get(k) == slot[k] for k in
                               ("player_id", "status", "name", "date_of_birth", "jersey_number")) for r in alias):
                continue
        if source != dest:
            del selected[source]
            selected[dest] = dict(slot, player_id=dest, name=target["name"], date_of_birth=target["date_of_birth"])
        retired.append(d)
    return retired


def add_match_clubs(out, state, leagues):
    """Clubs in our own saved matches that no list has: the feed cuts a competition's club list at 200."""
    listed = {c["id"] for entry in state["teams"].values() for c in entry.get("clubs") or []}
    known = state.setdefault("match_clubs", {})
    for item in read(Path(out) / "match-evidence-v1" / "queue.json", {}).values():
        match = item.get("fixture") or {}
        for side in ("home_team", "away_team"):
            club = match.get(side + "_id")
            if type(club) is int and club > 0 and club not in listed and match.get("league_id") in leagues:
                known[str(club)] = dict(name=match.get(side), league_id=match["league_id"])
    return [int(club) for club in known if int(club) not in listed]


def crawl(api, out, now, max_requests=300, reserve=600):
    base = Path(out) / "registry"
    state = read(base / "state.json", {"leagues": [], "teams": {}, "squads": {}, "worldcup": {}})
    stamp = datetime.fromisoformat(now.replace("Z", "+00:00"))
    budget = Budget(api, max_requests, reserve)
    report = dict(requests=0, leagues=0, clubs_listed=0, squads=0, stopped=None)

    def squad(team_id):
        if not due(state["squads"].get(str(team_id)), stamp):
            return
        body = budget.get(f"/api/v2/teams/{team_id}/squad/")
        write(base / "squads" / f"{team_id}.json", rows(body))
        state["squads"][str(team_id)] = now
        report["squads"] += 1

    try:
        if due(state.get("leagues_listed_at"), stamp) or not state["leagues"]:
            found, offset = [], 0
            while True:
                body = budget.get("/api/v2/leagues/", {"limit": 200, "offset": offset})
                page = rows(body)
                found += [dict(id=l.get("id"), name=l.get("name"), country=league_country(l), is_women=bool(l.get("is_women")))
                          for l in page]
                offset += len(page)
                if not page or offset >= ((body or {}).get("count") or 0 if isinstance(body, dict) else 0):
                    break
            state["leagues"], state["leagues_listed_at"] = found, now
        order = ordered_leagues(state["leagues"])
        report["leagues"] = len(order)
        top = [l for l in order if (league_country(l), text(l.get("name"))) in TOP_FIVE]
        rest = [l for l in order if l not in top]
        for step in [*top, "worldcup", *rest]:
            if step == "worldcup":
                listed = state["worldcup"]
                if listed.get("season_id") != 188 or due(listed.get("listed_at"), stamp):
                    try:
                        report["squads"] += refresh_worldcup(budget, base, state, now)
                    except InvalidFinals as exc:
                        report["worldcup_held"] = str(exc)
                for club in add_match_clubs(out, state, {l["id"] for l in order}):
                    squad(club)
                continue
            listed = state["teams"].setdefault(str(step["id"]), {})
            if due(listed.get("listed_at"), stamp):
                clubs = rows(budget.get("/api/v2/teams/", {"league_id": step["id"], "limit": 200}))
                listed["clubs"] = [dict(id=c.get("id"), name=c.get("name")) for c in clubs if type(c.get("id")) is int]
                listed["listed_at"] = now
                report["clubs_listed"] += 1
            for club in listed.get("clubs") or []:
                squad(club["id"])
    except Stop as stop:
        report["stopped"] = str(stop)
    report["requests"] = budget.used
    report["provider_remaining"] = budget.remaining
    write(base / "state.json", state)
    build_master(base, state)
    return report


def build_master(base, state):
    teams, players = {}, {}
    finalists = set(state.get("worldcup", {}).get("ids", []))
    for league_id, listed in state["teams"].items():
        for club in listed.get("clubs") or []:
            teams[str(club["id"])] = dict(name=club.get("name"), league_id=int(league_id))
    for club_id, club in state.get("match_clubs", {}).items():
        teams.setdefault(club_id, dict(club))
    for path in sorted((base / "squads").glob("*.json")):
        team_id = int(path.stem)
        if team_id in finalists:
            continue
        for p in read(path, []):
            if type(p.get("id")) is int:
                entry = players.setdefault(str(p["id"]), {})
                entry.update(name=p.get("name") or entry.get("name"), team_id=team_id,
                             position=p.get("position") or p.get("specific_position") or entry.get("position"),
                             date_of_birth=p.get("date_of_birth") or entry.get("date_of_birth"))
    for team_id in sorted(finalists):
        teams.setdefault(str(team_id), dict(name=None, national=True))
    for player_id, p in national_players(base, state).items():
        entry = players.setdefault(str(player_id), {})
        entry["national_team_id"] = p["team_id"]
        entry.setdefault("name", p.get("name"))
        entry.setdefault("date_of_birth", p.get("date_of_birth"))
    write(base / "teams.json", teams)
    write(base / "players.json", players)


def private_api():
    """The feed's address is kept in private storage, as for the match archive."""
    from hosted_match_store import checksum
    from published_team_context_job import ORIGIN_HASH
    from soccer_data_feed import PrivateStore
    origin = ((PrivateStore().get("published-team-xg-v1/connection.json") or {}).get("origin") or "").rstrip("/")
    if checksum(origin.encode()) != ORIGIN_HASH:
        raise SystemExit("Unexpected private connection")
    session = requests.Session()
    session.headers["Authorization"] = "Token " + os.environ["FOOTBALL_CONTEXT_KEY"]

    def get(path, params=None):
        try:
            res = session.get(origin + path, params=params, timeout=(5, 25), allow_redirects=False)
        except requests.RequestException:
            raise Stop("connection failed") from None
        found = re.search(r'"football"\s*;\s*r=(\d+)', res.headers.get("ratelimit", ""))
        remaining = int(found.group(1)) if found else None
        if res.status_code == 429:
            raise Stop("provider rate limit")
        if res.status_code != 200:
            get.last_status = res.status_code
            return None, remaining
        get.last_status = 200
        return res.json(), remaining
    return get, origin


def shape(api):
    """Types and key names only, never values: to see how an answer is laid out."""
    report = {}
    for path, params in (("/api/v2/leagues/", {"limit": 200, "offset": 0}), ("/api/v2/leagues/", None)):
        body, remaining = api(path, params)
        first = rows(body)[:1]
        report[path + ("?limit" if params else "")] = dict(
            body_type=type(body).__name__, keys=sorted(body)[:20] if isinstance(body, dict) else None,
            rows=len(rows(body)), first_row={k: type(v).__name__ for k, v in (first[0].items() if first and isinstance(first[0], dict) else [])},
            remaining_seen=remaining is not None, status=getattr(api, "last_status", None))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="the private repo copy")
    parser.add_argument("--max-requests", type=int, default=300)
    parser.add_argument("--reserve", type=int, default=600)
    parser.add_argument("--shape", action="store_true", help="print the shape of one leagues answer and stop")
    args = parser.parse_args()
    api, _ = private_api()
    if args.shape:
        print(json.dumps(shape(api)))
        return
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = crawl(api, args.out, now, args.max_requests, args.reserve)
    master = read(args.out / "registry" / "players.json", {})
    report.update(players_known=len(master), clubs_known=len(read(args.out / "registry" / "teams.json", {})))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
