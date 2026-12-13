"""Bet365 anytime-scorer prices for the Fair Odds Lab board, read from MoviOdds during the day.

The overnight Bet365 capture (oddsdirect_scorer_prices.py) gives one Bet365 price per player each night. This
collector refreshes those prices from MoviOdds' per-match Bet365 board (group 45 "Goalscorers", side "Anytime")
and writes them into the same saved Bet365 file the board already reads, so the board needs no change.

Budget (MoviOdds free plan: 5,000 requests a month, 30 a minute, shared with keeper saves, shots and corners):
- only matches on the board in the next 3 days;
- each match twice a day, then every 2 hours in the last 12 hours before kickoff;
- one listing request only when a due match has no known MoviOdds ID yet;
- shared provider runner protects keepers, then T-50 and T-10, then routine reads.
- retain the per-run cap. Standalone runs also retain the local daily ceiling.

A price's time is MoviOdds' last poll of the market (group_status["45"].polled_at), not when we asked. A failed or
refused request changes nothing: the saved prices stay and the board falls back to them.

Bet365 player prop prices come back in the same per-match reads (shots, shots on target, fouls, tackles, keeper
saves and more), with Bet365's match markets (result, goals lines, shots lines, corners, cards). When MOVIODDS_PROP_SNAPSHOT_DIR is set, each read's player prop prices are also saved there, one
small gzip file per read, for our own prop models and their closing-price checks. That folder is the private
archive copy, never the public site. It costs no extra requests, and a snapshot that cannot be written never
touches the scorer prices.

    python scripts/moviodds_scorer_prices.py      # needs MOVIODDS_API_KEY; without it, does nothing
"""
from __future__ import annotations

import gzip
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fair_odds_board as BOARD
import oddsdirect_scorer_prices as OVERNIGHT

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "moviodds_bet365"
BOARD_QUOTES = OVERNIGHT.QUOTES_FILE
STATE_FILE = "data/goalscorer/moviodds-scorer-state.json"
GROUP, SIDE = "45", "Anytime"
DAILY_CAP, RUN_CAP = 110, 12
WINDOW = timedelta(days=3)
FAR_EVERY, NEAR_EVERY, NEAR = timedelta(hours=12), timedelta(hours=2), timedelta(hours=12)
SLACK = timedelta(minutes=5)   # the hourly job does not start on the exact minute
PROP_GROUPS = {"45": "Goalscorers", "50921": "Shots", "50538": "Shots On Target", "177727": "Headed Shots on Target",
               "177759": "Fouls Committed", "177868": "To Be Fouled", "50922": "Tackles", "177703": "Goalkeeper Saves",
               "177704": "Score or Assist", "177882": "Score or Assist", "50530": "Team Shots on Target"}
# Bet365 match markets from the same reads, for the prop models' match context: result and handicap (who has the
# ball), goals lines (team expected goals), match and team shots lines, corners; plus any cards or bookings market.
MATCH_GROUPS = {"40": "Full Time Result", "981": "Goals Over/Under", "10202": "Alternative Total Goals",
                "10127": "Team Total Goals", "10150": "Both Teams To Score", "938": "Asian Handicap",
                "50138": "Alternative Asian Handicap", "50528": "Match Shots", "50527": "Match Shots on Target",
                "50532": "Team Shots", "760": "Corners", "50441": "Total Corners"}
CARD_WORDS = ("card", "booking")
PROP_FIELDS = ["group_id", "side", "line", "team", "handicap", "label", "odds", "price_ts", "sel_id", "suspended"]
OUR_LEAGUES = {"england-premier-league": "epl", "italy-serie-a": "serie-a", "spain-la-liga": "la-liga",
               "germany-bundesliga": "bundesliga", "france-ligue-1": "ligue-1"}


def instant(value):
    """UTC time from MoviOdds' stamps, which can carry nanoseconds."""
    text = str(value or "").replace("Z", "+00:00")
    if "." in text:
        head, tail = text.split(".", 1)
        n = len(tail) - len(tail.lstrip("0123456789"))
        text = head + "." + tail[:min(n, 6)] + tail[n:]
    return BOARD.instant(text)


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def due(kickoff, last, now):
    """Is a fresh read of this match due now?"""
    if not kickoff or kickoff <= now or kickoff - now > WINDOW:
        return False
    every = NEAR_EVERY if kickoff - now <= NEAR else FAR_EVERY
    return last is None or now - last >= every - SLACK


