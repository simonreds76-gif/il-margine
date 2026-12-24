"""Air Control: who is likely to head a shot, match by match. One small public file for the website.

Reads only our stored match evidence, plus the fixture list and missing player heights from the feed.
Every finished league match becomes one compact row, kept in private storage, so it is read once.
The model is fixed (scripts/config/air-control-model.json): nothing is fitted here.
A match with no line-up yet uses each club's last starting eleven, and says so.
"""
from __future__ import annotations

import base64
import gzip
import json
import math
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from match_odds_board import CLUBS, instant, stamp, upcoming

CONFIG = Path(__file__).resolve().parent / "config"
SEED, MODEL = CONFIG / "air-control-seed.json.gz", CONFIG / "air-control-model.json"
STATE = "air-control-v1/state.json"
PATHNAME = "air-control/board.json"
PUBLIC_URL = "https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/" + PATHNAME
LEAGUES = {1: "premier-league", 3: "la-liga", 4: "serie-a", 5: "bundesliga", 6: "ligue-1"}
DAYS, LAST, HEIGHTS_PER_RUN = 8, 6, 40
# Player row: [player, side, minutes, started, goalkeeper, headed shots, on target, duels won, duels lost, width]
PID, SIDE, MINS, START, GK, HEAD, ON, WON, LOST, WIDTH = range(10)
# Team row: [corners, crosses, accurate crosses, headed shots, headed shots from corners and set pieces]
# Goals, saves and shots cleared off the line count as on target: the feed's own totals do the same.
ON_TARGET = {"goal", "save", "blocked-off-line"}
RULES = 2                            # raise when a stored match row must be read again
SET_PIECES = {"corner", "set-piece", "free-kick", "throw-in-set-piece"}


def ordinal(day):
    return date.fromisoformat(day[:10]).toordinal()


class History:
    """Everything known before a match day. Add matches in date order; ask only about later days."""

    def __init__(self, people):
        self.people = people
        self.players, self.teams = defaultdict(list), defaultdict(list)
        self.league = [50.0, 9000.0]
        self.position = defaultdict(lambda: [5.0, 900.0])
        self.target, self.duels, self.team = [6.0, 20.0], [50.0, 100.0], [48.0, 20.0]

    def pos(self, pid):
        known = (self.people.get(str(pid)) or {}).get("pos") or "M"
        if known in ("CB", "FB", "W", "ST", "GK") or known == "M":
            return known
        widths = [r[2][WIDTH] for r in self.players[pid][-10:] if r[2][WIDTH] is not None]
        wide = bool(widths) and sum(abs(w - 50) for w in widths) / len(widths) > 21
        return {"D": "FB" if wide else "CB", "F": "W" if wide else "ST", "G": "GK"}.get(known, "M")

    def add(self, match):
        day = ordinal(match["d"])
        for side in (0, 1):
            head, against = match["t"][side][3], match["t"][1 - side][3]
            if head is None or against is None:
                continue
            self.teams[match["ha"[side]]].append((day, match, side))
            self.team[0] += head
            self.team[1] += 1
        for p in match["p"]:
            if p[GK] or p[HEAD] is None or not 0 < p[MINS] <= 130:
                continue
            self.players[p[PID]].append((day, match, p))
            for total in (self.league, self.position[self.pos(p[PID])]):
                total[0] += p[HEAD]
                total[1] += p[MINS]
            if p[ON] is not None:
                self.target[0] += p[ON]
                self.target[1] += p[HEAD]
            if p[WON] is not None:
                self.duels[0] += p[WON]
                self.duels[1] += p[WON] + p[LOST]

    def recent(self, pid, day):
        return [r[2] for r in self.players[pid] if day - 365 <= r[0] < day][-20:]

    def rate(self, club, day, allowed):
        """Headed shots for, or allowed, against the league average. 1 is average."""
        average = self.team[0] / self.team[1]
        rows = [m["t"][1 - side if allowed else side][3] for d, m, side in self.teams[club] if day - 365 <= d < day][-15:]
        return (sum(rows) + 6 * average) / (len(rows) + 6) / average

    def features(self, pid, club, opponent, opposing, day):
        rows = self.recent(pid, day)
        minutes, heads = sum(p[MINS] for p in rows), sum(p[HEAD] for p in rows)
        starts = [p[MINS] for p in rows if p[START]][-10:]
        expected = min(90, (sum(starts) + 225) / (len(starts) + 3))
        prior = self.position[self.pos(pid)]
        own = (heads + 450 * prior[0] / prior[1]) / (minutes + 450) * expected
        duels = [p for p in rows if p[WON] is not None]
        won, met = sum(p[WON] for p in duels), sum(p[WON] + p[LOST] for p in duels)
        height = self.height(pid)
        defenders = [h for h in (self.height(q) for q in opposing if self.pos(q) in ("CB", "FB")) if h]
        gap = (height - sum(defenders) / len(defenders)) / 10 if height and len(defenders) >= 3 else 0
        x = [math.log(own), math.log(self.rate(club, day, False)), math.log(self.rate(opponent, day, True)),
             (won + 15 * self.duels[0] / self.duels[1]) / (met + 15) - 0.5, gap]
        shown = [p for p in rows if p[ON] is not None]
        on = (sum(p[ON] for p in shown) + 20 * self.target[0] / self.target[1]) / (sum(p[HEAD] for p in shown) + 20)
        plain = (heads + 450 * self.league[0] / self.league[1]) / (minutes + 450) * expected
        return dict(x=x, on=on, plain=plain, known=len(rows) >= 3 and minutes >= 180, minutes=minutes, heads=heads,
                    won=won, met=met, matches=len(rows), expected=expected)

    def height(self, pid):
        return (self.people.get(str(pid)) or {}).get("cm")


