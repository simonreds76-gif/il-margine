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
from goalscorer_prematch import fixtures_in_window, scope_ids
import goalscorer_v3 as L
import lineup_cross_check as CHECK
import pitchapi_store as STORE
import shots_fable as LINES
from goalscorer_penalty_utils import HIERARCHY_SLOTS, best_name_match, norm_text

ROOT = Path(__file__).resolve().parents[1]
MODEL_VERSION = "goalscorer_v3_board_20261207"
LEAGUES = ("epl", "serie-a", "la-liga", "bundesliga", "ligue-1")
PREVIEW_FILE = "fair-odds-player-forecasts-v3.json"
SHEETS_FILE = "data/goalscorer/pitchapi-upcoming-lineups.json"   # written by pitchapi_upcoming_lineups.py
BASE_ROLE = {"DEF": "CB", "MID": "CM", "FWD": "ST"}
LINE_OF = {"GK": "GK", "CB": "DEF", "FB": "DEF", "DM": "MID", "CM": "MID", "WM": "MID", "AM": "MID", "W": "FWD", "ST": "FWD"}     # a starter with no history takes the base role of his line
LIMITED_MINUTES = 450                                    # under five full matches of history: shown, no value gap
ELEVEN_FITS = 6                                          # starters a club's squad must hold to be taken for a club its name did not find
PLAYED_AFTER = dt.timedelta(hours=2, minutes=30)         # a match is over, and due in the match data, this long after kick-off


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


def _longer_form(one, other):
    """True when one name is the other plus more words at the end: "Cristian Cásseres Jr." for "Cristian Cásseres"."""
    short, long = sorted((norm_text(one).split(), norm_text(other).split()), key=len)
    return 2 <= len(short) < len(long) and long[:len(short)] == short


def find_player(name, squad, own_club=False):
    """The one player in `squad` this line-up name can mean, else None.

    Inside the player's own club (`own_club`) a longer form of the same name is also taken, when it fits one
    club-mate only. A single name is never stretched."""
    found = best_name_match(name, list(squad.values()), minimum_score=82)
    hits = [pid for pid, saved in squad.items() if found and saved == found]
    if not found and own_club:
        hits = [pid for pid, saved in squad.items() if _longer_form(name, saved)]
    return hits[0] if len(hits) == 1 else None


def club_by_eleven(names, squads, taken=None):
    """The one club whose squad holds most of this eleven, for a club name our match data spells unlike the line-up file."""
    found = sorted(((sum(find_player(name, squad) is not None for name in names), tid) for tid, squad in squads.items() if tid != taken), reverse=True)
    if found and found[0][0] >= ELEVEN_FITS and (len(found) == 1 or found[1][0] < ELEVEN_FITS):
        return found[0][1]
    return None


def pitch_shape(starters, formation):
    """(formation, starters with line_index and slot_index) for an eleven from the match data, else None.

    Position codes rise from goal to attack (11 keeper, 3x back line, 5x wing-back, 6x to 8x midfield, 10x attack),
    and their last digit runs from the right flank (2) to the left (8). Players are taken in code order and cut into
    the reported lines, so wing-backs join a back five; the left flank comes first in each line. Without a reported
    formation the lines are read from the codes' bands."""
    if len(starters) != 11 or any(not isinstance(p.get("pos"), int) for p in starters):
        return None
    keeper = [p for p in starters if p["pos"] < 20]
    field = sorted((p for p in starters if p["pos"] >= 20), key=lambda p: p["pos"])
    if len(keeper) != 1:
        return None
    band = lambda pos: 10 if pos >= 100 else pos // 10
    try:
        counts = [int(n) for n in str(formation or "").split("-") if n.strip()]
    except ValueError:
        counts = []
    if not counts:
        counts = [sum(1 for p in field if band(p["pos"]) == b) for b in sorted({band(p["pos"]) for p in field})]
    if len(counts) < 2 or sum(counts) != 10 or min(counts) < 1:
        return None
    placed, start = [dict(keeper[0], line_index=-1, slot_index=0)], 0
    for line, size in enumerate(counts):
        group = sorted(field[start:start + size], key=lambda p: (-(p["pos"] % 10), p["pos"]))
        placed += [dict(p, line_index=line, slot_index=slot) for slot, p in enumerate(group)]
        start += size
    return "-".join(map(str, counts)), placed


