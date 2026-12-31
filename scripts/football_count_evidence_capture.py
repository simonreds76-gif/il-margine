"""Build a runner-local bundle for the fixtures with pending football counts."""
from argparse import ArgumentParser
from collections import Counter
import csv
from datetime import datetime, timezone, timedelta
from functools import lru_cache
import json
from pathlib import Path
import sys

from football_count_source_policy import pitch_team_counts, private_team_counts, time_of
from football_team_names import football_form_team_key as key

LEDGERS = (
    "football-form/team-shots-v4-shadow-clv.csv", "football-form/corners-v3-shadow-clv.csv",
    "football-form/team-shots-opponent-shadow.csv", "football-form/shots-fable-shadow.csv",
    "football-form/corners-fable-shadow.csv", "football-form/team-shots-v3-ema20-clv-monitor.csv",
    "football-form/corners-v0-clv-monitor.csv", "team-shots/shadow/team-shots-shadow-signals.csv",
    "team-shots/shadow/team-shots-shadow-signals.v2-nb-raw-live-dry-run.csv",
    "shortlist/settled-pnl.csv", "goalkeeper-saves/gk-saves-fable-shadow.csv",
    "goalkeeper-saves/gk-saves-v1-shadow-signals.csv",
)


def pending_fixtures(root, now):
    from football_count_reconciliation import bookmaker_review_pick_ids
    review = bookmaker_review_pick_ids(root)
    fixtures = {}
    for name in LEDGERS:
        path = root / "data" / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                status = str(row.get("result") or row.get("settled") or row.get("status") or "").strip().casefold()
                if status not in {"", "pending", "0", "false", "no"} or row.get("pick_id") in review:
                    continue
                kickoff = next((t for field in ("kickoff_utc","kickoff_iso","kick_off","kickoff_at","kickoff")
                                if (t := time_of(row.get(field))) is not None), None)
                if not kickoff:
                    continue
                kickoff = kickoff.astimezone(timezone.utc)
                if now-kickoff < timedelta(hours=3):
                    continue
                home, away = row.get("home_team"), row.get("away_team")
                if not (home and away) and " vs " in row.get("match", ""):
                    home, away = row["match"].split(" vs ", 1)
                league = row.get("league") or row.get("league_slug")
                if not home or not away or not league or key(home) == key(away):
                    continue
                ident = (kickoff.date().isoformat(), league, key(home), key(away))
                games = fixtures.setdefault(ident, {})
                item = games.setdefault(kickoff, {"home":home, "away":away, "keepers":False})
                item["keepers"] |= name.startswith("goalkeeper-saves/")
    due = [(ident, *next(iter(games.items()))) for ident, games in fixtures.items() if len(games) == 1]
    from corners_candidate_evidence import pending_result_fixtures
    queued = {ident for ident, _, _ in due}
    research = []
    for fixture in pending_result_fixtures(root, now):
        ko = time_of(fixture["kickoff_utc"])
        home, away = fixture["home_team"], fixture["away_team"]
        ident = (ko.date().isoformat(), fixture["league"], key(home), key(away))
        if ident not in queued:
            research.append((ident, ko, dict(home=home, away=away, keepers=False)))
            queued.add(ident)
    return sorted(due, key=lambda r: r[1], reverse=True) + sorted(research, key=lambda r: r[1], reverse=True)


def keeper_selection(players):
    result = {}
    for side in ("home", "away"):
        keepers = [p for p in players.values() if p["side"] == side and p["started"] and p["position"] == "G"]
        others = [p for p in players.values() if p["side"] == side and not p["started"] and p["position"] == "G"]
        if len(keepers) != 1 or any((p.get("minutes") or 0) > 0 for p in others):
            continue
        keeper = keepers[0]
        if type(keeper.get("saves")) is int and keeper["saves"] >= 0 and keeper["name"]:
            result[side] = [keeper["name"], keeper["saves"]]
    return result


def primary_result(reader, league, kickoff, home, away, keepers):
    doc = reader.find(league, kickoff, home, away)
    reader.final(doc)
    stats = reader.payload(doc, "stats")
    counts = private_team_counts(stats, doc["fixture"]["id"])
    named = {}
    if keepers:
        from hosted_match_consumers import BAD
        try:
            named = keeper_selection(reader.verified_counts(doc))
            squads = reader.lineups(doc)
            for side, keeper in named.items():
                shirt, = [p.get("jersey_number") for p in squads[side]["players"] if p.get("position") == "G"]
                keeper.append(shirt)
        except BAD:
            pass
    return counts, named