def expect(features, model):
    """Expected headed shots for one starter."""
    return math.exp(max(-9.0, min(3.0, model["base"] + sum(w * v for w, v in zip(model["weights"], features["x"])))))


def chance(expected, spread):
    """At least one, when real counts vary more than a plain average allows (negative binomial)."""
    return min(0.98, max(0.002, 1 - (1 + expected / spread) ** -spread))


# ---- reading our stored matches ----

def compact(fixture, stats, player_stats, lineups):
    """One finished match as a small row. Raises ValueError when the shots do not add up."""
    sides = {fixture["home_team_id"]: 0, fixture["away_team_id"]: 1}
    shots = [s for s in stats["shotmap"] if s.get("sit") not in ("own-goal", "shootout") and s.get("gtype") != "own"]
    totals = [stats["stats"][name] for name in ("home", "away")]
    if any(abs(sum(1 for s in shots if s["home"] is (i == 0)) - totals[i]["total_shots"]) > 1 for i in (0, 1)):
        raise ValueError("Shots do not match the total")
    heads = [s for s in shots if s.get("body") == "head"]
    starters = {p["id"]: p["position"] for name in ("home", "away") for p in lineups["lineups"][name]["players"]}
    widths = {p["player_id"]: p["y"] for rows in (stats.get("average_positions") or {}).values() for p in rows}
    count, on = defaultdict(int), defaultdict(int)
    for s in heads:
        count[s["player_id"]] += 1
        on[s["player_id"]] += s["type"] in ON_TARGET
    players = [[p["player_id"], sides[p["team_id"]], p["minutes_played"], int(p["player_id"] in starters),
                int(starters.get(p["player_id"]) == "G" or bool(p.get("saves")) and p["player_id"] not in starters),
                count[p["player_id"]], on[p["player_id"]], p["aerial_won"], p["aerial_lost"],
                round(widths[p["player_id"]]) if p["player_id"] in widths else None]
               for p in player_stats["player_stats"] if p["minutes_played"]]
    if sum(p[START] for p in players) != 22:
        raise ValueError("Not 22 starters")
    teams = []
    for i, t in enumerate(totals):
        own = [s for s in heads if s["home"] is (i == 0)]
        crosses = t.get("crosses") or {}
        teams.append([t.get("corner_kicks"), crosses.get("total"), crosses.get("value"), len(own), sum(s["sit"] in SET_PIECES for s in own)])
    return dict(id=fixture["id"], d=fixture["event_date"][:10], lg=fixture["league_id"], h=fixture["home_team_id"], a=fixture["away_team_id"], p=players, t=teams,
                s=[[0 if s["home"] else 1, s["player_id"], round(s["pos"]["x"], 1), round(s["pos"]["y"], 1), round(s.get("xg") or 0, 3),
                    {"goal": "g", "save": "s", "blocked-off-line": "b", "block": "b", "post": "p"}.get(s["type"], "m"), int(s["sit"] in SET_PIECES)] for s in heads if s.get("pos")])


