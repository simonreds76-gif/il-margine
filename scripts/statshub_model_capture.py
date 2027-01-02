"""Morning StatsHub capture for our own prop models (replaces the old player fouls and bookings searches).

Each morning, for the top 5 leagues' matches in the next 3 days:
- opening prices (off by default, 10 Dec 2026): the first time a match's player props are listed, every row for
  shots, shots on target, fouls, fouls won and tackles. StatsHub's connector allows only 200 different players,
  teams, matches and referees named a day, and one match's screens name about 40 players, so this stopped the
  10 Dec run. Opening prices for every match and bookmaker now come from the logged-in website snapshot
  ("StatsHub props odds snapshot") instead;
- the bookmakers' total cards line for every match (one read covers them all);
- the referee, once StatsHub names him, for matches inside the next 48 hours (one read per match, once);
- "to be booked" odds of every bookmaker for matches inside the next 48 hours, two reads per match (30 Dec 2026),
  for the private paper test of our cards model. The website snapshot has only four UK bookmakers for this market.
  They come last, soonest match first, and stop in time to leave the Lab its reads.

StatsHub allows 300 MCP reads a day on this account (connector "Limits" text, saved 3 Dec 2026). Player props come
first (9 Dec 2026: the Fair Odds Lab is public research, not our edge): this capture may use up to CAPTURE_CAP, and
the Lab's goalscorer odds only get what is left (at most 80). The day's reads go into a private report that the Lab
capture reads before spending anything.

Files go to --out (the private archive copy): openers/<day>/<league>-<match>.json.gz, cards/<day>-<HHMM>.json.gz,
card-odds/<day>-<HHMM>.json.gz, referees.json and state.json.

    python scripts/statshub_model_capture.py --out archive-copy/prices/statshub-model-capture
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
LEAGUES = {"epl": "premier-league.0z9xjh1", "serie-a": "serie-a.17atem7", "la-liga": "laliga.1ddpw68",
           "bundesliga": "bundesliga.19a8rva", "ligue-1": "ligue-1.13zyav8"}
STATS = ["shots", "shotsOnTarget", "fouls", "foulsWon", "tackles"]
DAILY_LIMIT, SPARE = 300, 20
CAPTURE_CAP = DAILY_LIMIT - SPARE
PAGE = 40
REFEREE_WINDOW = timedelta(hours=48)
CARD_WINDOW = timedelta(hours=48)
CARD_CAP = CAPTURE_CAP - 80            # reads: the Lab may need 80 after this
CARD_NAMES = 150                       # different matches and teams a day, of StatsHub's 200
SLOW = ("ReadTimeout", "ConnectTimeout", "ConnectionError")
REPORT_PREFIX = "model-capture/v1"
LAB_NAMES = {"epl": "Premier League", "serie-a": "Serie A", "la-liga": "La Liga", "bundesliga": "Bundesliga",
             "ligue-1": "Ligue 1"}   # the Fair Odds Lab's own league names (lab_public_profiles.LEAGUE)
DAYS = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
ROW = re.compile(r"^- (Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?:\d{1,2} [A-Z][a-z]{2} )?(\d\d):(\d\d) (.+?) v (.+?) \(id ([^)\s]+)\)")


class Stop(Exception):
    """slow: no answer in time, so the next read may well work. Everything else is a cap or a refusal."""

    def __init__(self, reason, slow=False):
        super().__init__(reason)
        self.slow = slow


class Reader:
    """Counts every StatsHub read against the day's share and stops cleanly at the cap or a refusal."""

    def __init__(self, api, used, cap=CAPTURE_CAP):
        self.api, self.used, self.cap, self.run = api, used, cap, 0

    def read(self, name, **args):
        if self.used >= self.cap:
            raise Stop("daily share used")
        self.used += 1
        self.run += 1
        try:
            return self.api.read(name, args)
        except Exception as error:   # refused, limited or broken: stop, keep what is saved
            reason = f"StatsHub refused ({getattr(error, 'status_code', None) or type(error).__name__})"
            detail = str(getattr(error, "detail", "") or "").strip()
            slow = not getattr(error, "status_code", None) and type(error).__name__ in SLOW
            raise Stop(reason + (f": {detail[:160]}" if detail else ""), slow) from None


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fixtures(reader, now):
    """Top 5 league matches not yet started in the next 3 days, soonest first."""
    found = []
    today = now.astimezone(timezone.utc).date()
    dates = {(today + timedelta(days=k)).weekday(): today + timedelta(days=k) for k in range(3)}
    for league, cid in LEAGUES.items():
        board = reader.read("getFixturesByDate", competitionId=cid, date=str(today), days=3, timeZone="UTC")
        for line in str(board.get("fixturesSummary") or "").splitlines():
            m = ROW.match(line.strip())
            if not m:
                continue
            day = dates.get(DAYS[m[1]])
            if day is None:
                continue
            kickoff = datetime(day.year, day.month, day.day, int(m[2]), int(m[3]), tzinfo=timezone.utc)
            if kickoff > now:
                found.append(dict(id=m[6], league=league, home=m[4], away=m[5], kickoff=stamp(kickoff)))
    return sorted(found, key=lambda f: f["kickoff"])


