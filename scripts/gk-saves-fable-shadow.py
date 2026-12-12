#!/usr/bin/env python3
"""GK Saves Fable 5.2 paper tracker: register, follow and settle 1u selections on a goalkeeper's saves.

Runs beside GK Saves v1 and never touches it. Prices and the starting goalkeeper come from v1's saved price
board; the expected saves come from the frozen Fable model on the saved match event data. Bookmakers quote
overs only, so every offered line priced inside the set range is scored at the highest price among the
bookmakers on the board, and the best edge is taken: one selection per goalkeeper per match, future fixtures
only, fresh prices only. Void if the named goalkeeper does not start. Real stake is zero.
The only outside read is the public match-odds file, behind the scans' own saved match odds.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import gk_saves_fable as MODEL
from shots_fable_identity_shadow import RunMatcher
import shots_fable as SHOTS
from football_fixture_identity import archive_index
from goalkeeper_quote_integrity import current_quote_issue
from goalkeeper_signal_quotes import track_quotes
from goalkeeper_saves_live import normalize_person, person_match_score


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


# The Shots Fable tracker already reads the same event data and match odds; its helpers are reused, not copied.
SHOTS_TRACKER = module("gk_fable_shots_tracker", "team-shots-fable-shadow.py")
OPP, V, PUB, SETTLE, ROOT, key = (SHOTS_TRACKER.OPP, SHOTS_TRACKER.V, SHOTS_TRACKER.PUB, SHOTS_TRACKER.SETTLE, SHOTS_TRACKER.ROOT, SHOTS_TRACKER.key)
SAVES = ROOT / "data/goalkeeper-saves"
CONFIG = SAVES / "gk-saves-fable-config.json"
BOARD = SAVES / "gk-saves-v1-candidates.csv"            # v1's price board: read only
PRICE_HISTORY = SAVES / "gk-saves-odds-history.csv"     # every saved saves price: read only
LEDGER, CANDIDATES, STATUS = SAVES / "gk-saves-fable-shadow.csv", SAVES / "gk-saves-fable-candidates.csv", SAVES / "gk-saves-fable-status.json"
HISTORY = SHOTS_TRACKER.HISTORY
MATCH_ODDS, MATCH_GOALS = SHOTS_TRACKER.MATCH_ODDS, SHOTS_TRACKER.MATCH_GOALS
# This run's new selections wait here for the Telegram step; outside the repository so they are never committed.
UNCONFIRMED = SAVES / "bet365-unconfirmed-latest.json"   # shown in alerts, never priced or counted
UNCONFIRMED_MAX_AGE = dt.timedelta(hours=12)  # saved per-match reads can be up to 12 hours old
NEW_SIGNALS = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "gk-saves-fable-new-signals.json"
STARTER = {"confirmed_starter", "predicted_starter"}
# Notes v1 leaves on a board row about its own model inputs and thresholds; they say nothing about the price or the keeper.
V1_ONLY_NOTES = STARTER | {"history_lt_6", "effective_history_lt_6", "missing_registered_feature", "missing_three_way_market",
                           "edge_below_5pct", "edge_below_8pct", "missing_priced_edge"}
MIN_PRIOR_MATCHES = 6
TRUE_CLOSE_MINUTES = 120
SAME_READ_MINUTES = 5       # lines a bookmaker lists together are saved within moments of each other
OVERDUE_DAYS = 3
EXTRA_FIELDS = ("team_scope", "goalkeeper", "opponent", "venue", "event_id", "lineup_status", "contract_scope", "book_price_at_publication",
                "closing_odds", "closing_captured_at_utc", "close_lag_minutes", "true_close", "published_to_close_clv",
                "actual_saves", "started_goalkeeper", "settled_at")


def same_keeper(a, b) -> bool:
    """Two spellings of one goalkeeper: the saved matcher, or one name's surname inside the other name."""
    if person_match_score(a, b) > 0:
        return True
    left, right = normalize_person(a).split(), normalize_person(b).split()
    return bool(left and right) and (left[-1] in right or right[-1] in left)