def pitch_keepers(lineups, players, fixture):
    if isinstance(players, dict):
        players = players.get("players")
    if not isinstance(players, list):
        return {}
    indexed = {p["player"]["id"]:p for p in players}
    if len(indexed) != len(players):
        return {}
    out = {}
    for side in ("home", "away"):
        squad = (lineups or {}).get(side) or {}
        starters = squad.get("starters") or []
        keepers = [p for p in starters if p.get("position_id") == 11]
        if squad.get("confirmed") is not True or len(starters) != 11 or len(keepers) != 1:
            continue
        if any(p.get("position_id") == 11 and p.get("player_id") in indexed for p in (squad.get("subs") or [])):
            continue
        keeper = keepers[0]
        found = indexed.get(keeper.get("player_id"), {})
        if found.get("team_id") != fixture[side+"_team"]["id"] or not keeper.get("name"):
            continue
        saves = [i.get("stat",{}).get("value") for g in found.get("stats", [])
                 for i in g.get("stats", {}).values() if i.get("key") == "saves"]
        if len(saves) == 1 and type(saves[0]) is int and saves[0] >= 0:
            out[side] = [keeper["name"], saves[0], keeper.get("shirt_number")]
    return out


def read_pitchapi(get, leagues):
    calls = 0

    def ask(path, **params):
        nonlocal calls
        if not get or calls >= 60:
            return None
        calls += 1
        return get(path, **params)

    @lru_cache(maxsize=16)
    def listing(league):
        value = ask(f"/leagues/{leagues[league]}/matches", status="played")
        return value if isinstance(value,list) else (value or {}).get("matches", [])

    def read(league, kickoff, home, away, keepers):
        if league not in leagues:
            return {}, {}
        candidates = [m for m in listing(league) if m.get("status") == "finished"
                      and time_of(m.get("time_utc")) == kickoff
                      and (key(m.get("home_team", {}).get("name")), key(m.get("away_team", {}).get("name"))) == (key(home),key(away))
                      and all(type(m.get("score_" + side)) is int and m["score_" + side] >= 0 for side in ("home", "away"))]
        if len(candidates) != 1:
            return {}, {}
        fixture, = candidates
        body = ask(f"/matches/{fixture['id']}/stats")
        counts = pitch_team_counts(body or {}, fixture)
        named = pitch_keepers(ask(f"/matches/{fixture['id']}/lineups"),
                              ask(f"/matches/{fixture['id']}/players"), fixture) if keepers else {}
        return counts, named

    return read


def capture(fixtures, primary, secondary, now, errors):
    records = []
    for ident, kickoff, match in fixtures:
        item = dict(fixture=list(ident), kickoff=kickoff.isoformat())
        args = (ident[1], kickoff, match["home"], match["away"])
        for source in ("private-feed","pitchapi"):
            try:
                read = primary if source == "private-feed" else secondary
                counts, keepers = read(*args, match["keepers"])
                if counts or keepers:
                    item[source] = dict(item, observed_at=now().isoformat(), counts=counts, keepers=keepers)
            except errors:
                # Never print an upstream exception body, URL or credential.
                pass
        records.append(item)
    return records


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--connection-scripts", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.connection_scripts.resolve()))
    from soccer_data_feed import PrivateStore
    from hosted_match_consumers import Reader, BAD, load_club_names
    from hosted_match_store import PREFIX, load_payload
    from pitchapi_lineups import default_get, LEAGUES
    now = lambda: datetime.now(timezone.utc)
    try:
        store = PrivateStore()
        reader = Reader(store, now, PREFIX, load_payload, club_names=load_club_names(store, now()))
    except BAD:
        reader = None
    records = capture(pending_fixtures(Path.cwd(), now()),
                      lambda *args: primary_result(reader, *args) if reader else ({}, {}),
                      read_pitchapi(default_get(), LEAGUES), now, BAD)
    args.out.write_text(json.dumps(dict(version=1, fixtures=records), ensure_ascii=False), encoding="utf-8")
    found = Counter(source for r in records for source in ("private-feed", "pitchapi") if source in r)
    print(f"Prepared verified counts for {len(records)} due fixtures. Sources found {dict(found)}.")


if __name__ == "__main__":
    main()
