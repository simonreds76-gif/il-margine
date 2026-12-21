"""Translate verified calendar rows to the three existing publishing contracts."""
from collections import defaultdict
import sys
from datetime import date, datetime, timedelta, timezone

from soccer_data_feed import Feed, LEAGUES, Pending, dt, norm, opaque, StoppageUnread

ALIASES = {"scfreiburg":"freiburg","fcunionberlin":"unionberlin","1fcunionberlin":"unionberlin",
           "fcbayernmuenchen":"bayernmunchen","bayernmunich":"bayernmunchen","fcbayernmunchen":"bayernmunchen",
           "bournemouth":"afcbournemouth","deportivolacoruna":"deportivoacoruna","alaves":"deportivoalaves",
           "fcbarcelona":"barcelona","parissg":"parissaintgermain","psg":"parissaintgermain","fclorient":"lorient",
           "olympiquedemarseille":"marseille","lemansfc":"lemans","toulousefc":"toulouse","staderennais":"rennes",
           "staderennaisfc":"rennes","stadebrestois29":"brest","stadebrestois":"brest","intermilan":"inter",
           "internazionalemilano":"inter","intermilano":"inter","rcceltadevigo":"celtavigo","rccelta":"celtavigo",
           "celta":"celtavigo","villarrealcf":"villarreal","realmadridcf":"realmadrid","fcinternazionale":"inter",
           "rasenballsportleipzig":"rbleipzig","uslecce":"lecce",
           "valenciacf":"valencia", "acmilan":"milan", "ipswichtown":"ipswich",
           "svwerderbremen":"werderbremen","fcaugsburg":"augsburg","1fsvmainz05":"mainz05",
           "fcschalke04":"schalke04","sv07elversberg":"elversberg","borussiamgladbach":"borussiamonchengladbach",
           "tsghoffenheim":"hoffenheim","bayer04leverkusen":"bayerleverkusen","scpaderborn07":"paderborn",
           "rcstrasbourg":"strasbourg","asmonaco":"monaco","rclens":"lens","levanteud":"levante",
           "racingdesantander":"racingsantander","olympiquelyonnais":"lyon",
           "hamburgsv":"hamburgersv","mainz":"mainz05","lehavreac":"lehavre",
           "acmonza":"monza","acffiorentina":"fiorentina"}


def team(name):
    key = norm(name)
    if key in {"1fckoln", "fckoln", "fccologne"}:
        return "koln"
    if key == "svelversberg":
        return "elversberg"
    return ALIASES.get(key, key)


def fixture_teams(f):
    return [f[k]["name"] for k in ("home_team", "away_team")]


def unique_name(name, names):
    hits = {v for v in names if team(v) == team(name)}
    if len(hits) != 1:
        raise Pending("Unresolved club identity: " + name)
    return hits.pop()


def game_id(league, f):
    return "m-" + opaque(league, f["id"])


def scheduled(league, start, end, old, feed=None):
    rows, _ = (feed or Feed()).calendar(league)
    existing = defaultdict(list)
    for row in old:
        existing[(team(row.get("home_team")), team(row.get("away_team")))].append(row)
    result = []
    for f in rows:
        kickoff = dt(f["utc_date"])
        if not start <= kickoff.date() <= end or f["status"] not in {"scheduled", "timed"}:
            continue
        home, away = fixture_teams(f)
        mid = game_id(league, f)
        matches = [r for r in existing[team(home), team(away)] if r.get("fixture_id") == mid
                   or r.get("match_date") == str(kickoff.date())]
        if len(matches) > 1:
            raise Pending("Ambiguous stored fixture")
        old_row = matches[0] if matches else {}
        # A moved fixture may have different players. Keep exact-kickoff XI evidence only.
        exact = old_row.get("kickoff_utc") and dt(old_row["kickoff_utc"]) == kickoff
        row = dict(old_row) if exact else dict(lineup_type="pending", home_status="Lineup Pending",
                     away_status="Lineup Pending", home_players=[], away_players=[], home_starters=[],
                     away_starters=[], home_subs=[], away_subs=[])
        row.update(fixture_id=mid, match_date=str(kickoff.date()), kickoff_utc=kickoff.isoformat(),
                   home_team=old_row.get("home_team") or home, away_team=old_row.get("away_team") or away)
        result.append(row)
    return sorted(result, key=lambda r: (r["kickoff_utc"], r["fixture_id"]))