# ---------- prices ----------
def fresh_board(rows, config, now):
    """Fresh over prices for a named starting goalkeeper in a registered league. Returns (quotes, reasons left out)."""
    wanted, left_out = [], Counter()
    read = lambda row: (str(row.get("event_id") or ""), (row.get("bookmaker") or "").strip())
    latest_read = {}    # each bookmaker's newest read of each match, over the whole board
    for row in rows:
        captured = PUB.parse_dt(row.get("captured_at"))
        if captured and (read(row) not in latest_read or captured > latest_read[read(row)]):
            latest_read[read(row)] = captured
    for row in rows:
        if str(row.get("side") or "over").strip().lower() != "over":
            continue
        if row.get("league") not in config["allowed_leagues"]:
            left_out["league_not_registered"] += 1
        elif row.get("lineup_status") not in STARTER or not (row.get("goalkeeper") or "").strip() or row.get("venue") not in ("home", "away"):
            left_out["starter_not_identified"] += 1
        elif {note for note in str(row.get("blockers") or "").split("|") if note} - V1_ONLY_NOTES or current_quote_issue(row):
            # includes a price v1 keeps on its board but will not bet (an unverified Bet365 saves line)
            left_out["held_on_price_board"] += 1
        else:
            wanted.append(row)
    fresh, rejected = OPP.fresh_prices(wanted, config, now)
    left_out.update(rejected)
    quotes = []
    for row in fresh:
        line, odds = PUB.pf(row.get("line")), PUB.pf(row.get("odds_decimal"))
        if line is None or not odds or odds <= 1:
            left_out["unreadable_price"] += 1
            continue
        # The board keeps a line's last row after the bookmaker drops it: only that bookmaker's newest read of the match counts.
        if (latest_read[read(row)] - PUB.parse_dt(row["captured_at"])).total_seconds() > SAME_READ_MINUTES * 60:
            left_out["line_no_longer_offered"] += 1
            continue
        quotes.append({"league_slug": row["league"], "home_team": row["home_team"].strip(), "away_team": row["away_team"].strip(),
                       "kickoff": PUB.parse_dt(row["kickoff_at"]), "venue": row["venue"], "goalkeeper": row["goalkeeper"].strip(),
                       "team": (row.get("team") or "").strip(), "opponent": (row.get("opponent") or "").strip(),
                       "bookmaker": (row.get("bookmaker") or "").strip(), "line": line, "line_label": f"{line:g}", "odds": odds,
                       "captured_at_dt": PUB.parse_dt(row["captured_at"]), "source": "gk_saves_price_board", "event_id": str(row.get("event_id") or ""),
                       "lineup_status": row["lineup_status"], "contract_scope": row.get("contract_scope") or ""})
    return quotes, left_out


