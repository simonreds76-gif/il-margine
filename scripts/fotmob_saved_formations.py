"""Import formation metadata from saved FotMob captures without making requests."""
from __future__ import annotations

import argparse
import json
import re
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import lineup_cross_check as check
from shots_fable import alike

FORMATIONS_FILE = "data/goalscorer/fotmob-formations.json"
LEAGUES = {55: "serie-a", 47: "epl", 87: "la-liga", 54: "bundesliga", 53: "ligue-1"}
KICKOFF_SLACK = timedelta(minutes=5)


def formation(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"\s+", "", value.strip().replace("–", "-"))
    if not re.fullmatch(r"[1-9](?:-[1-9]){1,4}", value):
        return ""
    return value if sum(map(int, value.split("-"))) == 10 else ""


def _local_id(value):
    return int(value) if re.fullmatch(r"[1-9][0-9]{0,11}", str(value)) else None


def link_capture(packet, fixtures):
    """Bridge an official match-detail capture to one current Lab fixture."""
    if not isinstance(packet, dict):
        return None
    general = packet.get("general") or {}
    lineup = (packet.get("content") or {}).get("lineup") or {}
    match_id = _local_id(general.get("matchId"))
    league = LEAGUES.get(_local_id(general.get("leagueId")))
    kickoff = check._kickoff(general.get("matchTimeUTCDate") or general.get("matchTimeUTC"))
    if not (match_id and league and kickoff and lineup.get("lineupType") == "standard"):
        return None

    metadata = {}
    names = {}
    for side in check.SIDES:
        club = general.get(side + "Team") or {}
        sheet = lineup.get(side + "Team") or {}
        team_id = _local_id(club.get("id"))
        if not team_id or team_id != _local_id(sheet.get("id")) or not club.get("name"):
            return None
        names[side] = club["name"]
        metadata[side + "_team_id"] = team_id
        metadata[side + "_formation"] = formation(sheet.get("formation"))
    if (metadata["home_team_id"] == metadata["away_team_id"]
            or not any(metadata[side + "_formation"] for side in check.SIDES)):
        return None

    matches = [fixture for group, fixture in fixtures
               if group == league and fixture.get("fixture_id")
               and (scheduled := check._kickoff(fixture.get("kickoff_utc")))
               and abs(scheduled - kickoff) <= KICKOFF_SLACK
               and all(alike(names[side], fixture.get(side + "_team") or "")
                       and (not fixture.get(side + "_fotmob_team_id")
                            or _local_id(fixture[side + "_fotmob_team_id"]) == metadata[side + "_team_id"])
                       for side in check.SIDES)]
    if len(matches) != 1:
        return None
    fixture = matches[0]
    return dict(league=league, fixture_id=fixture["fixture_id"], kickoff_utc=fixture["kickoff_utc"],
                match_id=match_id, home_team=fixture["home_team"], away_team=fixture["away_team"], **metadata)


def collect(paths, fixtures):
    linked = {}
    ambiguous = set()
    for path in paths:
        packet = json.loads(path.read_text(encoding="utf-8-sig"))
        row = link_capture(packet, fixtures)
        if row is None:
            continue
        key = (row["league"], row["fixture_id"])
        if key in linked and linked[key] != row:
            ambiguous.add(key)
        linked[key] = row
    return [row for key, row in sorted(linked.items()) if key not in ambiguous]


def by_fixture(payload):
    indexed = {}
    if not isinstance(payload, dict):
        return indexed
    for row in payload.get("fixtures") or []:
        if isinstance(row, dict) and row.get("fixture_id") and row.get("league"):
            indexed.setdefault((row["league"], row["fixture_id"]), []).append(row)
    return indexed


def for_fixture(index, league, fixture):
    rows = index.get((league, fixture.get("fixture_id")), [])
    if len(rows) != 1:
        return {}
    row = rows[0]
    ids = [_local_id(row.get(side + "_team_id")) for side in check.SIDES]
    if (not _local_id(row.get("match_id")) or not all(ids) or ids[0] == ids[1]
            or check._kickoff(row.get("kickoff_utc")) != check._kickoff(fixture.get("kickoff_utc"))):
        return {}
    for side, team_id in zip(check.SIDES, ids):
        expected = fixture.get(side + "_fotmob_team_id")
        if (check._fold(row.get(side + "_team")) != check._fold(fixture.get(side + "_team"))
                or (expected and team_id != _local_id(expected))):
            return {}
    return {side: formation(row.get(side + "_formation")) for side in check.SIDES}


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="+", help="Saved match-detail JSON exports")
    parser.add_argument("--root", type=Path, default=root, help="Checkout with the current Lab fixture files")
    parser.add_argument("--out", type=Path, help="Defaults to data/goalscorer/fotmob-formations.json in the checkout")
    args = parser.parse_args()
    fixtures = []
    for league in LEAGUES.values():
        prefix = "" if league == "serie-a" else f"{league}-"
        path = args.root / "data/goalscorer" / f"{prefix}confirmed-lineups.json"
        if path.is_file():
            fixtures.extend((league, row) for row in json.loads(path.read_text(encoding="utf-8-sig"))["fixtures"])
    rows = collect(args.captures, fixtures)
    if not rows:
        parser.exit(1, "No saved confirmed formations matched the fixture files.\n")
    out = args.out or args.root / FORMATIONS_FILE
    with NamedTemporaryFile("w", dir=out.parent, encoding="utf-8", delete=False) as file:
        json.dump({"fixtures": rows}, file, ensure_ascii=False, indent=2)
        file.write("\n")
        temp = Path(file.name)
    temp.replace(out)
    print(f"Saved confirmed formation metadata for {len(rows)} fixtures.")


if __name__ == "__main__":
    main()