def project(fixtures, matches):
    """[(fixture, {side: source})] for [(league, fixture)]: a side whose line-up is not out takes the eleven its club
    started in its last league match before the fixture, goalkeeper first. A published side is never replaced."""
    out = []
    for league, fixture in fixtures:
        missing = [side for side in ("home", "away") if len(fixture.get(side + "_players") or []) != 11]
        own = [m for m in matches if m.get("league") == league and m["date"] < str(fixture.get("match_date"))[:10]]
        names = {m[side]["tid"]: m[side]["name"] for m in own for side in ("home", "away")}
        filled, sources = dict(fixture), {}
        for side in missing:
            tid = LINES.team_id(fixture.get(side + "_team", ""), names)
            last = max((m for m in own if tid in (m["home"]["tid"], m["away"]["tid"])), key=lambda m: (m["date"], m["id"]), default=None)
            if not tid or not last:
                continue
            eleven = last["home" if last["home"]["tid"] == tid else "away"]["starters"]
            eleven = sorted(eleven, key=lambda p: p["role"] != "GK")
            if len(eleven) != 11:
                continue
            filled[side + "_players"] = [p["name"] for p in eleven]
            team = last["home" if last["home"]["tid"] == tid else "away"]
            shape = pitch_shape(eleven, team.get("formation"))
            spots = {p["name"]: p for p in shape[1]} if shape else {}
            filled[side + "_starters"] = [dict(name=p["name"], role_group=LINE_OF.get(p["role"], "MID"), position_id=p.get("pos"),
                                               line_index=spots.get(p["name"], {}).get("line_index"),
                                               slot_index=spots.get(p["name"], {}).get("slot_index")) for p in eleven]
            filled[side + "_formation"] = shape[0] if shape else ""
            sources[side] = "last_league_eleven"
        if not sources:
            out.append((fixture, {}))
            continue
        if len(sources) == len(missing):
            filled["lineup_type"] = fixture.get("lineup_type") if len(missing) < 2 and fixture.get("lineup_type") != "pending" else "predicted"
        out.append((filled, sources))
    return out


def projection_entry(fixture, sources):
    """What the board needs to show a projected eleven: the fixture, both sides' names and lines, and where they came from."""
    keys = ("match_date", "kickoff_utc", "home_team", "away_team", "lineup_type", "home_players", "away_players", "home_starters", "away_starters",
            "home_formation", "away_formation")
    return dict({key: fixture.get(key) for key in keys}, lineup_source=sources)


def last_played(rows, names_by_league, now):
    """{(league, club id): the date of the club's last finished league match} from the scans' saved price rows.

    Those rows list every league fixture with its kick-off, whether or not our match data has it yet. A fixture
    moved to another day is read from its latest listing."""
    listed = {}
    for row in rows:
        league = LINES.COMPETITIONS.get(row.get("competition"))
        captured, kickoff = LINES._moment(row.get("captured_at")), LINES._moment(row.get("kickoff_at"))
        if not league or not captured or not kickoff:
            continue
        key = (league, row.get("event_id") or (row.get("home_team"), row.get("away_team"), str(row.get("match_date"))[:10]))
        if key not in listed or captured > listed[key][0]:
            listed[key] = (captured, kickoff, row.get("home_team"), row.get("away_team"))
    out, ids = {}, {}
    for (league, _), (_, kickoff, home, away) in listed.items():
        if kickoff + PLAYED_AFTER > now:
            continue
        day = kickoff.date().isoformat()
        for name in (home, away):
            if (league, name) not in ids:
                ids[(league, name)] = LINES.team_id(name or "", names_by_league.get(league, {}))
            tid = ids[(league, name)]
            if tid and day > out.get((league, tid), ""):
                out[(league, tid)] = day
    return out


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
    if not own:
        return None, "no_league_history"
    names = {match[side]["tid"]: match[side]["name"] for match in own for side in ("home", "away")}
    home, away = LINES.team_id(fixture.get("home_team", ""), names), LINES.team_id(fixture.get("away_team", ""), names)
    clubs = squads(matches)
    if not home or not away:
        # The name fits no club in our match data: the eleven itself says which club of the league it is.
        league_squads = {tid: clubs.get(tid, {}) for tid in names}
        home = home or club_by_eleven(fixture["home_players"], league_squads, away)
        away = away or club_by_eleven(fixture["away_players"], league_squads, home)
    if not home or not away or home == away:
        return None, "club_not_recognised"
    goals = lines.get((league, home, away))
    if not goals:
        return None, "no_match_odds_yet"
    day = dt.date.fromisoformat(str(fixture["match_date"])[:10]).toordinal()
    roles = usual_roles(matches, day)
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
            pid = (listed_as if listed_as in everyone else None) or find_player(name, clubs.get(tid, {}), own_club=True) or find_player(name, everyone)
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
    verdict = fixture.get("lineup_verdict")
    if verdict is None:
        verdict = CHECK.compare(fixture, sheet or None)
    return dict(id=match_id, league=league, date=str(fixture["match_date"])[:10], future=True, lines=(goals[0], goals[1]),
                home=sides["home"], away=sides["away"], pens=[], goalmin=[], lineup_check=verdict), ""