def newcomers(state, lineups):
    for name in ("home", "away"):
        for p in lineups["lineups"][name]["players"] + (lineups["lineups"][name].get("substitutes") or []):
            held = state["people"].setdefault(str(p["id"]), {})
            held.setdefault("n", p["name"])
            held.setdefault("pos", {"G": "GK"}.get(p.get("position"), p.get("position") or "M"))


def catch_up(store, load, state, now):
    """Read every finished match we do not hold yet."""
    # By day and clubs, not by number: the starting data and the feed number the same match differently.
    same = lambda day, home, away: (day, str(home), str(away))
    held, added, waiting, wrong = {same(m["d"], m["h"], m["a"]) for m in state["matches"]}, 0, 0, 0
    day = min(date.fromisoformat(state["through"]) - timedelta(days=3), now.date() - timedelta(days=3))
    while day <= now.date():
        for f in (store.get(f"match-evidence-v1/calendar/{day}.json") or {}).get("fixtures", []):
            key = same(f["event_date"][:10], f["home_team_id"], f["away_team_id"])
            if f["league_id"] not in LEAGUES or f["status"] != "finished" or key in held or f.get("replaced_by"):
                continue
            doc = store.get(f"match-evidence-v1/fixtures/{f['id']}/current.json") or {}
            refs = doc.get("resources") or {}
            if any((refs.get(k) or {}).get("status") != want for k, want in (("stats", "available"), ("player-stats", "available"), ("lineups", "confirmed"))):
                waiting += 1
                continue
            lineups = load(store, refs["lineups"])
            try:
                row = compact(f, load(store, refs["stats"]), load(store, refs["player-stats"]), lineups)
            except (ValueError, KeyError, TypeError):
                wrong += 1
                continue
            newcomers(state, lineups)
            state["matches"].append(row)
            held.add(key)
            added += 1
        day += timedelta(days=1)
    if added:
        state["matches"].sort(key=lambda m: (m["d"], str(m["id"])))
        state["through"] = max(m["d"] for m in state["matches"])
    first = str(now.date() - timedelta(days=370))
    state["matches"] = [m for m in state["matches"] if m["d"] >= first]
    return dict(added=added, waiting=waiting, wrong=wrong)


def line_up(store, load, state, event, kickoff, now):
    """(status, seen at, [home, away] elevens) from the stored line-ups, or None."""
    if kickoff - now > timedelta(hours=72):
        return None
    doc = store.get(f"match-evidence-v1/fixtures/{event}/current.json") or {}
    stages = doc.get("lineup_stages") or {}
    for stage in ("confirmed", "predicted"):
        ref = stages.get(stage)
        if not ref:
            continue
        # A "confirmed" flag hours before kick-off has been wrong before: until team news time it is an expected eleven.
        sure = stage == "confirmed" and kickoff - now <= timedelta(minutes=90)
        if not sure and now - instant(ref["last_checked"]) > timedelta(hours=30):
            continue
        body = load(store, ref)
        teams = [body["lineups"][name] for name in ("home", "away")]
        ids = [[p["id"] for p in t["players"]] for t in teams]
        if any(len(set(e)) != 11 for e in ids) or set(ids[0]) & set(ids[1]):
            continue
        newcomers(state, body)
        return ("confirmed" if sure else "expected"), ref["first_seen"], ids, [t.get("formation") or "" for t in teams]
    return None


def last_eleven(history, club):
    for _, match, side in reversed(history.teams[club]):
        eleven = [p[PID] for p in match["p"] if p[SIDE] == side and p[START]]
        if len(eleven) == 11:
            return eleven
    return None


def fill_heights(get, state, wanted):
    """Ask the feed for a few missing heights each run. An empty answer is not asked again for 30 days."""
    today, asked = date.today().toordinal(), 0
    for pid in wanted:
        person = state["people"].setdefault(str(pid), {})
        if person.get("cm") or today - person.get("asked", 0) < 30:
            continue
        if asked >= HEIGHTS_PER_RUN:
            break
        asked += 1
        status, body = get(f"/api/v2/players/{pid}/", {})
        if status != 200 or not isinstance(body, dict) or body.get("id") != pid:
            continue
        person["asked"] = today
        cm = body.get("height_cm") or body.get("height")
        if isinstance(cm, (int, float)) and 150 <= cm <= 215:
            person["cm"] = round(cm)
    return asked


# ---- the public file ----