def score(quotes, forms, goals, config, *, team_matcher=None):
    """Every offered line inside the price range, at its highest price, priced by the frozen model. Returns (candidate rows, reasons skipped)."""
    candidates, skipped = [], Counter()
    params, limits = config["parameters"], config["other_lines"]
    keepers = defaultdict(list)     # (league, home id, away id, day, venue) -> quotes, one goalkeeper per group
    for quote in quotes:
        form = forms.get(quote["league_slug"])
        if form is None:
            skipped["league_not_registered"] += 1
            continue
        names = (quote["home_team"], quote["away_team"])
        if team_matcher is None:
            home, away = (SHOTS.team_id(name, form.names) for name in names)
        else:
            home, away = (team_matcher(quote["league_slug"], name) for name in names)
        if not home or not away or home == away:
            skipped["club_not_recognised"] += 1
            continue
        keepers[(quote["league_slug"], home, away, quote["kickoff"].date(), quote["venue"])].append(quote)
    for (league, home, away, day, venue), rows in sorted(keepers.items(), key=lambda item: (item[0][3], item[0][:3], item[0][4])):
        form = forms[league]
        names = defaultdict(list)   # spellings of one goalkeeper are read together; a second goalkeeper is priced apart
        for row in rows:
            known = next((name for name in names if same_keeper(name, row["goalkeeper"])), row["goalkeeper"])
            names[known].append(row)
        lines = goals.get((league, home, away))
        if not lines:
            skipped["no_match_odds_yet"] += len(names)
            continue
        keeper_team, shooters = (home, away) if venue == "home" else (away, home)
        if form.played(keeper_team) < MIN_PRIOR_MATCHES or form.played(shooters) < MIN_PRIOR_MATCHES:
            skipped["fewer_than_six_prior_matches"] += len(names)
            continue
        goals_keeper, goals_shooters = (lines[0], lines[1]) if venue == "home" else (lines[1], lines[0])
        mean = form.saves_mean(keeper_team, shooters, venue, day.toordinal(), goals_keeper, goals_shooters, params["beta"])
        if mean is None:
            skipped["league_level_not_ready"] += len(names)
            continue
        match_id = "|".join([day.isoformat(), league, key(form.names[home]), key(form.names[away])])
        for keeper, offers in names.items():
            best = {}
            for row in offers:
                if row["line"] not in best or (row["odds"], row["bookmaker"]) > (best[row["line"]]["odds"], best[row["line"]]["bookmaker"]):
                    best[row["line"]] = row
            scope = "|".join([match_id, key(form.names[keeper_team]), re.sub(r"\s+", "-", normalize_person(keeper))])
            for line, taken in sorted(best.items()):
                if abs(line % 1 - 0.5) > 1e-8:
                    skipped["unsupported_line"] += 1
                    continue
                if not limits["min_price"] <= taken["odds"] <= limits["max_price"]:
                    skipped["price_outside_range"] += 1
                    continue
                chance = MODEL.prob_over(line, mean, params["alpha"])
                edge = chance * taken["odds"] - 1
                # One display name per fixture, whatever spelling the best-priced bookmaker uses.
                source = dict(taken, home_team=rows[0]["home_team"], away_team=rows[0]["away_team"])
                row = V.candidate_row(model=config["model"], source=source, team=taken["team"], side="over", probability=chance, raw_probability=chance,
                                      market_probability=0.0, edge=edge, matchday=0, team_neff=form.played(keeper_team), opponent_neff=form.played(shooters),
                                      model_mean=mean, distribution_parameter=params["alpha"], status="eligible",
                                      blocked_reason="" if edge >= config["minimum_edge"] else "edge_below_5pct")
                row.update(model_input_version=config["model_version"], feature_asof=taken["captured_at_dt"].date().isoformat(),
                           stake_units=config["stake_units"], real_stake_units=config["real_stake_units"], match_id=match_id, team_scope=scope,
                           pick_id="|".join([config["model"], scope, "over", taken["line_label"]]), selection=f"{keeper} over {taken['line_label']}",
                           goalkeeper=keeper, opponent=taken["opponent"], venue=venue, event_id=taken["event_id"], lineup_status=taken["lineup_status"],
                           contract_scope=taken["contract_scope"],
                           # overs only: there is no two-way price, so the market's own chance is unknown
                           probability_reference_bookmaker="", probability_reference_captured_at_utc="", market_fair_probability="", model_market_gap="")
                candidates.append(row)
    return candidates, skipped


def _club_keys(row):
    """The fixture's lasting identities (a moved date is the same fixture) for this goalkeeper's club."""
    return {(*fixture, key(row.get("team"))) for fixture in archive_index(ROOT).keys(row)}


def register(existing, candidates, config, now):
    """Add at most one new selection per goalkeeper per match; what is already registered never changes."""
    if config["status"] != "ACTIVE_SHADOW" or not config.get("activated_at") or now < PUB.parse_dt(config["activated_at"]):
        return list(existing), []
    held = [(_club_keys(row), row.get("goalkeeper")) for row in existing]
    best = {}
    for row in candidates:
        if row["blocked_reason"] or PUB.parse_dt(row["kickoff_utc"]) <= now:
            continue
        clubs = _club_keys(row)
        if any(clubs & other and same_keeper(row["goalkeeper"], keeper) for other, keeper in held):
            continue
        if row["team_scope"] not in best or float(row["edge"]) > float(best[row["team_scope"]]["edge"]):
            best[row["team_scope"]] = row
    fresh = [dict(row, book_price_at_publication=row["book_odds"], result="pending") for row in sorted(best.values(), key=lambda row: (row["kickoff_utc"], row["pick_id"]))]
    V.stamp_publications(existing, fresh, now)
    return sorted([*existing, *fresh], key=lambda row: (row.get("kickoff_utc", ""), row.get("pick_id", ""))), fresh