def _latest_club_match(through, scheduled):
    """What the page compares with the data's own last date: the club's last played match, or None when unknown.

    The two sources can date one match a day apart, and a club never plays twice in two days, so a listed match
    no more than a day after the data's last one is that same match."""
    if not through or not scheduled:
        return None
    gap = dt.date.fromisoformat(scheduled).toordinal() - dt.date.fromisoformat(through).toordinal()
    return through if gap <= 1 else scheduled


def _rows(fixture, upcoming, priced, matches, now, last_played=None):
    """The engine's prices for one fixture as board forecast rows."""
    history = _played(matches)
    through = {}                    # each club's own last match in the data, not the newest match anywhere
    for match in matches:
        for side in ("home", "away"):
            through[match[side]["tid"]] = max(through.get(match[side]["tid"], ""), match["date"])
    # The published board and its forecasts use the same line-up verdict.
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
            input_through=through.get(price["team"], ""), history_checked_at=stamp,
            latest_club_match=_latest_club_match(through.get(price["team"], ""), (last_played or {}).get((upcoming["league"], price["team"]))),
            allocation_status=status, trust_tier="T1", context_only_prior=False,
            lineup_fingerprint=BOARD.fingerprint(fixture), generated_at=stamp, model_version=MODEL_VERSION,
            role=price["role"], position_basis=basis.get(price["pid"], ""), team_expected_goals=round(price["G"], 3), goal_share=round(price["share"], 4),
            penalty_basis="club_taker_list" if price["pid"] in named else "penalty_record" if price.get("pen_rank") is not None else "",
            source_player_id=price["pid"] if known.get(price["pid"]) else None))
    return rows


def forecast_many(fixtures, matches, lines, now, takers=None, sheets=None, last_played=None):
    """[(league, fixture)] in; ({index: rows}, {index: why not}) out. One walk through the history prices them all.

    `takers` is {league: our penalty taker list} and `sheets` PitchAPI's team sheets; see `upcoming_match`.
    `last_played` is {(league, club id): date of the club's last finished league match}; see `last_played`."""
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
            out[index] = _rows(fixtures[index][1], upcoming, mine, earlier(fixtures[index][1]), now, last_played)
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


def club_names(matches):
    """{league: {club id: name}} over the match data."""
    return {league: {m[side]["tid"]: m[side]["name"] for m in matches if m.get("league") == league for side in ("home", "away")} for league in LEAGUES}


def saved_price_rows(root):
    """The scans' saved match result and goals price rows: every league fixture with its kick-off."""
    saved = []
    for name in ("football-1x2-odds-history.csv", "football-goals-odds-history.csv"):
        path = root / "data/football-form" / name
        if path.exists():
            saved += BOARD.csv.DictReader(path.open(encoding="utf-8-sig", newline=""))
    return saved


