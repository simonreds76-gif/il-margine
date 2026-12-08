"""New fair odds (goalscorer v3, board version) for the fixtures in the line-up files.

Writes the same rows as the board's forecast file, to a separate preview file beside it, so the live board is
untouched until the preview file is chosen as its source. Chance to score is given the player starts.

    python scripts/goalscorer_v3_board.py            # write data/goalscorer/<league>/fair-odds-player-forecasts-v3.json
    python scripts/goalscorer_v3_board.py --dry-run  # print what would be written
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fair_odds_board as BOARD
import goalscorer_v3 as L
import lineup_cross_check as CHECK
import pitchapi_store as STORE
import shots_fable as LINES
from goalscorer_penalty_utils import HIERARCHY_SLOTS, best_name_match

ROOT = Path(__file__).resolve().parents[1]
MODEL_VERSION = "goalscorer_v3_board_20261207"
LEAGUES = ("epl", "serie-a", "la-liga", "bundesliga", "ligue-1")
PREVIEW_FILE = "fair-odds-player-forecasts-v3.json"
SHEETS_FILE = "data/goalscorer/pitchapi-upcoming-lineups.json"   # written by pitchapi_upcoming_lineups.py
BASE_ROLE = {"DEF": "CB", "MID": "CM", "FWD": "ST"}     # a starter with no history takes the base role of his line
LIMITED_MINUTES = 450                                    # under five full matches of history: shown, no value gap


def usual_roles(matches, day, half=120):
    """{player: the role he has started in most, recent starts counting more}, from matches before `day`."""
    weight = defaultdict(Counter)
    for match in matches:
        then = dt.date.fromisoformat(match["date"]).toordinal()
        if then >= day:
            continue
        for side in ("home", "away"):
            for player in match[side]["starters"]:
                if player["role"] != "GK":
                    weight[player["pid"]][player["role"]] += 0.5 ** ((day - then) / half)
    return {pid: max(sorted(roles), key=roles.get) for pid, roles in weight.items()}


def squads(matches):
    """{club: {player id: name}} for everyone who has appeared for the club."""
    out = defaultdict(dict)
    for match in matches:
        for side in ("home", "away"):
            team = match[side]
            for player in team["starters"] + team["subs"]:
                if player.get("name"):
                    out[team["tid"]][player["pid"]] = player["name"]
    return out


def find_player(name, squad):
    """The one player in `squad` this line-up name can mean, else None."""
    found = best_name_match(name, list(squad.values()), minimum_score=82)
    hits = [pid for pid, saved in squad.items() if found and saved == found]
    return hits[0] if len(hits) == 1 else None


def _played(matches):
    """{player: [appearances, minutes]} over starts and substitute appearances."""
    out = defaultdict(lambda: [0, 0.0])
    for match in matches:
        for side in ("home", "away"):
            for player in match[side]["starters"] + match[side]["subs"]:
                out[player["pid"]][0] += 1
                out[player["pid"]][1] += player.get("minutes") or 0
    return out


def by_clubs(saved):
    """{(league, home club id, away club id): team sheet} from the saved PitchAPI sheets file."""
    out = {}
    for entry in (saved or {}).get("fixtures", []):
        home, away = (entry.get("home") or {}).get("team_id"), (entry.get("away") or {}).get("team_id")
        if home and away:
            out[(entry.get("league"), home, away)] = entry
    return out


def upcoming_match(fixture, league, matches, lines, takers=None, sheets=None):
    """(the fixture as the engine reads it, "") or (None, why not).

    `sheets` is PitchAPI's own team sheets by (league, home id, away id). A starter named on that sheet takes its
    player id and position; anyone else takes the position he has started in most lately.

    `takers` is our own penalty taker list for the league, {club: {primary, secondary, tertiary}}. The first two
    listed names who start are the first and second taker; a club with no entry falls back to penalty records."""
    if any(len(fixture.get(side + "_players") or []) != 11 for side in ("home", "away")):
        return None, "incomplete_lineup"
    own = [match for match in matches if match.get("league") == league]
    names = {match[side]["tid"]: match[side]["name"] for match in own for side in ("home", "away")}
    home, away = LINES.team_id(fixture.get("home_team", ""), names), LINES.team_id(fixture.get("away_team", ""), names)
    if not home or not away or home == away:
        return None, "club_not_recognised"
    goals = lines.get((league, home, away))
    if not goals:
        return None, "no_match_odds_yet"
    day = dt.date.fromisoformat(str(fixture["match_date"])[:10]).toordinal()
    roles, clubs = usual_roles(matches, day), squads(matches)
    everyone = {pid: name for squad in clubs.values() for pid, name in squad.items()}
    sides = {}
    sheet = (sheets or {}).get((league, home, away)) or {}
    for side, tid in (("home", home), ("away", away)):
        entries = {BOARD.norm(entry.get("name")): entry for entry in fixture.get(side + "_starters") or []}
        named = {player["id"]: player for player in (sheet.get(side) or {}).get("starters") or [] if player.get("id")}
        on_sheet = {**{player["id"]: player.get("name") or "" for player in (sheet.get(side) or {}).get("subs") or [] if player.get("id")},
                    **{pid: player.get("name") or "" for pid, player in named.items()}}
        starters, used = [], set()
        for index, name in enumerate(fixture[side + "_players"]):
            group = (entries.get(BOARD.norm(name)) or {}).get("role_group") or ("GK" if index == 0 else "")
            listed_as = find_player(name, on_sheet)
            # The sheet's id is trusted only when our history knows it; otherwise the name finds the player.
            pid = (listed_as if listed_as in everyone else None) or find_player(name, clubs.get(tid, {})) or find_player(name, everyone)
            if pid in used:
                pid = None
            used.add(pid)
            known = pid is not None
            pid = pid or f"new:{tid}:{BOARD.norm(name)}"
            spot = (named.get(listed_as) or {}).get("pos")
            if group == "GK" or (spot is not None and spot < 20):
                role, basis = "GK", ""
            elif spot is not None:
                role, basis = L.role_of(spot), "team_sheet"
            elif roles.get(pid):
                role, basis = roles[pid], "usual_position"
            else:
                role, basis = BASE_ROLE.get(group, "CM"), "line_base"
            starters.append(dict(pid=pid, name=name, role=role, known=known, basis=basis))
        listed, place = (takers or {}).get(BOARD.norm(fixture.get(side + "_team"))) or {}, 0
        for slot in HIERARCHY_SLOTS:
            free = [player["name"] for player in starters if player["role"] != "GK" and "pen_order" not in player]
            hit = best_name_match(listed.get(slot) or "", free) if listed.get(slot) and place < 2 else None
            for player in starters:
                if hit and player["name"] == hit and "pen_order" not in player:
                    player["pen_order"], place = place, place + 1
                    break
        sides[side] = dict(tid=tid, starters=starters, subs=[])
    match_id = "upcoming|" + "|".join([league, str(fixture["match_date"])[:10], home, away])
    return dict(id=match_id, league=league, date=str(fixture["match_date"])[:10], future=True, lines=(goals[0], goals[1]),
                home=sides["home"], away=sides["away"], pens=[], goalmin=[], lineup_check=CHECK.compare(fixture, sheet or None)), ""


def _rows(fixture, upcoming, priced, matches, now):
    """The engine's prices for one fixture as board forecast rows."""
    history = _played(matches)
    through = max((match["date"] for match in matches), default="")
    # Confirmed only when our own line-up source and PitchAPI's team sheet agree (lineup_cross_check.py).
    status = "confirmed_roster" if upcoming.get("lineup_check") == CHECK.AGREED else "expected_roster"
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {player["pid"]: player["known"] for side in ("home", "away") for player in upcoming[side]["starters"]}
    named = {player["pid"] for side in ("home", "away") for player in upcoming[side]["starters"] if "pen_order" in player}
    basis = {player["pid"]: player["basis"] for side in ("home", "away") for player in upcoming[side]["starters"]}
    team_name = {upcoming["home"]["tid"]: fixture["home_team"], upcoming["away"]["tid"]: fixture["away_team"]}
    rows = []
    for price in priced:
        seen, minutes = history.get(price["pid"], (0, 0.0))
        rows.append(dict(
            match_date=upcoming["date"], home_team=fixture["home_team"], away_team=fixture["away_team"],
            player_team=team_name[price["team"]], player_name=price["name"], probability=price["p"],
            non_pen_lambda=price["lam"] - price["lam_pen"], penalty_lambda=price["lam_pen"],
            rate_basis="player_history" if seen else "role_baseline", limited_data=minutes < LIMITED_MINUTES,
            history_matches=seen, history_minutes=float(minutes), method="model", expected_minutes=round(price["m"] * 90, 1),
            input_through=through, allocation_status=status, trust_tier="T1", context_only_prior=False,
            lineup_fingerprint=BOARD.fingerprint(fixture), generated_at=stamp, model_version=MODEL_VERSION,
            role=price["role"], position_basis=basis.get(price["pid"], ""), team_expected_goals=round(price["G"], 3), goal_share=round(price["share"], 4),
            penalty_basis="club_taker_list" if price["pid"] in named else "penalty_record" if price.get("pen_rank") is not None else "",
            source_player_id=price["pid"] if known.get(price["pid"]) else None))
    return rows