# ---------- after registration ----------
def follow_closing(ledger, price_rows, now):
    """Once a match has started: the last pre-kick-off price for that goalkeeper on the same line at the bookmaker taken."""
    waiting = defaultdict(list)
    for row in ledger:
        kickoff = PUB.parse_dt(row.get("kickoff_utc"))
        if not row.get("closing_odds") and kickoff and kickoff <= now and row.get("event_id"):
            waiting[row["event_id"]].append([row, kickoff, None])
    if not waiting:
        return
    contract_side = lambda quote: next((side for side in ("home", "away") if f":team_goalkeeper_{side}:" in str(quote.get("source") or "")), None)
    quotes, named = defaultdict(list), defaultdict(set)
    for quote in price_rows:
        event = str(quote.get("event_id") or "")
        if event in waiting:
            quotes[event].append(quote)
            if not contract_side(quote):
                named[event].add(str(quote.get("player") or ""))
    for event, entries in waiting.items():
        for entry in entries:
            row, kickoff, _ = entry
            # A bookmaker naming the goalkeeper is followed by name: the saved matcher first; the looser surname
            # rule only when it points at one name in that match (the other keeper's first name can be this one's surname).
            names = {name for name in named[event] if person_match_score(name, row["goalkeeper"]) > 0}
            if not names:
                loose = {name for name in named[event] if same_keeper(name, row["goalkeeper"])}
                names = loose if len(loose) == 1 else set()
            for quote in quotes[event]:
                captured, line, odds = PUB.parse_dt(quote.get("captured_at")), PUB.pf(quote.get("line")), PUB.pf(quote.get("odds_decimal"))
                if (not captured or captured >= kickoff or line != float(row["line"]) or not odds or odds <= 1
                        or (quote.get("bookmaker") or "").strip() != row["bookmaker"] or str(quote.get("side") or "over").lower() != "over"):
                    continue
                # A bookmaker pricing "the home goalkeeper" is followed by side.
                side = contract_side(quote)
                if (side == row["venue"] if side else str(quote.get("player") or "") in names) and (entry[2] is None or captured > entry[2][0]):
                    entry[2] = (captured, odds)
    for entries in waiting.values():
        for row, kickoff, last in entries:
            if last is None:
                continue
            lag = (kickoff - last[0]).total_seconds() / 60
            row.update(closing_odds=round(last[1], 6), closing_captured_at_utc=PUB.fmt_dt(last[0]), close_lag_minutes=round(lag, 1),
                       true_close="true" if lag <= TRUE_CLOSE_MINUTES else "false",
                       published_to_close_clv=round(float(row["book_price_at_publication"]) / last[1] - 1, 6))


def settle(ledger, matches, forms, now):
    """Settle on the starting goalkeeper's own saves in the saved event data; void if the named goalkeeper did not start."""
    played = defaultdict(list)
    for league, rows in matches.items():
        for match in rows:
            played[(league, match["home"]["tid"], match["away"]["tid"])].append(match)
    done = 0
    for row in ledger:
        if SETTLE.is_settled(row) or row.get("result") == "void":
            continue
        row["result"] = "pending"
        form = forms.get(row.get("league"))
        kickoff = PUB.parse_dt(row.get("kickoff_utc"))
        if form is None or not kickoff or kickoff > now:
            continue
        home, away = SHOTS.team_id(row["home_team"], form.names), SHOTS.team_id(row["away_team"], form.names)
        near = [(kickoff.date() + dt.timedelta(days=offset)).isoformat() for offset in (0, 1, -1)]
        found = [match for match in played.get((row["league"], home, away), ()) if match["date"] in near]
        keeper = found[0][row["venue"]]["keeper"] if len(found) == 1 else None
        if not keeper or keeper.get("saves") is None:
            continue
        if same_keeper(row["goalkeeper"], keeper["name"]):
            outcome, profit = SETTLE.settle_market("over", float(row["line"]), float(keeper["saves"]), float(row["book_price_at_publication"]))
            row.update(actual_saves=int(keeper["saves"]), result=outcome, pnl_units=round(profit * float(row.get("stake_units") or 1), 3))
        else:
            row.update(result="void", pnl_units=0.0)
        row.update(started_goalkeeper=keeper["name"], settled_at=PUB.fmt_dt(now))
        done += SETTLE.is_settled(row)
    return done


def overdue(rows, now):
    """Selections still open some days after kick-off: usually a postponed match, which is never settled by itself."""
    late = lambda row: (PUB.parse_dt(row.get("kickoff_utc")) or now) + dt.timedelta(days=OVERDUE_DAYS) < now
    return sum(not SETTLE.is_settled(row) and row.get("result") != "void" and late(row) for row in rows)


def expected_goals(forms, matches, saved, now, *, team_matcher=None):
    """{(league, home id, away id): (home goals, away goals, source time)}: the scans' own prices first, the public file behind."""
    public, note = {}, ""
    try:
        public, _ = SHOTS_TRACKER.expected_goals_for_fixtures(forms, matches)
    except Exception as problem:  # the public file being away must not stop the run
        note = f" Public match-odds file unavailable ({type(problem).__name__})."
    live = SHOTS.live_goals(saved, {league: form.names for league, form in forms.items()}, now,
                            team_matcher=team_matcher)
    note += f" Match odds: {len(live)} fixtures from this scan's own prices, {len(set(public) - set(live))} from the public file."
    return {**public, **live}, note