def club_side(history, club, eleven, opponent, opposing, day, model, names, exact=None):
    players = []
    total = 0.0
    for pid in eleven:
        person = history.people.get(str(pid)) or {}
        keeper = history.pos(pid) == "GK"
        row = dict(n=person.get("n") or "Unknown", pos=history.pos(pid), cm=person.get("cm"), img=person.get("img"))
        if not keeper:
            f = history.features(pid, club, opponent, opposing, day)
            expected = expect(f, model)
            total += expected
            if exact is not None and f["known"]:
                exact.append(dict(id=pid, n=person.get("n"), club=club, p=round(chance(expected * f["on"], model["spread"]), 5), minutes=round(f["expected"], 1)))
            row.update(c=round(chance(expected, model["spread"]), 3) if f["known"] else None, on=round(chance(expected * f["on"], model["spread"]), 3) if f["known"] else None,
                       r=round(f["heads"] / f["minutes"] * 90, 2) if f["minutes"] >= 180 else None, m=f["matches"], won=f["won"], met=f["met"],
                       last=[[m["d"], names.get(str(m["ha"[1 - p[SIDE]]]), "?"), p[MINS], p[HEAD], p[WON], (p[WON] + p[LOST]) if p[WON] is not None else None]
                             for _, m, p in [r for r in history.players[pid] if r[2][SIDE] is not None][-LAST:]][::-1])
        players.append(row)
    games = [(m, side) for _, m, side in history.teams[club]][-10:]

    def mean(at, other=False):
        values = [m["t"][1 - side if other else side][at] for m, side in games]
        values = [v for v in values if v is not None]
        return round(sum(values) / len(values), 2) if values else None

    won = sum(p[WON] or 0 for m, side in games for p in m["p"] if p[SIDE] == side)
    lost = sum(p[LOST] or 0 for m, side in games for p in m["p"] if p[SIDE] == side)
    mapped = [(m, side) for m, side in games if m.get("s") is not None][-LAST:]
    shots = lambda own: [[*s[2:], (history.people.get(str(s[1])) or {}).get("n") or ""] for m, side in mapped for s in m["s"] if (s[0] == side) is own]
    return dict(xh=round(total * model["whole_team"], 2), games=len(games), head=mean(3), allowed=mean(3, True), corners=mean(0), crosses=mean(1), found=mean(2),
                setpiece=mean(4), duels=round(won / (won + lost), 3) if won + lost else None, players=players, mapped=len(mapped), shots=shots(True), faced=shots(False))


def averages(history):
    """What an average club does per match, for the marker on each bar."""
    rows = [t for club in history.teams.values() for _, m, side in club[-10:] for t in [m["t"][side]]]
    return [round(sum(r[i] for r in rows if r[i] is not None) / max(1, sum(r[i] is not None for r in rows)), 2) for i in range(5)]


def build(store, load, get, clubs, state, model, now, exact=None):
    report = dict(catch_up(store, load, state, now), matches=0, expected=0, last_eleven=0, no_eleven=0, leagues_failed=0, soon_without_line_up=0)
    history = History(state["people"])
    for m in state["matches"]:
        history.add(m)
    found = []
    for name, league in clubs["leagues"].items():
        try:
            events, _ = upcoming(get, league, now)
        except Exception:                                  # one league's list failing must not stop the others
            report["leagues_failed"] += 1
            continue
        ids = {c["club"]: int(i) for i, c in league["clubs"].items()}
        for event, kickoff, home, away in events:
            if kickoff <= now + timedelta(days=DAYS):
                found.append((name, event, kickoff, home, away, ids[home["club"]], ids[away["club"]], line_up(store, load, state, event, kickoff, now)))
    elevens = {}
    for name, event, kickoff, home, away, h, a, seen in found:
        elevens[event] = seen or ("last", None, [last_eleven(history, h), last_eleven(history, a)], ["", ""])
    fill = [p for f in sorted(found, key=lambda f: f[2]) for side in elevens[f[1]][2] if side for p in side]
    report["heights_asked"] = fill_heights(get, state, dict.fromkeys(fill))
    matches = []
    for name, event, kickoff, home, away, h, a, seen in sorted(found, key=lambda f: (f[2], f[0], f[1])):
        report["matches"] += 1
        status, at, ids, shapes = elevens[event]
        if None in ids:
            report["no_eleven"] += 1
            continue
        report["last_eleven" if status == "last" else "expected"] += 1
        report["soon_without_line_up"] += status == "last" and kickoff - now < timedelta(hours=20)
        day = kickoff.date().toordinal()
        players = []
        sides = [dict(club=club["name"], shape=shape, **club_side(history, x, mine, y, theirs, day, model, state["clubs"], players))
                 for club, shape, x, y, mine, theirs in ((home, shapes[0], h, a, ids[0], ids[1]), (away, shapes[1], a, h, ids[1], ids[0]))]
        if exact is not None:
            exact.append(dict(id=event, league=name, kickoff=stamp(kickoff), status=status, home=home["name"], away=away["name"],
                              names=[(state["people"].get(str(p)) or {}).get("n") or "" for side in ids for p in side], players=players))
        matches.append(dict(id=event, league=name, kickoff=stamp(kickoff), status=status, seen=stamp(instant(at)) if at else None, sides=sides))
    return dict(schema=2, checkedAt=stamp(now), through=state["through"], average=averages(history), matches=matches), report


