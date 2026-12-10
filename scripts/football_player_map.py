"""Build private player identities and club spells from dated squads and confirmed match sheets."""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import gzip
from itertools import combinations, groupby
import json
from pathlib import Path

from football_identity_map import extend_map, read_json
from hosted_match_store import load_payload


def utc_day(stamp):
    instant = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if instant.tzinfo:
        instant = instant.astimezone(timezone.utc)
    return instant.date().isoformat()


def native(value):
    return type(value) is int and value > 0


class ArchivedBodies:
    def __init__(self, archive):
        self.archive = archive

    def get(self, key):
        # load_payload validates the reference and verifies the unpacked body's SHA.
        path = Path(key)
        return read_json(self.archive / path.parent / path.name[:2] / path.name)


def hold(review, key, kind, **fields):
    review.setdefault(key, {"kind": kind, "status": "review", **fields})


def collect(archive, clubs, review, as_of):
    registry = archive / "registry"
    master = read_json(registry / "players.json")
    stamps = read_json(registry / "state.json")["squads"]
    by_team = {row["ids"]["feed"]: row for row in clubs.values() if "feed" in row["ids"]}
    profiles, events = {}, set()
    national_seen = {}

    def observe(pid, team, day, source):
        club = by_team.get(team)
        if club is None:
            hold(review, f"unknown-club/{team}", "unknown-club", team_id=team)
        elif club["national"]:
            if day > national_seen.get(pid, ("", None))[0]:
                national_seen[pid] = (day, club["id"])
            elif national_seen[pid][0] == day and national_seen[pid][1] != club["id"]:
                national_seen[pid] = (day, None)
                hold(review, f"national-conflict/{pid}/{day}", "national-conflict", player_id=pid, date=day)
        else:
            events.add((day, pid, club["id"], source))

    for key, row in master.items():
        pid = int(key)
        if not native(pid) or str(pid) != key:
            raise ValueError("Invalid registry player ID")
        profiles[pid] = {k: row.get(k) for k in ("name", "date_of_birth", "position")}
        team = row.get("national_team_id")
        if team is not None:
            if team in by_team:
                profiles[pid]["national_team"] = by_team[team]["id"]
            else:
                hold(review, f"unknown-club/{team}", "unknown-club", team_id=team)

    # teams.json and the player master keep a single team. The dated squad files retain both
    # sightings when two squads claim the same person.
    squad_dir = registry / "squads"
    if not squad_dir.is_dir() and any(p.get("team_id") for p in master.values()):
        raise ValueError("Missing squad evidence")
    for path in sorted(squad_dir.glob("*.json")):
        team = int(path.stem)
        day = utc_day(stamps[path.stem])
        if day > as_of:
            continue
        for row in read_json(path):
            pid = row.get("id")
            if native(pid):
                profiles.setdefault(pid, {"name": row.get("name")})
                observe(pid, team, day, "squad list")

    bodies = ArchivedBodies(archive)
    fixtures = 0
    for path in sorted((archive / "match-evidence-v1/fixtures").glob("*/current.json")):
        pointer = read_json(path)
        ref = (pointer.get("lineup_stages") or {}).get("confirmed")
        if not ref:
            continue
        fixture = pointer["fixture"]
        day = utc_day(fixture["event_date"])
        if day > as_of:
            continue
        body = load_payload(bodies, ref)
        event = fixture["id"]
        if (str(event) != path.parent.name or body["event_id"] != event or
                ref["status"] != "confirmed" or body["lineup_status"] != "confirmed"):
            raise ValueError("Mismatched archived line-up")
        fixtures += 1
        for side in ("home", "away"):
            squad = body["lineups"][side]
            team = squad["team_id"]
            if not native(team) or team != fixture[side + "_team_id"]:
                raise ValueError("Mismatched line-up team")
            for index, row in enumerate(squad["players"] + (squad.get("substitutes") or [])):
                pid = row.get("id")
                if not native(pid):
                    hold(review, f"missing-player-id/{event}/{side}/{index}", "missing-player-id",
                         fixture=event, side=side, name=row.get("name"), date=day)
                    continue
                profile = profiles.setdefault(pid, {})
                for field in ("name", "position"):
                    if not profile.get(field):
                        profile[field] = row.get(field)
                observe(pid, team, day, "line-up")
    for pid, (_, club) in national_seen.items():
        profiles[pid].setdefault("national_team", club)
    return profiles, events, fixtures


def read_evidence(folder, incoming):
    """Squads rotate in place. Save their dated sightings and replay current confirmed match sheets."""
    by_month = defaultdict(set)
    by_player = defaultdict(list)
    for event in incoming:
        day, pid, club, source = event
        if source == "squad list":
            by_month[day[:7]].add(event)
        else:
            by_player[pid].append((day, club, source))
    changes = {}
    months = set(by_month) | {path.name[:7] for path in folder.glob("????-??.json.gz")}
    for month in sorted(months):
        path = folder / (month + ".json.gz")
        saved = set()
        if path.exists():
            saved = {tuple(item) for item in json.loads(gzip.decompress(path.read_bytes()))}
        new = by_month[month] - saved
        saved.update(new)
        if new:
            raw = json.dumps(sorted(saved), separators=(",", ":")).encode()
            changes[path] = gzip.compress(raw, compresslevel=6, mtime=0)
        for day, pid, club, source in saved:
            by_player[pid].append((day, club, source))
    return by_player, changes