# ---------- reporting ----------
def with_unconfirmed_bet365(rows, held, now):
    """Attach the latest Bet365 price for the same keeper and line from MoviOdds' per-match route.

    Shown only: it is not confirmed on bet365.com yet, so it never sets the price or the edge.
    """
    out = []
    for row in rows:
        best = None
        for quote in held:
            captured = PUB.parse_dt(quote.get("captured_at"))
            if (str(quote.get("event_id")) != str(row.get("event_id")) or str(quote.get("side") or "over") != "over"
                    or PUB.pf(quote.get("line")) != PUB.pf(row.get("line")) or not captured
                    or not dt.timedelta(0) <= now - captured <= UNCONFIRMED_MAX_AGE
                    or not same_keeper(row.get("goalkeeper") or "", quote.get("player") or "")):
                continue
            if best is None or captured > best[0]:
                best = (captured, PUB.pf(quote.get("odds_decimal")))
        out.append(dict(row, bet365_unconfirmed_odds=best[1], bet365_unconfirmed_at=best[0].isoformat())
                   if best and best[1] else dict(row))
    return out


def signal_text(row, name):
    kickoff = PUB.parse_dt(row["kickoff_utc"]).astimezone(ZoneInfo("Europe/London"))
    text = (f"{name} | {row['match']}\n{row['selection']} saves @ {float(row['book_odds']):.2f} ({row['bookmaker']})\n"
            f"Model {float(row['model_mean']):.1f} saves, fair {float(row['model_fair_odds']):.2f}, edge {float(row['edge']) * 100:+.1f}%\n"
            f"1u paper, kick-off {kickoff.day} {kickoff:%b %H:%M} UK time")
    if row.get("bet365_unconfirmed_odds"):
        read = PUB.parse_dt(row.get("bet365_unconfirmed_at"))
        when = f" (read {read.astimezone(ZoneInfo('Europe/London')):%H:%M} UK)" if read else ""
        text += (f"\nBet365 {float(row['bet365_unconfirmed_odds']):.2f}{when} on the MoviOdds feed, not confirmed: "
                 "check bet365.com before betting")
    return text


def notify():
    """Second step, after the ledger is safely committed: tell Telegram about this run's new selections."""
    if not NEW_SIGNALS.exists():
        print("GK Saves Fable: nothing new to send")
        return
    payload = json.loads(NEW_SIGNALS.read_text("utf-8"))
    for row in payload["rows"]:
        SHOTS_TRACKER.telegram(signal_text(row, payload["name"]))
    NEW_SIGNALS.unlink()
    print(f"GK Saves Fable: {len(payload['rows'])} new selection(s) sent")