def due(previous, now):
    """Once an hour, and every quarter hour while line-ups are coming out."""
    checked = instant((previous or {}).get("checkedAt"))
    if checked is None or now - checked >= timedelta(minutes=55):
        return True
    near = [instant(m.get("kickoff")) for m in previous.get("matches", [])]
    return any(k and now < k <= now + timedelta(minutes=100) for k in near) and now - checked >= timedelta(minutes=10)


def read_previous():
    try:
        with urllib.request.urlopen(f"{PUBLIC_URL}?at={int(datetime.now().timestamp())}", timeout=10) as reply:
            data = json.load(reply)
        return data if data.get("schema") == 2 else {}
    except (OSError, ValueError):
        return {}


def load_state(store):
    seed = json.loads(gzip.decompress(SEED.read_bytes()))
    saved = store.get(STATE)
    if not saved:
        return dict(seed, rules=RULES)
    state = json.loads(gzip.decompress(base64.b64decode(saved["body"])))
    if state.get("rules") != RULES:
        # Rows read under an older rule are dropped and read again; the starting data stays.
        state.update(matches=seed["matches"], through=seed["through"], rules=RULES)
    for pid, person in seed["people"].items():
        state["people"].setdefault(pid, {}).update({k: v for k, v in person.items() if v is not None})
    state["clubs"] = {**state["clubs"], **seed["clubs"]}
    return state


def pack(state):
    return dict(encoding="gzip+base64", body=base64.b64encode(gzip.compress(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)).decode())


def failed(board, report):
    """Why this run needs someone to look, or None. The old page sat empty for a month because nothing asked this."""
    if report["leagues_failed"] == 5:
        return "No fixture list could be read"
    if report["matches"] and not board["matches"]:
        return "Fixtures are listed but none has an eleven"
    if report["soon_without_line_up"] >= 3:
        return f"{report['soon_without_line_up']} matches within 20 hours have no line-up"
    if report["waiting"] + report["wrong"] >= 12:
        return f"{report['waiting'] + report['wrong']} finished matches could not be read"
    return None


def main(argv):
    from football_book_prices import client
    from hosted_match_store import load_payload
    from soccer_data_feed import PrivateStore

    now = datetime.now(timezone.utc)
    if "--force" not in argv and not due(read_previous(), now):
        print("Air Control: not due yet.")
        return 0
    store = PrivateStore()
    state = load_state(store)
    exact = []
    board, report = build(store, load_payload, client(), json.loads(CLUBS.read_text(encoding="utf-8")), state, json.loads(MODEL.read_text()), now, exact)
    print("Air Control:", json.dumps(report))
    problem = failed(board, report)
    if board["matches"] or not report["matches"] and report["leagues_failed"] == 0:
        store.put(STATE, pack(state))
        body = json.dumps(board, ensure_ascii=False, separators=(",", ":")).encode()
        if len(body) > 3_000_000:
            print("::error::The public file is too large; nothing published.")
            return 1
        if not os.environ.get("BLOB_READ_WRITE_TOKEN"):
            print("::error::No storage token; nothing published.")
            return 1
        from vercel import blob
        blob.sync.put_blob(PATHNAME, body, access="public", content_type="application/json", allow_overwrite=True, add_random_suffix=False, cache_control_max_age=60)
        if "--exact" in argv:
            # For the private paper record in the next step. Never published.
            Path(argv[argv.index("--exact") + 1]).write_text(json.dumps(dict(at=stamp(now), matches=exact), ensure_ascii=False), encoding="utf-8")
    if problem:
        print(f"::error::{problem}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