def club_spells(player, sightings, review):
    recent, spells = {}, []
    disputed_dates = defaultdict(set)
    last_lineup = None
    for stamp, group in groupby(sorted(sightings), key=lambda r: r[0]):
        day = date.fromisoformat(stamp)
        active = {club: seen for club, seen in recent.items() if day - seen <= timedelta(days=14)}
        rows = list(group)
        clubs = {club for _, club, _ in rows}
        lineups = {club for _, club, source in rows if source == "line-up"}
        for a, b in combinations(sorted(active.keys() | clubs), 2):
            if a not in clubs and b not in clubs:
                continue
            key = f"club-conflict/{player}/{a}/{b}"
            first = min(active.get(a, day), active.get(b, day)).isoformat()
            hold(review, key, "club-conflict", player=player, clubs=[a, b], first_seen=first, last_seen=stamp)
            item = review[key]
            item["first_seen"] = min(first, item["first_seen"])
            item["last_seen"] = max(stamp, item["last_seen"])
            for member in (a, b):
                observed = day if member in clubs else active[member]
                disputed_dates[member].add(observed.isoformat())
        recent = active | dict.fromkeys(clubs, day)
        choices = lineups or clubs
        if len(choices) != 1:
            continue
        club = next(iter(choices))
        if lineups:
            last_lineup = (club, day)
        elif last_lineup and club != last_lineup[0] and day - last_lineup[1] <= timedelta(days=14):
            continue
        if not spells or spells[-1]["club"] != club:
            if spells:
                spells[-1]["to"] = (day - timedelta(days=1)).isoformat()
            spells.append({"club": club, "from": stamp, "to": None, "how": "line-up" if lineups else "squad list"})
        spells[-1]["last_seen"] = stamp
    for spell in spells:
        disputed = any(spell["from"] <= d <= spell["last_seen"] for d in disputed_dates[spell["club"]])
        spell["status"] = "review" if disputed else "confirmed"
    return spells


def keep_prior_spells(player, previous, current, review):
    """Keep an earlier published spell as a closed, disputed record if late evidence supersedes it."""
    for old in previous:
        if any(s["club"] == old["club"] and s["from"] <= old["last_seen"] and
               old["from"] <= s["last_seen"] for s in current):
            continue
        current.append(dict(old, to=old["to"] or old["last_seen"], status="review"))
        hold(review, f"superseded-spell/{player}/{old['from']}/{old['club']}", "superseded-spell",
             player=player, club=old["club"], first_seen=old["from"], last_seen=old["last_seen"])
    return sorted(current, key=lambda s: (s["from"], s["club"]))


def map_bytes(rows):
    # Compact, one record per line so a changed player has a readable Git diff.
    lines = (json.dumps(k) + ":" + json.dumps(rows[k], ensure_ascii=False, separators=(",", ":"), sort_keys=True)
             for k in sorted(rows))
    return ("{\n" + ",\n".join(lines) + "\n}\n").encode("utf-8")


def build(archive, as_of, dry_run=False):
    identity = archive / "identity"
    path, review_path = identity / "players.json", identity / "review.json"
    evidence = identity / "club-observations"
    if evidence.is_dir() and not path.exists():
        raise ValueError("Cannot reseed players with existing club observations")
    people = read_json(path) if path.exists() else {}
    review = read_json(review_path) if review_path.exists() else {}
    before = {key: row.copy() for key, row in people.items()}
    profiles, events, fixtures = collect(archive, read_json(identity / "clubs.json"), review, as_of)
    by_feed, added = extend_map(people, profiles, "IMP", 6)
    sightings, changes = read_evidence(evidence, events)
    if sightings.keys() - by_feed.keys():
        raise ValueError("Historical club evidence has an unknown player")
    for pid in by_feed:
        row = people[by_feed[pid]]
        spells = club_spells(row["id"], sightings.get(pid, []), review)
        row["clubs"] = keep_prior_spells(row["id"], row.get("clubs", []), spells, review)
    for key, row in people.items():
        row.setdefault("clubs", [])
        for field in ("national_team", "name", "date_of_birth", "position"):
            row.setdefault(field, None)
        row.setdefault("created", as_of)
        if row != before.get(key):
            row["updated"] = as_of
    if not dry_run:
        changes[path] = map_bytes(people)
        changes[review_path] = map_bytes(review)
        for target, data in changes.items():
            if target.is_file() and target.read_bytes() == data:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            pending = target.with_suffix(".tmp")
            pending.write_bytes(data)
            pending.replace(target)
    return {"players": len(people), "new_players": added, "confirmed_lineups": fixtures,
            "club_spells": sum(len(p["clubs"]) for p in people.values()), "review_items": len(review)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        report = build(args.archive, datetime.now(timezone.utc).date().isoformat(), args.dry_run)
    except (KeyError, OSError, ValueError, TypeError, AttributeError, EOFError):
        parser.exit(1, "Could not build player identities. Check the private registry, maps and match evidence.\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