def forecast_many(fixtures, matches, lines, now, takers=None, sheets=None):
    """[(league, fixture)] in; ({index: rows}, {index: why not}) out. One walk through the history prices them all.

    `takers` is {league: our penalty taker list} and `sheets` PitchAPI's team sheets; see `upcoming_match`."""
    earlier = lambda fixture: [match for match in matches if match["date"] < str(fixture["match_date"])[:10]]
    ready, skipped = {}, {}
    for index, (league, fixture) in enumerate(fixtures):
        upcoming, reason = upcoming_match(fixture, league, earlier(fixture), lines, (takers or {}).get(league), sheets)
        if upcoming:
            ready[index] = upcoming
        else:
            skipped[index] = reason
    out = {}
    if ready:
        last = max(upcoming["date"] for upcoming in ready.values())
        priced = defaultdict(list)
        for price in L.run([match for match in matches if match["date"] < last] + list(ready.values()), L.BOARD_VERSION):
            priced[price["fixture"]].append(price)
        for index, upcoming in ready.items():
            # A fixture earlier than the last one must not see matches played after it.
            if any(upcoming["date"] <= match["date"] < last for match in matches):
                only = [match for match in matches if match["date"] < upcoming["date"]]
                mine = [price for price in L.run(only + [upcoming], L.BOARD_VERSION) if price["fixture"] == upcoming["id"]]
            else:
                mine = priced[upcoming["id"]]
            out[index] = _rows(fixtures[index][1], upcoming, mine, earlier(fixtures[index][1]), now)
    return out, skipped


