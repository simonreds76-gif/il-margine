"""Bet365 anytime scorer prices for the Fair Odds Lab board, from the small file the Bet365 price capture job saves.

The capture job reads Bet365's whole price list for a match into the private copy and keeps, in one small file,
only the latest anytime goalscorer price of each player of each coming top-five-league match. This module makes
no request: it reads that file and adds each price to the board's saved Bet365 quotes
(data/goalscorer/bet365-latest-quotes.json) under the line-up file's own fixture and club names, so the board
matches it to a starter with the same name matching it uses for every other bookmaker. Only the latest price of
a player is kept; nothing is added for a match that is not in the line-up files.

    python scripts/oddsdirect_scorer_prices.py --file <scorers.json>

Prints totals only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fair_odds_board as BOARD
import shots_fable as NAMES
from shots_fable_identity_shadow import COUNTRIES, load_run_map

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "oddsdirect_bet365"
QUOTES_FILE = "data/goalscorer/bet365-latest-quotes.json"
LEAGUES = {"England Premier League": "epl", "Italy Serie A": "serie-a", "Spain La Liga": "la-liga",
           "Germany Bundesliga I": "bundesliga", "France Ligue 1": "ligue-1"}


def same_club(ours, theirs):
    return bool(ours and theirs) and (NAMES.alike(ours, theirs) or NAMES.club_key(ours) == NAMES.club_key(theirs))


class ClubComparison:
    def __init__(self, identity):
        self.identity = identity
        self.scopes = {}
        self.names = {}
        self.counts = Counter()
        for name, league in NAMES.COMPETITIONS.items():
            country = COUNTRIES[league]
            match = identity.lookup_public({"kind": "leagues", "name": name, "country": country})
            if match:
                self.scopes[league] = {"kind": "clubs", "league": match["id"], "country": country}

    def resolve(self, league, name):
        key = league, name
        if key not in self.names:
            scope = self.scopes.get(league)
            match = self.identity.lookup_public(dict(scope, name=name)) if scope else None
            self.names[key] = match["id"] if match else None
            if not match:
                print("legacy-fallback: " + " ".join(name.split()))
        return self.names[key]

    def __call__(self, league, ours, theirs):
        if not all(isinstance(name, str) and name.strip() for name in (ours, theirs)):
            return False
        first, second = self.resolve(league, ours), self.resolve(league, theirs)
        if first and second:
            self.counts["confirmed"] += 1
            return first == second
        self.counts["legacy_fallback"] += 1
        return same_club(ours, theirs)


def lineup_fixtures(root, league):
    prefix = "" if league == "serie-a" else league + "-"
    return BOARD.read_json(root / "data/goalscorer" / f"{prefix}confirmed-lineups.json", {}).get("fixtures", [])


def find_fixture(entry, fixtures, *, compare=same_club):
    """The one line-up fixture this Bet365 match is, else None: both clubs at the same kick-off or on the same
    day, or the only fixture at that kick-off with one club in the same place."""
    kickoff = BOARD.instant(entry.get("kickoff"))
    both = lambda f: compare(f.get("home_team"), entry.get("home")) and compare(f.get("away_team"), entry.get("away"))
    at_time = [f for f in fixtures if kickoff and BOARD.instant(f.get("kickoff_utc")) == kickoff]
    for found in ([f for f in at_time if both(f)],
                  [f for f in fixtures if str(f.get("match_date"))[:10] == str(entry.get("kickoff"))[:10] and both(f)],
                  [f for f in at_time if compare(f.get("home_team"), entry.get("home")) or compare(f.get("away_team"), entry.get("away"))]):
        if len(found) == 1:
            return found[0]
    return None


def quotes(data, root, now, *, club_matcher=None):
    """(quote rows for the board, {why a match was left out: how many}, matches used)."""
    rows, left_out, used = [], Counter(), 0
    for entry in (data or {}).get("fixtures") or []:
        if not isinstance(entry, dict):
            continue
        league = LEAGUES.get(entry.get("competition"))
        kickoff, read = BOARD.instant(entry.get("kickoff")), BOARD.instant(entry.get("captured_at"))
        if not league:
            left_out["competition_not_on_the_board"] += 1
            continue
        if not kickoff or kickoff <= now:
            left_out["already_kicked_off"] += 1
            continue
        if not read or read > now or read >= kickoff:
            left_out["not_a_pre_match_read"] += 1
            continue
        fixtures = lineup_fixtures(root, league)
        if club_matcher is None:
            fixture = find_fixture(entry, fixtures)
        else:
            fixture = find_fixture(entry, fixtures, compare=lambda a, b: club_matcher(league, a, b))
        if not fixture:
            left_out["fixture_not_in_line_up_files"] += 1
            continue
        club = {"home": fixture.get("home_team") or "", "away": fixture.get("away_team") or ""}
        before = len(rows)
        for player in entry.get("players") or []:
            name = str(player.get("name") or "").strip() if isinstance(player, dict) else ""
            odds = player.get("odds") if name else None
            if not name or isinstance(odds, bool) or not isinstance(odds, (int, float)) or not odds > 1:
                continue
            rows.append(dict(match_date=str(fixture.get("match_date"))[:10], home_team=club["home"], away_team=club["away"],
                             player_team=club.get(player.get("team"), ""), player_name=name, canonical_player_name="", bookmaker="Bet365",
                             odds_decimal=odds, captured_at=entry["captured_at"], kickoff_at=fixture.get("kickoff_utc") or "",
                             source=SOURCE, market="anytime_goalscorer"))
        used += len(rows) > before
    return rows, left_out, used


def add_prices(path, root=ROOT, now=None, *, club_matcher=None):
    """Add the file's prices to the saved Bet365 quotes. Returns a receipt of totals; never raises on a bad file."""
    now = now or datetime.now(timezone.utc)
    receipt = dict(source=SOURCE, fixtures_in_file=0, fixtures_matched=0, prices=0, left_out={})
    if not Path(path).is_file():
        return dict(receipt, status="NO_FILE")
    try:
        data = json.loads(Path(path).read_text("utf-8"))
        rows, left_out, used = quotes(data, root, now, club_matcher=club_matcher)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return dict(receipt, status="FILE_UNREADABLE")
    receipt.update(fixtures_in_file=len(data.get("fixtures") or []), fixtures_matched=used, prices=len(rows), left_out=dict(left_out))
    if not rows:
        return dict(receipt, status="NO_PRICES")
    target = root / QUOTES_FILE
    key = lambda q: tuple(BOARD.norm(q.get(k)) for k in ("bookmaker", "match_date", "home_team", "away_team", "player_team", "player_name"))
    # Latest prices only, never a history: a match played more than a day ago leaves the file.
    oldest = (now - timedelta(days=1)).date().isoformat()
    saved = {key(q): q for q in BOARD.read_json(target, {}).get("quotes", []) if isinstance(q, dict) and str(q.get("match_date") or "") >= oldest}
    for row in rows:
        old = BOARD.instant((saved.get(key(row)) or {}).get("captured_at"))
        if not old or BOARD.instant(row["captured_at"]) >= old:
            saved[key(row)] = row
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(dict(schemaVersion=1, quotes=[saved[k] for k in sorted(saved)]), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return dict(receipt, status="OK")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", type=Path, required=True, help="the scorers file saved by the Bet365 price capture")
    parser.add_argument("--club-map", type=Path, help="local private club snapshot")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    configured = os.environ.get("FOOTBALL_CLUB_MAP_FILE")
    snapshot = args.club_map or (Path(configured) if configured else None)
    club_matcher = None
    if snapshot is not None:
        identity, problem = load_run_map(snapshot, now)
        if identity is None:
            print(f"::warning::Scorer club snapshot {problem}. Using the legacy matcher for this run.")
        else:
            club_matcher = ClubComparison(identity)
    receipt = add_prices(args.file, now=now, club_matcher=club_matcher)
    if club_matcher is not None:
        receipt["club_comparisons"] = dict(club_matcher.counts)
    print("Bet365 scorer prices: " + json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