def summary(rows):
    """The record so far. A void is counted apart: it is neither a settled bet nor part of the return."""
    done = [row for row in rows if SETTLE.is_settled(row)]
    voids = sum(row.get("result") == "void" for row in rows)
    profit = sum(float(row.get("pnl_units") or 0) for row in done)
    closes = OPP.closing_values(done)
    return dict(signals=len(rows), settled=len(done), void=voids, pending=len(rows) - len(done) - voids,
                wins=sum(row.get("result") == "won" for row in done), losses=sum(row.get("result") == "lost" for row in done),
                pnl_units=profit, roi=profit / len(done) if done else None,
                true_close_count=len(closes), mean_clv=sum(closes) / len(closes) if closes else None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--notify", action="store_true", help="send this run's new selections to Telegram and stop")
    parser.add_argument("--dry-run", action="store_true", help="score and print, write nothing")
    parser.add_argument("--now", help="pretend this is the time (ISO, UTC); only with --dry-run")
    args = parser.parse_args()
    if args.notify:
        return notify()
    config = json.loads(CONFIG.read_text("utf-8"))
    now = datetime.now(timezone.utc)
    if args.now:
        if not args.dry_run:
            raise SystemExit("--now is for dry runs only")
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00"))
    quotes, left_out = fresh_board(PUB.load_csv(BOARD), config, now)
    params = config["parameters"]
    matches = {league: MODEL.load_league(HISTORY, league) for league in config["allowed_leagues"]}
    forms = {league: MODEL.Form(rows, params["k"], params["half_life_days"]) for league, rows in matches.items() if rows}
    path = os.environ.get("FOOTBALL_CLUB_MAP_FILE")
    matcher = RunMatcher({league: form.names for league, form in forms.items()}, now,
                         Path(path) if path else None, label="GK Saves Fable")
    goals, lines_note = {}, ""
    if quotes:
        saved = [row for path in (MATCH_ODDS, MATCH_GOALS) if path.exists() for row in PUB.load_csv(path)]
        goals, lines_note = expected_goals(forms, matches, saved, now, team_matcher=matcher)
    candidates, skipped = score(quotes, forms, goals, config, team_matcher=matcher)
    club_matches = matcher.counts()
    print(f"GK Saves Fable club matching ({club_matches['source']}): "
          f"{club_matches['matched']}/{club_matches['lookups']} distinct team-name lookups matched; "
          f"{club_matches['legacy_fallbacks']} per-name legacy fallbacks")
    left_out.update(skipped)
    ledger, new = register(PUB.load_csv(LEDGER) if LEDGER.exists() else [], candidates, config, now)
    if any(not row.get("closing_odds") for row in ledger):
        follow_closing(ledger, PUB.load_csv(PRICE_HISTORY), now)
    settle(ledger, matches, forms, now)
    history_to = max((rows[-1]["date"] for rows in matches.values() if rows), default="")
    keepers = len({row["team_scope"] for row in candidates})
    limits = config["other_lines"]
    explanation = (f"{len(quotes)} fresh prices; {len(candidates)} lines scored for {keepers} goalkeeper(s); {len(new)} new selection(s). "
                   f"One 1u paper selection per goalkeeper per match: overs only, every line priced {limits['min_price']:.2f} to {limits['max_price']:.2f} "
                   f"at the highest price on the saves price board, best edge from 5%; void if the named goalkeeper does not start; real stake 0. "
                   f"Event data to {history_to}." + lines_note)
    waiting = overdue(ledger, now)
    if waiting:
        explanation += f" {waiting} selection(s) still open {OVERDUE_DAYS} days after kick-off: the match is not in the event data (check for a postponement)."
    if left_out:
        explanation += " Left out: " + ", ".join(f"{name}={count}" for name, count in sorted(left_out.items())) + "."
    payload = dict(generated_at=PUB.fmt_dt(now), activated_at=config["activated_at"], status=config["status"], display_name=config["display_name"],
                   model=config["model"], model_version=config["model_version"], count_gate="FROZEN 7 DEC 2026", market_gate="PAPER TRACKING",
                   promotion_gate="PAPER ONLY", live_routing=False, prospective=dict(summary(ledger), overdue=waiting), history_to=history_to,
                   latest_scan=dict(scored_rows=len(candidates), scored_fixtures=len({row["match_id"] for row in candidates}),
                                      club_matching=club_matches, explanation=explanation))
    print(f"GK Saves Fable 5.2: {len(ledger)} registered, {payload['prospective']['settled']} settled, {len(new)} new; {len(quotes)} fresh prices, "
          f"{keepers} goalkeepers priced; " + ", ".join(f"{name}={count}" for name, count in sorted(left_out.items())))
    if args.dry_run:
        for row in sorted(candidates, key=lambda row: (row["kickoff_utc"], row["match"], row["goalkeeper"], float(row["line"]))):
            print("  ", row["match"], "|", row["selection"], "@", row["book_odds"], row["bookmaker"], "model", round(float(row["model_mean"]), 2),
                  "edge", round(float(row["edge"]), 3), row["blocked_reason"])
        return
    extras = [*V.FIELDS, *EXTRA_FIELDS]
    SETTLE.write_csv(LEDGER, ledger, extras=extras)
    track_quotes(SAVES, "fable", ledger, new, PRICE_HISTORY)
    SETTLE.write_csv(CANDIDATES, candidates, extras=extras)
    STATUS.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf8")
    if new:
        try:
            held = json.loads(UNCONFIRMED.read_text("utf-8")).get("rows", [])
        except (OSError, ValueError, AttributeError):
            held = []
        shown = with_unconfirmed_bet365(new, held, now)
        NEW_SIGNALS.write_text(json.dumps({"name": config["display_name"], "rows": shown}, default=str), encoding="utf8")
    elif NEW_SIGNALS.exists():
        NEW_SIGNALS.unlink()


if __name__ == "__main__":
    main()