def prop_rows(reader, match_id):
    """Every listed over prop for the model markets in one match; [] when none are listed yet."""
    rows, page, pages = [], 1, 1
    while page <= pages:
        answer = reader.read("getPropScreener", games=[match_id], statTypes=STATS, type="over", hitRateFrom=0,
                             hitRateTo=100, oddsFrom=1.01, oddsTo=50, includeStale=True, pageSize=PAGE, page=page,
                             sortColumn="playerName", sortDirection="asc")
        rows += [{k: v for k, v in r.items() if k not in ("matchup", "matchId")} for r in answer.get("data") or []]
        pages = int((answer.get("pagination") or {}).get("totalPages") or 0)
        page += 1
    return rows


def again(reader, name, **args):
    """One read, and a second try when the first got no answer in time."""
    try:
        return reader.read(name, **args)
    except Stop as reason:
        if not reason.slow:
            raise
    return reader.read(name, **args)


def team_cards(reader, f, side):
    """One team's "to be booked" odds. StatsHub sometimes takes the name for another club ("Brentford" for "Brentford B"):
    then the club's own id, from this very match, is used."""
    ask = lambda team: again(reader, "getPlayerStatsWithOdds", matchId=f["id"], teamId=team, statType="yellowCards", line=0.5)
    team, answer = f[side], ask(f[side])
    if answer.get("teamName") != team:
        listed = again(reader, "search", query=f"{f['home']} v {f['away']}").get("fixtures") or []
        own = next((x.get(f"{side}TeamId") for x in listed if x.get("id") == f["id"]), None)
        answer = ask(own) if own else answer
    if answer.get("teamName") != team:
        print(f"::warning::Card odds: {team} was read as {answer.get('teamName')}, left out.")
        return []
    return [dict(id=p.get("id"), name=p["name"], team=team, prices=p["prices"])
            for p in answer.get("players") or [] if p.get("name") and p.get("prices")]


def card_odds(reader, matches, now, named):
    """"To be booked" odds of all bookmakers, both teams of each match.
    (matches with odds, names used today, why it stopped, matches left out because StatsHub was slow)."""
    found, named, why, missed, row = [], set(named), "finished", 0, 0
    for f in matches:
        if datetime.fromisoformat(f["kickoff"].replace("Z", "+00:00")) - now > CARD_WINDOW:
            break                                   # soonest first: the rest are later still
        new = {f["id"], f["home"], f["away"]} - named
        if reader.used + 2 > CARD_CAP or len(named) + len(new) > CARD_NAMES:
            why = "share used"
            break
        named |= new
        try:
            players = team_cards(reader, f, "home") + team_cards(reader, f, "away")
        except Stop as reason:
            if reason.slow:
                missed, row = missed + 1, row + 1
                if row < 2:                         # one slow match is left out, two in a row mean StatsHub is down
                    continue
            why = str(reason)
            break
        row = 0
        if players:
            found.append(dict(f, readAt=stamp(datetime.now(timezone.utc)), players=players))
    return found, sorted(named), why, missed