def atlas_rows(aliases, clubs, registry, portraits, now, days, feed=None):
    feed = feed or Feed()
    fixtures, timestamps, unmatched = [], {}, set()
    for league in LEAGUES:
        atlas_league = "premier-league" if league == "epl" else league
        rows, timestamps[league] = feed.calendar(league)
        for f in rows:
            kickoff = dt(f["utc_date"])
            if f["status"] not in {"scheduled", "timed"} or not now < kickoff < now + timedelta(days=days):
                continue
            sides = []
            for side in ("home", "away"):
                raw = f[side + "_team"]["name"]
                name = aliases.get(atlas_league, {}).get(norm(raw))
                if name not in clubs:
                    name = unique_name(raw, clubs)
                record = f.get(side + "_manager") or {}
                named = record.get("name")
                hits = [m for m in registry["managers"] if named and norm(named) in
                        {norm(n) for n in (m["name"], *m.get("aliases", []))}]
                manager = None
                if len(hits) == 1:
                    m = hits[0]
                    manager = dict(id=m["id"], name=m["name"], checkedAt=timestamps[league],
                                   status="verified", portrait=portraits.get(m["id"], {}).get("file"))
                elif (atlas_league, name) not in unmatched:
                    # Log only (stderr), once per club: shows the exact spelling to add as an alias.
                    unmatched.add((atlas_league, name))
                    detail = repr(named) + f" ({len(hits)} matches in the identity list)" if named else "no manager name given"
                    print(f"Matchday manager not matched: {atlas_league} {name}: {detail}", file=sys.stderr)
                sides.append(dict(name=name, providerId="c-" + opaque(atlas_league, name), manager=manager))
            fixtures.append(dict(id=game_id(league, f), league=atlas_league, round=str(f.get("matchday") or ""),
                                 kickoff=kickoff.isoformat(), home=sides[0], away=sides[1]))
    if len(fixtures) > 220 or len({f["id"] for f in fixtures}) != len(fixtures):
        raise Pending("Invalid Atlas fixture count")
    return fixtures, timestamps


def verified_penalties(f, feed):
    from hosted_match_consumers import checked_penalties
    return checked_penalties(f, feed, _primary_penalties)


def _primary_penalties(f, feed):
    if f.get("status") != "finished" or f.get("shotmap_available") is not True:
        raise Pending("Final shot coverage unavailable")
    score = f.get("score") or {}
    if (any(type(score.get(k)) is not int for k in ("home", "away"))
            or score.get("went_to_extra_time") or score.get("went_to_penalties")):
        raise Pending("Regulation score unavailable")
    base = "matches/" + f["id"]
    packet = feed.read(base + "/shotmap")["body"]
    shots = packet.get("data")
    if not shots or not isinstance(shots, list) or packet.get("meta", {}).get("is_final") is not True:
        raise Pending("No verified final shot map")
    sides = {f[k]["id"] for k in ("home_team", "away_team")}
    if any(s.get("team_id") not in sides or type(s.get("is_penalty")) is not bool or not s.get("situation") for s in shots):
        raise Pending("Incomplete or mismatched shot data")
    penalties = []
    seen = {}
    timeline = None
    for shot in shots:
        if shot["situation"] in {"shootout", "penalty_shootout"}:
            continue
        if not shot["is_penalty"] and shot["situation"] != "penalty":
            continue
        if not shot["is_penalty"] or shot["situation"] != "penalty":
            raise Pending("Inconsistent penalty classification")
        sid = shot.get("id")
        if sid and sid in seen and seen[sid] == shot:
            continue
        if not sid or sid in seen or not shot.get("player_id") or not shot.get("player_name"):
            raise Pending("Ambiguous shot identity")
        seen[sid] = shot
        minute = shot.get("minute")
        outcome = {"goal":"scored", "miss":"missed", "save":"saved", "post":"woodwork"}.get(shot["result"])
        if type(minute) is not int or not 1 <= minute <= 90 or not outcome:
            raise Pending("Unverified penalty minute or outcome")
        if any(s["team_id"] == shot["team_id"] and abs(s["minute"] - minute) <= 2 for s in penalties):
            raise Pending("Possible retake")
        extra = 0
        if minute in (45, 90):
            if timeline is None:
                timeline = feed.read(base + "/timeline")["body"]["data"]
            kinds = {"scored":{"penalty_scored"}, "saved":{"penalty_saved","penalty_missed"},
                     "missed":{"penalty_missed"}, "woodwork":{"penalty_missed","penalty_hit_woodwork"}}
            events = [e for e in timeline["events"] if e["type"] in kinds[outcome] and e["minute"] == minute
                      and e.get("period") == ("first_half" if minute == 45 else "second_half")
                      and (e.get("team") or {}).get("id") == shot["team_id"]
                      and (e.get("player") or {}).get("id") == shot["player_id"]]
            if not events:
                # The timeline can stop before the last incidents. That leaves the figure unread, which
                # a second complete record may supply; two events for one penalty stay a hard hold.
                extra = None
            elif len(events) != 1 or type(events[0].get("extra_time")) is not int or events[0]["extra_time"] < 0:
                raise Pending("Ambiguous stoppage-time event")
            else:
                extra = events[0]["extra_time"]
        penalties.append(dict(shot, outcome=outcome,
                              label=None if extra is None else str(minute) + (f"+{extra}" if extra else "")))
    if any(p["label"] is None for p in penalties):
        raise StoppageUnread(penalties)
    return penalties