def anytime_rows(data, match, fixture, now, expected_fixture=None):
    """Board quote rows from one MoviOdds per-match response; [] when anything about the response is off."""
    if not isinstance(data, dict) or data.get("site") != "com":
        return []
    if expected_fixture is not None and str(data.get("fixture")) != str(expected_fixture):
        return []
    polled = instant(((data.get("group_status") or {}).get(GROUP) or {}).get("polled_at"))
    kickoff = BOARD.instant(fixture.get("kickoff_utc"))
    if not polled or not kickoff or polled > now + timedelta(minutes=1) or polled >= kickoff:
        return []
    club = {"home": fixture.get("home_team") or "", "away": fixture.get("away_team") or ""}
    rows = []
    for q in data.get("quotes") or []:
        if not isinstance(q, dict) or str(q.get("group_id")) != GROUP or q.get("side") != SIDE or q.get("suspended"):
            continue
        if expected_fixture is not None and str(q.get("fixture_id")) != str(expected_fixture):
            continue
        name, odds = str(q.get("line") or "").strip(), q.get("odds_dec")
        if not name or isinstance(odds, bool) or not isinstance(odds, (int, float)) or not odds > 1:
            continue
        team = q.get("n2")
        side = ("home" if OVERNIGHT.same_club(club["home"], team) or OVERNIGHT.same_club(match.get("home"), team) else
                "away" if OVERNIGHT.same_club(club["away"], team) or OVERNIGHT.same_club(match.get("away"), team) else "")
        rows.append(dict(match_date=str(fixture.get("match_date"))[:10], home_team=club["home"], away_team=club["away"],
                         player_team=club.get(side, ""), player_name=name, canonical_player_name="", bookmaker="Bet365",
                         odds_decimal=float(odds), captured_at=stamp(polled), kickoff_at=fixture.get("kickoff_utc") or "",
                         source=SOURCE, market="anytime_goalscorer"))
    return rows


def prop_snapshot(data, league, fixture, now, expected_fixture=None):
    """The player prop prices in one per-match read, with each market's poll time; None when the read is off."""
    if not isinstance(data, dict) or data.get("site") != "com":
        return None
    if expected_fixture is not None and str(data.get("fixture")) != str(expected_fixture):
        return None
    status = data.get("group_status") or {}
    quotes, groups = [], {}
    for q in data.get("quotes") or []:
        gid = str(q.get("group_id")) if isinstance(q, dict) else ""
        name = str(q.get("group_name") or "") if isinstance(q, dict) else ""
        wanted = gid in PROP_GROUPS or gid in MATCH_GROUPS or any(w in name.lower() for w in CARD_WORDS)
        if not wanted or (expected_fixture is not None and str(q.get("fixture_id")) != str(expected_fixture)):
            continue
        odds = q.get("odds_dec")
        if isinstance(odds, bool) or not isinstance(odds, (int, float)) or not odds > 1:
            continue
        quotes.append([gid, q.get("side"), q.get("line"), q.get("n2"), q.get("handicap"), q.get("label"), float(odds),
                       q.get("ts"), q.get("sel_id"), bool(q.get("suspended"))])
        if gid not in groups:
            polled = instant((status.get(gid) or {}).get("polled_at"))
            groups[gid] = dict(name=name or PROP_GROUPS.get(gid) or MATCH_GROUPS.get(gid, ""), polled_at=stamp(polled) if polled else None,
                               stale=bool((status.get(gid) or {}).get("stale")))
    return dict(schemaVersion=1, bookmaker="Bet365", source="moviodds", read_at=stamp(now), server_time=data.get("server_time"),
                fixture_id=str(data.get("fixture")), league=league, match_date=str(fixture.get("match_date"))[:10],
                kickoff_utc=fixture.get("kickoff_utc") or "", home_team=fixture.get("home_team") or "",
                away_team=fixture.get("away_team") or "", groups=groups, fields=PROP_FIELDS, quotes=quotes)


def save_snapshot(snap, folder):
    when = snap["read_at"]
    path = Path(folder) / when[:10] / f"{snap['league']}-{snap['fixture_id']}-{when[11:19].replace(':', '')}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(snap, handle, ensure_ascii=False, separators=(",", ":"))
    return path