def capture(api, state, now, openers=False):
    """(files to write, new state, receipt). files: relative path -> JSON value."""
    state = dict(state or {})
    today = now.astimezone(UK).date().isoformat()
    day = state.get("day") or {}
    if day.get("date") != today:
        day = {"date": today, "reads": 0}
    opened, referees = dict(state.get("opened") or {}), dict(state.get("referees") or {})
    reader = Reader(api, int(day.get("reads") or 0))
    files, receipt = {}, dict(openers=0, rows=0, referees=0, cards=0, stopped="finished")
    try:
        matches = fixtures(reader, now)
        day["fixtures"] = [dict(id=f["id"], league=LAB_NAMES[f["league"]], ko=f["kickoff"], home=f["home"], away=f["away"])
                           for f in matches]
        live = {f["id"] for f in matches}
        opened = {k: v for k, v in opened.items() if k in live or now - datetime.fromisoformat(v.replace("Z", "+00:00")) < timedelta(days=7)}
        if matches:
            cards = reader.read("getMatchOdds", matchIds=[f["id"] for f in matches])
            files[f"cards/{today}-{now.astimezone(UK).strftime('%H%M')}.json.gz"] = dict(readAt=stamp(now), matches=matches, odds=cards)
            receipt["cards"] = len(matches)
        for f in matches:
            kickoff = datetime.fromisoformat(f["kickoff"].replace("Z", "+00:00"))
            if f["id"] not in referees and kickoff - now <= REFEREE_WINDOW:
                ref = ((reader.read("getMatchDetails", matchId=f["id"]).get("data") or {}).get("referees") or {})
                if ref.get("id"):
                    referees[f["id"]] = dict(ref, match=f, seenAt=stamp(now))
                    receipt["referees"] += 1
        for f in (matches if openers else []):
            if f["id"] in opened:
                continue
            rows = prop_rows(reader, f["id"])
            if not rows:
                continue                                # not listed yet: tried again next run
            files[f"openers/{f['kickoff'][:10]}/{f['league']}-{f['id']}.json.gz"] = dict(capturedAt=stamp(now), match=f, rows=rows)
            opened[f["id"]] = stamp(now)
            receipt["openers"] += 1
            receipt["rows"] += len(rows)
    except Stop as reason:
        receipt["stopped"] = str(reason)
    else:   # last, and with its own stop: a fault here costs nothing above and does not stop the Lab
        odds, day["cardNames"], receipt["cardOddsStopped"], receipt["cardOddsMissed"] = card_odds(reader, matches, now, day.get("cardNames") or [])
        receipt["cardOdds"] = len(odds)
        if odds:
            files[f"card-odds/{today}-{now.astimezone(UK).strftime('%H%M')}.json.gz"] = dict(readAt=stamp(now), matches=odds)
    day["reads"] = reader.used
    receipt.update(day=today, reads=reader.used, runReads=reader.run)
    if referees != state.get("referees"):
        files["referees.json"] = referees
    state.update(day=day, opened=opened, referees=referees)
    files["state.json"] = state
    return files, state, receipt


def report_for_lab(receipt, state):
    """The private report the lab odds capture reads: how much of the day's StatsHub allowance is left, and the
    day's fixtures in the lab's own format (it only prices matches listed here)."""
    refused = receipt["stopped"].startswith("StatsHub refused")
    return dict(day=receipt["day"], reads=receipt["reads"], done=True, providerStop=receipt["stopped"] if refused else None,
                fixtures=list((state.get("day") or {}).get("fixtures") or []))


def write(files, out):
    for name, value in files.items():
        path = Path(out) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith(".gz"):
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, separators=(",", ":"))
        else:
            path.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def main():
    from statshub_daily_io import Provider, Store
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    state_path = args.out / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    store = Store()
    now = datetime.now(timezone.utc)
    files, state, receipt = capture(Provider(store), state, now)
    write(files, args.out)
    store.put(f"{REPORT_PREFIX}/{receipt['day']}/report.json", report_for_lab(receipt, state))
    print("StatsHub model capture: " + json.dumps(receipt, sort_keys=True))
    if receipt["stopped"].startswith("StatsHub refused"):
        print(f"::warning::StatsHub model capture stopped: {receipt['stopped']}.")
    if str(receipt.get("cardOddsStopped")).startswith("StatsHub refused"):
        print(f"::warning::Card odds stopped: {receipt['cardOddsStopped']}.")


if __name__ == "__main__":
    main()