def forecast_fixture(fixture, league, matches, lines, now):
    """(board forecast rows for one fixture, "") or ([], why not)."""
    rows, skipped = forecast_many([(league, fixture)], matches, lines, now)
    return (rows[0], "") if 0 in rows else ([], skipped[0])


# ---------- files ----------
def load_history(root=ROOT):
    matches = []
    for league in LEAGUES:
        for name in (f"{league}-2025-2026.json.gz", f"{league}.json.gz"):
            path = root / "data/goalscorer/pitchapi" / name
            if STORE.exists(path):
                matches += L.load_season(path, league)
    return matches


def match_lines(root, matches, now, fetch=LINES.fetch_csv):
    """{(league, home id, away id): (home goals, away goals, source)}: the scans' own prices first, the public file behind."""
    names = {league: {m[side]["tid"]: m[side]["name"] for m in matches if m.get("league") == league for side in ("home", "away")} for league in LEAGUES}
    lines = {}
    try:
        cache = root / "data/football-form/shots-fable-line-names.json"
        learned = json.loads(cache.read_text("utf-8")) if cache.exists() else {}
        lines.update(LINES.upcoming_goals(fetch("fixtures.csv"), learned))
    except Exception:      # the public file being away must not stop the run
        pass
    saved = []
    for name in ("football-1x2-odds-history.csv", "football-goals-odds-history.csv"):
        path = root / "data/football-form" / name
        if path.exists():
            saved += BOARD.csv.DictReader(path.open(encoding="utf-8-sig", newline=""))
    lines.update(LINES.live_goals(saved, names, now))
    return lines


def taker_lists(root):
    """{league: {club: entry}} from our penalty taker files."""
    out = {}
    for league in LEAGUES:
        listed = BOARD.read_json(root / "data/goalscorer" / f"{league}-penalty-takers.json", {})
        out[league] = {BOARD.norm(club): entry for club, entry in listed.items() if isinstance(entry, dict)}
    return out


def lineup_fixtures(root, now):
    """Every fixture in the line-up files that has not kicked off."""
    out = []
    for league in LEAGUES:
        prefix = "" if league == "serie-a" else league + "-"
        for fixture in BOARD.read_json(root / "data/goalscorer" / f"{prefix}confirmed-lineups.json", {}).get("fixtures", []):
            kickoff = BOARD.instant(fixture.get("kickoff_utc"))
            if kickoff and kickoff > now:
                out.append((league, fixture))
    return out


def preview_path(root, league):
    return root / "data/goalscorer" / (league if league != "serie-a" else "") / PREVIEW_FILE


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="price and print, write nothing")
    parser.add_argument("--now", help="pretend this is the time (ISO, UTC); only with --dry-run")
    args = parser.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    if args.now:
        if not args.dry_run:
            raise SystemExit("--now is for dry runs only")
        now = dt.datetime.fromisoformat(args.now.replace("Z", "+00:00"))
    matches = load_history()
    fixtures = lineup_fixtures(ROOT, now)
    sheets = by_clubs(BOARD.read_json(ROOT / SHEETS_FILE, {}))
    rows, skipped = forecast_many(fixtures, matches, match_lines(ROOT, matches, now), now, taker_lists(ROOT), sheets)
    by_league = defaultdict(list)
    for index, (league, fixture) in enumerate(fixtures):
        label = f"{league}: {fixture.get('home_team')} v {fixture.get('away_team')}"
        if index in rows:
            by_league[league] += rows[index]
            limited = sum(row["limited_data"] for row in rows[index])
            placed = sum(row["position_basis"] == "team_sheet" for row in rows[index])
            print(f"{label}: {len(rows[index])} priced, {placed} with the team sheet's position, {limited} on limited history")
        else:
            print(f"{label}: not priced ({skipped[index]})")
    if args.dry_run:
        return
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for league in LEAGUES:
        path = preview_path(ROOT, league)
        previous = BOARD.read_json(path, {}).get("players", []) if path.exists() else []
        fresh = {(row["match_date"], row["home_team"], row["away_team"]) for row in by_league[league]}
        # Prices made before a kick-off stay as they were once the match has started.
        kept = [row for row in previous if (row["match_date"], row["home_team"], row["away_team"]) not in fresh
                and row["match_date"] >= (now - dt.timedelta(days=3)).date().isoformat()]
        if by_league[league] or kept:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(dict(generated_at=stamp, model_version=MODEL_VERSION, players=kept + by_league[league]),
                                       ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