def merge(rows, root, now):
    """Keep one latest Bet365 price per player; never replace a newer price with an older one."""
    target = root / BOARD_QUOTES
    key = lambda q: tuple(BOARD.norm(q.get(k)) for k in ("bookmaker", "match_date", "home_team", "away_team", "player_team", "player_name"))
    oldest = (now - timedelta(days=1)).date().isoformat()
    saved = {key(q): q for q in BOARD.read_json(target, {}).get("quotes", []) if isinstance(q, dict) and str(q.get("match_date") or "") >= oldest}
    for row in rows:
        old = BOARD.instant((saved.get(key(row)) or {}).get("captured_at"))
        if not old or BOARD.instant(row["captured_at"]) >= old:
            saved[key(row)] = row
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(dict(schemaVersion=1, quotes=[saved[k] for k in sorted(saved)]), ensure_ascii=False,
                                 separators=(",", ":")) + "\n", encoding="utf-8")


def board_matches(root, now):
    """(league, line-up fixture, our key) for every board match kicking off in the next 3 days."""
    found = []
    for league in OUR_LEAGUES.values():
        for f in OVERNIGHT.lineup_fixtures(root, league):
            kickoff = BOARD.instant(f.get("kickoff_utc"))
            if kickoff and now < kickoff <= now + WINDOW:
                found.append((league, f, "|".join([league, str(f.get("match_date"))[:10], f.get("home_team") or "", f.get("away_team") or ""])))
    return sorted(found, key=lambda item: item[1].get("kickoff_utc") or "")


def live_fetch(path, params):
    from moviodds_prices import download_response
    return download_response("https://moviodds.com" + path, params, allow_main=path == "/odds")


def window(kickoff, now):
    minutes = (kickoff - now).total_seconds() / 60
    if 40 <= minutes <= 60:
        return "T-50"
    if 0 < minutes <= 20:
        return "T-10"
    return None


