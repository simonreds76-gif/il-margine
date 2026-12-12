"""Offline player-only links for historical props. No provider calls or database writes."""
from bisect import bisect_left
from collections import defaultdict
from datetime import date
import argparse
import gzip
import json
from pathlib import Path
import re
import sqlite3

from player_name_matching import fold_name_text


def fold(value):
    return " ".join(re.findall(r"[a-z0-9]+", fold_name_text(value or "").lower()))


def key(value):
    return fold(value).replace(" ", "")


def names(row):
    for value in (row.get("name"), row.get("short_name")):
        if value:
            yield value, None
    for s in row.get("spellings", []):
        if s.get("text") and s.get("status") == "confirmed":
            yield s["text"], s.get("club")


def index_names(people):
    index = defaultdict(set)
    for pid, row in people.items():
        if row.get("merged_into") or row.get("status") != "confirmed":
            continue
        for name, side in names(row):
            words = fold(name).split()
            for i in range(len(words)):
                index["".join(words[i:])].add((pid, side, None))
        for s in row.get("spellings", []):
            if (s.get("status") == "probable" and s.get("rule") == "repeated-near-match"
                    and s.get("club") and s.get("qualified_at")):
                index[key(s["text"])].add((pid, s["club"], s["qualified_at"][:10]))
    return index


def evidence(day, spells, sightings):
    """Do not stretch a current registration backwards or cross a change of team."""
    active = [s for s in spells if s["from"] <= day and (not s.get("to") or day <= s["to"])]
    if any(s["status"] != "confirmed" for s in active):
        return None
    teams = {s["club"] for s in active}
    sightings = {stamp: set(values) for stamp, values in sightings.items()}
    for s in spells:
        if s["status"] == "confirmed":
            sightings.setdefault(s["from"], set()).add(s["club"])
    recent = {team for stamp, values in sightings.items()
              if abs((date.fromisoformat(day)-date.fromisoformat(stamp)).days) <= 14 for team in values}
    if len(recent | teams) > 1:
        return None
    rule = "map-spell"
    if day in sightings:
        teams.update(sightings[day])
        rule = "dated-appearance"
    else:
        dates = sorted(sightings)
        i = bisect_left(dates, day)
        if 0 < i < len(dates):
            left, right = dates[i-1:i+1]
            # Never bridge an offseason. Require a nearby sighting for longer absences.
            span = (date.fromisoformat(right) - date.fromisoformat(left)).days
            if span <= 45 or (span <= 60 and recent and left[:4] == right[:4] and
                              not left[5:7] <= "06" < right[5:7]):
                teams.update(sightings[left] | sightings[right])
                if not active:
                    rule = "bounded-spell"
    if len(teams) == 1:
        return next(iter(teams)), rule


def choose(day, name, clubs, index, people, observations):
    matches = set()
    for pid, scope, qualified in index.get(key(name), ()):
        result = evidence(day, people[pid].get("clubs", []), observations.get(pid, {}))
        if result:
            team, rule = result
            if qualified and (qualified > day or rule != "dated-appearance"):
                continue
            if team in clubs and (not scope or scope == team):
                matches.add((pid, team, rule))
    return next(iter(matches)) if len(matches) == 1 else None


def feed_index(rows):
    ids = defaultdict(set)
    for pid, row in rows.items():
        source = row.get("ids", {}).get("feed")
        if source is not None:
            dest = pid
            seen = set()
            while rows[dest].get("merged_into"):
                if dest in seen:
                    raise ValueError("Cyclic identity")
                seen.add(dest)
                dest = rows[dest]["merged_into"]
            if rows[dest].get("status") == "confirmed":
                ids[str(source)].add(dest)
    return {source: next(iter(items)) for source, items in ids.items() if len(items) == 1}


def dated_observations(db, people, clubs, provider):
    players, teams = feed_index(people), feed_index(clubs)
    obs = defaultdict(lambda: defaultdict(set))
    # The warehouse joins its own records to get dates. No tip fixture ID or opponent is used.
    for table, predicate in (("lineup", "p.confirmed=1"), ("player_match", "p.minutes>0")):
        sql = f"""SELECT p.player_id, p.team_id, substr(f.when_utc,1,10)
                  FROM {table} p JOIN fixture f USING(provider, match_id)
                  WHERE p.provider=? AND p.team_id IN (f.home_id,f.away_id)
                  AND {predicate} AND f.home_score IS NOT NULL AND f.away_score IS NOT NULL"""
        for source, club, day in db.execute(sql, (provider,)):
            pid, team = players.get(str(source)), teams.get(str(club))
            if pid and team and not clubs[team].get("national"):
                obs[pid][day].add(team)
    return obs


def club_index(clubs):
    result = defaultdict(set)
    for cid, club in clubs.items():
        if club["status"] != "confirmed" or club.get("merged_into") or club.get("national"):
            continue
        for name, _ in names(club):
            result[key(name)].add(cid)
    return result


def sides(event):
    return re.split(r"\s+(?:vs?\.?|versus|[–—-])\s+", event, flags=re.I)


def posted(tip):
    player, selection = tip["player"], tip.get("selection") or ""
    if re.match(r"^(over|under) \d", player, re.I) and not re.match(r"^(over|under) \d", selection, re.I):
        return selection.strip()
    return player.strip()