def match_lines(root, matches, now, fetch=LINES.fetch_csv, saved=None):
    """{(league, home id, away id): (home goals, away goals, source)}: the scans' own prices first, the public file behind."""
    names = club_names(matches)
    lines = {}
    try:
        cache = root / "data/football-form/shots-fable-line-names.json"
        learned = json.loads(cache.read_text("utf-8")) if cache.exists() else {}
        lines.update(LINES.upcoming_goals(fetch("fixtures.csv"), learned))
    except Exception:      # the public file being away must not stop the run
        pass
    lines.update(LINES.live_goals(saved_price_rows(root) if saved is None else saved, names, now))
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
    matches_in = lineup_fixtures(ROOT, now)
    scope = scope_ids()
    if scope is not None:
        matches_in = [(league, fixture) for league, fixture in fixtures_in_window(matches_in, now)
                      if fixture.get("fixture_id") in scope]
        if not matches_in:
            return
    pitch_payload = BOARD.read_json(ROOT / SHEETS_FILE)
    pitch_by_fixture = CHECK.sheets_by_fixture(pitch_payload)
    feed_by_fixture = CHECK.sheets_by_fixture(BOARD.read_json(ROOT / CHECK.FEED_SHEETS_FILE))
    hub_by_fixture = CHECK.sheets_by_fixture(BOARD.read_json(ROOT / CHECK.STATSHUB_SHEETS_FILE))
    identities = CHECK.load_identities(ROOT)
    for idx, (league, fixture) in enumerate(matches_in):
        pitch_sheet = CHECK.sheet_for(pitch_by_fixture, league, fixture)
        verdict, _, alternate = CHECK.consensus(
            fixture, pitch_sheet, CHECK.sheet_for(feed_by_fixture, league, fixture),
            CHECK.sheet_for(hub_by_fixture, league, fixture), identities=identities)
        selected = CHECK.apply_alternate(fixture, alternate) if alternate else fixture
        matches_in[idx] = (league, dict(selected, lineup_verdict=verdict))
    projected = project(matches_in, matches)
    fixtures = [(league, filled) for (league, _), (filled, _) in zip(matches_in, projected)]
    sheets = by_clubs(pitch_payload)
    saved = saved_price_rows(ROOT)
    rows, skipped = forecast_many(fixtures, matches, match_lines(ROOT, matches, now, saved=saved), now, taker_lists(ROOT), sheets,
                                  last_played(saved, club_names(matches), now))
    by_league, unpriced, projections = defaultdict(list), defaultdict(list), defaultdict(list)
    for (league, _), (filled, sources) in zip(matches_in, projected):
        if sources:
            projections[league].append(projection_entry(filled, sources))
    for index, (league, fixture) in enumerate(fixtures):
        label = f"{league}: {fixture.get('home_team')} v {fixture.get('away_team')}"
        if index in rows:
            by_league[league] += rows[index]
            limited = sum(row["limited_data"] for row in rows[index])
            placed = sum(row["position_basis"] == "team_sheet" for row in rows[index])
            print(f"{label}: {len(rows[index])} priced, {placed} with the team sheet's position, {limited} on limited history")
        else:
            print(f"{label}: not priced ({skipped[index]})")
            unpriced[league].append(dict(match_date=str(fixture.get("match_date"))[:10], home_team=fixture.get("home_team"),
                                         away_team=fixture.get("away_team"), reason=skipped[index]))
    priced = [row for league_rows in by_league.values() for row in league_rows]
    print("New model totals: " + json.dumps(dict(
        fixtures=len(fixtures), fixtures_priced=len(rows), not_priced=dict(Counter(skipped.values())), players_priced=len(priced), fixtures_on_a_projected_eleven=sum(len(v) for v in projections.values()),
        players_without_history=sum(row["rate_basis"] == "role_baseline" for row in priced),
        players_on_limited_history=sum(row["limited_data"] for row in priced),
        players_whose_club_data_is_behind=sum(bool(row["latest_club_match"]) and row["latest_club_match"] > row["input_through"] for row in priced),
        players_whose_last_match_is_unknown=sum(row["latest_club_match"] is None for row in priced)), sort_keys=True))
    if args.dry_run:
        return
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    scoped_keys = defaultdict(set)
    for league, fixture in matches_in:
        scoped_keys[league].add(BOARD.fixture_key(fixture))
    for league in LEAGUES:
        if scope is not None and not scoped_keys[league]:
            continue
        path = preview_path(ROOT, league)
        previous = BOARD.read_json(path)
        fresh = {BOARD.fixture_key(row) for row in by_league[league]}
        # Prices made before a kick-off stay as they were once the match has started.
        kept = [row for row in previous.get("players", []) if BOARD.fixture_key(row) not in fresh
                and row["match_date"] >= (now - dt.timedelta(days=3)).date().isoformat()]
        if scope is not None:
            for field, rows in (("unpriced", unpriced), ("projected", projections)):
                rows[league].extend(row for row in previous.get(field, [])
                                    if BOARD.fixture_key(row) not in scoped_keys[league])
        if by_league[league] or kept or unpriced[league] or projections[league] or path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            # `unpriced` tells the board why a fixture has no model price, so it never falls back to another model's.
            path.write_text(json.dumps(dict(generated_at=stamp, model_version=MODEL_VERSION, players=kept + by_league[league], unpriced=unpriced[league],
                                       projected=projections[league]),
                                       ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