def collect(root=ROOT, now=None, fetch=None, key_present=None, props_dir=None, *,
            shared=None, windows_only=False):
    now = now or datetime.now(timezone.utc)
    fetch = fetch or live_fetch
    key_present = bool(os.environ.get("MOVIODDS_API_KEY")) if key_present is None else key_present
    props_dir = props_dir if props_dir is not None else (os.environ.get("MOVIODDS_PROP_SNAPSHOT_DIR") or None)
    receipt = dict(source=SOURCE, requests=0, matches_read=0, prices=0, left_out={}, prop_snapshots=0, prop_quotes=0)
    if not key_present:
        return dict(receipt, status="NO_KEY")
    state_path = root / STATE_FILE
    state = BOARD.read_json(state_path, {}) or {}
    matches = state.setdefault("matches", {})
    day = state.setdefault("day", {})
    if day.get("date") != now.date().isoformat():
        day.update(date=now.date().isoformat(), requests=0)
    board = board_matches(root, now)
    for k in [k for k in matches if k not in {b[2] for b in board}]:
        del matches[k]                       # finished or no longer on the board
    live, routine = [], []
    for league, fixture, key in board:
        kickoff = BOARD.instant(fixture["kickoff_utc"])
        last = instant((matches.get(key) or {}).get("last_request"))
        label = window(kickoff, now)
        if label:
            if not last or window(kickoff, last) != label:
                live.append((league, fixture, key, kickoff))
        elif not windows_only and due(kickoff, last, now):
            routine.append((league, fixture, key, None))
    pending = live + routine
    receipt["window_matches_due"] = len(live)
    if not pending:
        return dict(receipt, status="NOTHING_DUE")
    # Only the runner's injected callback can replace the standalone ceiling.
    budget = RUN_CAP if shared else min(RUN_CAP, DAILY_CAP - int(day.get("requests") or 0))
    if budget <= 0:
        return dict(receipt, status="DAILY_CAP_REACHED")
    rows, status = [], "OK"

    def read(kickoff, path, params):
        try:
            response = shared(kickoff, fetch, path, params) if shared else fetch(path, params)
        except Exception as error:
            if not getattr(error, "deferred_by_budget", False):
                spend()
            raise
        spend()
        return response

    def spend():
        nonlocal budget
        budget -= 1
        receipt["requests"] += 1
        day["requests"] = int(day.get("requests") or 0) + 1

    try:
        listed = False
        for league, f, k, kickoff in pending:
            # Do not let an early-match listing consume the final live request.
            if not (matches.get(k) or {}).get("id") and not listed and budget > 1:
                listing = read(kickoff, "/odds", {"sport": "soccer", "site": "com"})
                listed = True
                from moviodds_prices import LEAGUES
                for m in (listing or {}).get("matches") or []:
                    listed_league = OUR_LEAGUES.get(LEAGUES.get(m.get("league"))) if isinstance(m, dict) else None
                    if not listed_league or m.get("in_play") is not False:
                        continue
                    ours = [b for b in board if b[0] == listed_league]
                    matched = OVERNIGHT.find_fixture(dict(kickoff=m.get("kickoff_utc"), home=m.get("home"), away=m.get("away")), [b[1] for b in ours])
                    for b in ours:
                        if b[1] is matched:
                            matches.setdefault(b[2], {}).update(id=str(m.get("id")), home=m.get("home"), away=m.get("away"))
            entry = matches.get(k) or {}
            if not entry.get("id"):
                receipt["left_out"]["not_found_on_moviodds"] = receipt["left_out"].get("not_found_on_moviodds", 0) + 1
                continue
            if budget <= 0:
                receipt["left_out"]["over_budget"] = receipt["left_out"].get("over_budget", 0) + 1
                continue
            try:
                data = read(kickoff, "/quotes", {"fi": entry["id"], "site": "com"})
            except Exception as error:
                if not getattr(error, "already_attempted", False):
                    raise
                skipped = receipt["left_out"]
                skipped["already_attempted"] = skipped.get("already_attempted", 0) + 1
                continue
            entry["last_request"] = stamp(now)
            found = anytime_rows(data, dict(home=entry.get("home"), away=entry.get("away")), f, now, expected_fixture=entry["id"])
            receipt["matches_read"] += 1
            if not found:
                receipt["left_out"]["no_usable_scorer_prices"] = receipt["left_out"].get("no_usable_scorer_prices", 0) + 1
            rows += found
            if props_dir:
                try:
                    snap = prop_snapshot(data, league, f, now, expected_fixture=entry["id"])
                    if snap and snap["quotes"]:
                        save_snapshot(snap, props_dir)
                        receipt["prop_snapshots"] += 1
                        receipt["prop_quotes"] += len(snap["quotes"])
                except Exception as error:   # the private copy is extra: it never stops the scorer prices
                    receipt["prop_snapshot_error"] = type(error).__name__
    except Exception as error:   # a refused or failed request must never touch the saved prices
        if getattr(error, "deferred_by_budget", False):
            status = "DEFERRED"
            receipt["left_out"]["shared_reserve"] = len(pending) - receipt["matches_read"]
        else:
            status = "ERROR"
            detail = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
            receipt["error"] = getattr(error, "reason", None) or detail[:160]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    if rows and not windows_only:
        merge(rows, root, now)
    return dict(receipt, prices=len(rows), status=status)


def warning_for(receipt):
    """A GitHub warning line for a run that needs a person (the ops alerts send these to Telegram), else None."""
    status = receipt.get("status")
    if status == "ERROR":
        return f"::warning::MoviOdds refused or failed this run ({receipt.get('error') or 'unknown'}); Bet365 scorer odds not refreshed."
    if status == "DAILY_CAP_REACHED":
        return "::warning::MoviOdds daily cap reached; Bet365 scorer odds wait until tomorrow."
    if status == "NO_KEY":
        return "::warning::There is no MoviOdds key in this job; Bet365 scorer odds not refreshed."
    if receipt.get("prop_snapshot_error"):
        return f"::warning::Bet365 prop odds from MoviOdds were not saved this run ({receipt['prop_snapshot_error']})."
    return None


def main():
    shared = globals().get("moviodds_request")
    if "--windows-only" in sys.argv and not shared:
        raise SystemExit("Live window capture requires the shared provider runner")
    windows_only = "--windows-only" in sys.argv
    receipt = collect(shared=shared, windows_only=windows_only)
    print("Bet365 scorer prices (MoviOdds): " + json.dumps(receipt, sort_keys=True))
    if warning_for(receipt):
        print(warning_for(receipt))
        if windows_only:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
