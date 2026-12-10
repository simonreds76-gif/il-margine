"""Build stable private league and club IDs from the saved football registry."""
import argparse
import json
import re
from pathlib import Path

from football_squad_registry import league_country, ordered_leagues


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def extend_map(records, observations, prefix, width):
    """Keep missing records, and allocate above every existing ID, including merged records."""
    by_feed = {}
    highest = 0
    for key, row in records.items():
        if not re.fullmatch(rf"{prefix}-[0-9]{{{width}}}", key) or row["id"] != key:
            raise ValueError("Invalid map ID")
        number = int(key.split("-")[1])
        if number == 0:
            raise ValueError("Invalid map ID")
        highest = max(number, highest)
        feed_id = row["ids"].get("feed")
        if feed_id is not None:
            if type(feed_id) is not int or feed_id <= 0 or feed_id in by_feed:
                raise ValueError("Invalid or duplicate source ID")
            by_feed[feed_id] = key

    added = 0
    for feed_id, fields in sorted(observations.items()):
        if feed_id not in by_feed:
            highest += 1
            if highest >= 10 ** width:
                raise ValueError("ID range exhausted")
            key = f"{prefix}-{highest:0{width}d}"
            by_feed[feed_id] = key
            records[key] = {
                "id": key, "ids": {"feed": feed_id}, "status": "confirmed", "spellings": [],
                "image": {"saved": False, "version": None, "blocked": False},
            }
            added += 1
        row = records[by_feed[feed_id]]
        for field, value in fields.items():
            if value is not None or field not in row:
                row[field] = value
    return by_feed, added


def update_maps(state, teams, leagues, clubs):
    """Extend both maps in memory. A failed validation never publishes a partial map."""
    observed_leagues = {}
    for league in ordered_leagues(state["leagues"]):
        feed_id = league["id"]
        if feed_id <= 0 or feed_id in observed_leagues:
            raise ValueError("Invalid or duplicate league")
        observed_leagues[feed_id] = {"name": league.get("name"), "country": league_country(league) or None}
    league_ids, new_leagues = extend_map(leagues, observed_leagues, "IML", 4)

    national_ids = set(state.get("worldcup", {}).get("ids", []))
    if any(type(i) is not int or i <= 0 for i in national_ids):
        raise ValueError("Invalid national team ID")
    known_nationals = {row["ids"].get("feed") for row in clubs.values() if row.get("national")}
    observed_clubs = {}
    for key, team in teams.items():
        feed_id = int(key)
        if key != str(feed_id) or feed_id <= 0:
            raise ValueError("Invalid club ID")
        league_id = team.get("league_id")
        if league_id is not None and (type(league_id) is not int or league_id not in league_ids):
            raise ValueError("Unknown club league")
        observed_clubs[feed_id] = {
            "name": team.get("name"), "short_name": team.get("short_name"),
            "country": team.get("country"), "current_league": league_ids.get(league_id),
            "national": bool(team.get("national")) or feed_id in national_ids or feed_id in known_nationals,
        }
    for feed_id in national_ids - observed_clubs.keys():
        observed_clubs[feed_id] = {"name": None, "short_name": None, "country": None,
                                   "current_league": None, "national": True}
    _, new_clubs = extend_map(clubs, observed_clubs, "IMC", 5)
    return {"leagues": len(leagues), "new_leagues": new_leagues, "clubs": len(clubs), "new_clubs": new_clubs}


def build(archive, dry_run=False):
    registry, identity = archive / "registry", archive / "identity"
    paths = [identity / "leagues.json", identity / "clubs.json"]
    if paths[0].exists() != paths[1].exists():
        raise ValueError("Incomplete saved map")
    maps = [read_json(path) if path.exists() else {} for path in paths]
    totals = update_maps(read_json(registry / "state.json"), read_json(registry / "teams.json"), *maps)
    if not dry_run:
        identity.mkdir(exist_ok=True)
        for path, records in zip(paths, maps):
            data = (json.dumps(records, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
            if path.exists() and path.read_bytes() == data:
                continue
            pending = path.with_suffix(".tmp")
            pending.write_bytes(data)
            pending.replace(path)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path, help="checkout of the private archive")
    parser.add_argument("--dry-run", action="store_true", help="report totals without writing files")
    args = parser.parse_args()
    try:
        totals = build(args.archive, args.dry_run)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parser.exit(1, "Could not build the identity maps. Check the registry and saved maps.\n")
    print(json.dumps(totals, sort_keys=True))


if __name__ == "__main__":
    main()