def cup_sightings(cups, club_names, people, obs, decisions):
    by_name = defaultdict(set)
    for pid, row in people.items():
        if row.get("merged_into") or row["status"] != "confirmed":
            continue
        for s in row.get("clubs", []):
            if s["status"] == "confirmed":
                by_name[s["club"], key(row["name"])].add(pid)
    for slug, club in cups.items():
        teams = club_names.get(key(slug), set())
        if len(teams) != 1:
            continue
        team = next(iter(teams))
        for member in club["members"]:
            scope = "atlas-portrait/2026-27/" + slug + "/" + member["slug"]
            matches = by_name[team, key(member["name"])]
            if scope in decisions:
                matches = {decisions[scope]} if decisions[scope] else set()
            if len(matches) != 1:
                continue
            pid = next(iter(matches))
            for appearance in club.get("players", {}).get(member["slug"], []):
                obs.setdefault(pid, {}).setdefault(appearance["date"][:10], set()).add(team)


def reviewed_transfer(tip, people, history, clubs):
    # Reviewed exception to the 14-day queue. Roma on 24 Aug, then 23 minutes for
    # Monza in the cup on 1 Sep and a Monza league appearance on 8 Nov.
    # Both tips are 6 Sep. Do not infer the contractual transfer or loan date.
    pid, club = "IMP-001011", "IMC-00688"
    if (tip["id"] not in (929, 930) or tip["match_date"] != "2026-09-06"
            or tip["event"] != "Parma vs Monza" or tip["category"] != "seriea"
            or key(posted(tip)) != "ziolkowski" or club not in clubs):
        return None
    row = people.get(pid, {})
    if (row.get("status") != "confirmed" or row.get("merged_into")
            or key(row.get("name")) != "janziolkowski"):
        return None
    days = history.get(pid, {})
    if (days.get("2026-08-24") != {"IMC-00065"} or days.get("2026-09-01") != {club}
            or days.get("2026-11-08") != {club}):
        return None
    if any(teams != {club} for d, teams in days.items() if "2026-09-01" <= d <= "2026-11-08"):
        return None
    if any(s["club"] != club or s["status"] != "confirmed" for s in row["clubs"]
           if s["from"] <= tip["match_date"] <= (s.get("to") or "9999-12-31")):
        return None
    return pid, club, "reviewed-monza-spell"


def build(tips, people, clubs, pack, db, provider, cups):
    history = dated_observations(db, people, clubs, provider)
    by_name = index_names(people)
    by_club = club_index(pack["clubs"])
    # Reviewed short forms. Refuse any drift in the canonical club.
    for label, cid, expected in [
        ("Leipzig", "IMC-00080", "RB Leipzig"), ("Bayern", "IMC-00079", "FC Bayern München"),
        ("Schalke", "IMC-00692", "FC Schalke 04"), ("PSG", "IMC-00114", "Paris Saint-Germain"),
        ("Verona", "IMC-00076", "Hellas Verona"), ("Wolves", "IMC-00011", "Wolverhampton"),
        ("West Ham", "IMC-00008", "West Ham United"), ("FC Cologne", "IMC-00094", "1. FC Köln"),
        ("Koln", "IMC-00094", "1. FC Köln"), ("Racing de Santander", "IMC-00784", "Real Racing Club"),
    ]:
        if pack["clubs"].get(cid, {}).get("name") == expected:
            by_club[key(label)].add(cid)
    cup_sightings(cups, by_club, people, history, pack.get("atlas_portraits", {}))
    links = []
    for tip in sorted(tips, key=lambda r: r["id"]):
        if tip["market"] != "props" or tip.get("player_identity_id") or not tip.get("match_date"):
            continue
        day = date.fromisoformat(tip["match_date"]).isoformat()
        # A single club is enough. Do not infer the missing opponent or write fixture IDs.
        options = [by_club[key(side)] for side in sides(tip["event"])]
        if any(len(ids) > 1 for ids in options):
            continue
        match = choose(day, posted(tip), set().union(*options), by_name, people, history)
        if not match:
            match = reviewed_transfer(tip, people, history, set().union(*options))
        if not match:
            continue
        pid, team, rule = match
        if pack["players"].get(pid, {}).get("status") != "confirmed":
            continue
        links.append(dict(id=tip["id"], category=tip["category"], event=tip["event"], player=posted(tip),
                          match_date=day, player_identity_id=pid, club=team, rule=rule))
    return links


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("warehouse", "identity", "pack", "cups", "tips", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--provider", required=True)
    args = parser.parse_args()
    rows = json.loads(args.tips.read_bytes())
    if len(rows) != 466 or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Expected the 466 distinct historical props under review")
    with sqlite3.connect(args.warehouse.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA temp_store=MEMORY")
        result = build(rows, json.loads((args.identity/"players.json").read_bytes()),
                       json.loads((args.identity/"clubs.json").read_bytes()),
                       json.loads(gzip.decompress(args.pack.read_bytes())), conn, args.provider,
                       json.loads(args.cups.read_bytes()))
    args.output.write_text("[\n" + ",\n".join("  " + json.dumps(r, ensure_ascii=False)
                                              for r in result) + "\n]\n", encoding="utf8", newline="\n")
    print(f"{len(result)} linked, {len(rows)-len(result)} held")
