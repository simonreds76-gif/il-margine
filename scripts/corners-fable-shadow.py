#!/usr/bin/env python3
"""Corners Fable 5.2 paper tracker: register, follow and settle 1u selections on match total corners.

Reads the saved corner prices of every listed bookmaker. Each bookmaker's main line is priced by the frozen
model; the selection is taken at the highest price on that line among all of them, so a bookmaker quoting one
side only still counts. One selection per match, future fixtures only, fresh prices only. Real stake is zero.
Outside reads: the public results file (corner and shot history) and the public match-odds file, each with a
saved fallback.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import sys
import tempfile
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import corners_fable as MODEL
import shots_fable as SHOTS
from football_count_results import count_result_index, exact_result
from football_team_names import football_form_team_key as key
from shots_fable_identity_shadow import RunMatcher


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


OPP = module("corners_fable_opponent_shadow", "team-shots-opponent-shadow.py")
V, PUB, SETTLE, ROOT = OPP.V, OPP.PUB, OPP.SETTLE, OPP.ROOT
CONFIG = ROOT / "data/corners-ou/corners-fable-config.json"
PRICES = ROOT / "data/corners-ou/bet365-corners-odds-history.csv"
FORM = ROOT / "data/football-form"
LEDGER, CANDIDATES, STATUS = FORM / "corners-fable-shadow.csv", FORM / "corners-fable-candidates.csv", FORM / "corners-fable-status.json"
MATCH_ODDS, MATCH_GOALS = FORM / "football-1x2-odds-history.csv", FORM / "football-goals-odds-history.csv"
HISTORY_FIELDS = ("Date", "HomeTeam", "AwayTeam", "HC", "AC", "HS", "AS", "FTHG", "FTAG")
# This run's new selections wait here for the Telegram step; outside the repository so they are never committed.
NEW_SIGNALS = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "corners-fable-new-signals.json"
TRUE_CLOSE_MINUTES = 120
EXTRA_FIELDS = ("line_role", "push_probability", "book_price_at_publication", "closing_odds", "closing_captured_at_utc", "close_lag_minutes", "true_close",
                "published_to_close_clv", "actual_total_corners", "settled_at")


# ---------- history ----------
def season_path(root, league, label):
    return Path(root) / "data/corners-ou/fable-history" / f"{league}-{label}.csv"


def save_season(root, league, label, rows):
    path = season_path(root, league, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HISTORY_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(row for row in rows if row.get("HomeTeam") and row.get("Date"))


def season_results(root, league, config, fetch=SHOTS.fetch_csv, save=True):
    """This season's finished matches: the public results file, or the saved copy when that is away or shorter."""
    label, code = config["current_season"]["label"], config["current_season"]["code"]
    path = season_path(root, league, label)
    saved = MODEL.read_season(PUB.load_csv(path), league, label) if path.exists() else []
    try:
        rows = fetch(f"mmz4281/{code}/{SHOTS.LEAGUES[league]}.csv")
        fresh = MODEL.read_season(rows, league, label)
    except Exception as problem:  # the results site being away must not stop the run
        return saved, f"saved copy ({type(problem).__name__})"
    if len(fresh) < len(saved):
        return saved, "saved copy (download had fewer matches)"
    if save:
        save_season(root, league, label, rows)
    return fresh, "downloaded"


def history(root, config, fetch=SHOTS.fetch_csv, save=True):
    """{league: matches oldest first} over the registered seasons, and how each league's current season was read."""
    matches, notes = {}, {}
    for league in config["allowed_leagues"]:
        rows = []
        for label in config["history_seasons"]:
            path = Path(root) / "data/corners-ou/historical" / f"{league}-{label}.csv"
            if path.exists():
                rows += MODEL.read_season(PUB.load_csv(path), league, label)
        current, notes[league] = season_results(root, league, config, fetch, save)
        matches[league] = rows + current
    return matches, notes


# ---------- prices ----------
def latest_quotes(rows, config, now):
    """The newest fresh pre-match price for each fixture, bookmaker, line and side. Returns (quotes, reasons left out)."""
    wanted = [row for row in rows if row.get("market") == "MATCH_CORNERS" and (row.get("bookmaker") or "").strip() in config["bookmakers"]
              and SHOTS.COMPETITIONS.get(row.get("competition")) in config["allowed_leagues"]]
    fresh, left_out = OPP.fresh_prices(wanted, config, now)
    latest = {}
    for row in fresh:
        line, odds = PUB.pf(row.get("line")), PUB.pf(row.get("odds_decimal"))
        side = str(row.get("side") or "").strip().lower()
        if line is None or not odds or odds <= 1 or side not in ("over", "under"):
            left_out["unreadable_price"] += 1
            continue
        kickoff, captured = PUB.parse_dt(row["kickoff_at"]), PUB.parse_dt(row["captured_at"])
        league = SHOTS.COMPETITIONS[row["competition"]]
        scope = (league, key(row.get("home_team")), key(row.get("away_team")), kickoff.date(), row["bookmaker"].strip(), line, side)
        if scope not in latest or captured > latest[scope]["captured_at_dt"]:
            latest[scope] = {"league_slug": league, "home_team": row["home_team"].strip(), "away_team": row["away_team"].strip(), "kickoff": kickoff,
                             "bookmaker": row["bookmaker"].strip(), "line": line, "line_label": f"{line:g}", "side": side, "odds": odds,
                             "captured_at_dt": captured, "source": row.get("source") or ""}
    return list(latest.values()), left_out


def _main_line(lines):
    """A bookmaker's two-way line whose prices are closest together, or None."""
    both = {line: sides for line, sides in lines.items() if "over" in sides and "under" in sides}
    return min(both, key=lambda line: abs(both[line]["over"]["odds"] - both[line]["under"]["odds"])) if both else None


def club_matcher(forms, now, snapshot):
    names = {league: form.names for league, form in forms.items()}
    legacy = {league: {key(name): tid for tid, name in roster.items()} for league, roster in names.items()}
    return RunMatcher(names, now, snapshot, label="Corners Fable", roster_source=None,
                      fallback=lambda league, name: legacy.get(league, {}).get(key(name)))


def score(quotes, forms, goals, config, *, team_matcher=None):
    """Both sides of every bookmaker's main line, priced by the frozen model. Returns (candidate rows, reasons skipped).

    The line and the market's own chance come from a bookmaker quoting both sides (the first listed one when
    several share a main line). The price taken is the highest on that line among all listed bookmakers."""
    candidates, skipped = [], Counter()
    params = config["parameters"]
    fixtures = defaultdict(list)
    for quote in quotes:
        fixtures[(quote["league_slug"], key(quote["home_team"]), key(quote["away_team"]), quote["kickoff"].date())].append(quote)
    for (league, home_key, away_key, _), rows in fixtures.items():
        form = forms.get(league)
        if form is None:
            skipped["league_not_registered"] += 1
            continue
        if team_matcher is None:
            clubs = {key(name): tid for tid, name in form.names.items()}
            home, away = clubs.get(home_key), clubs.get(away_key)
        else:
            home, away = (team_matcher(league, rows[0][side]) for side in ("home_team", "away_team"))
        if not home or not away or home == away:
            skipped["club_not_recognised"] += 1
            continue
        lines = goals.get((league, home, away))
        if not lines:
            skipped["no_match_odds_yet"] += 1
            continue
        kickoff = rows[0]["kickoff"]
        mean = form.match_mean(home, away, kickoff.date().toordinal(), lines[0], lines[1], params["beta"])
        if mean is None:
            skipped["league_level_not_ready"] += 1
            continue
        by_book, best = defaultdict(lambda: defaultdict(dict)), {}
        for row in rows:
            by_book[row["bookmaker"]][row["line"]][row["side"]] = row
            if (row["line"], row["side"]) not in best or row["odds"] > best[(row["line"], row["side"])]["odds"]:
                best[(row["line"], row["side"])] = row
        references = {}
        for book in config["bookmakers"]:
            line = _main_line(by_book.get(book, {}))
            if line is not None:
                references.setdefault(line, by_book[book][line])
        if not references:
            skipped["no_two_way_line"] += 1
            continue
        names = next(iter(references.values()))["over"]
        limits = config.get("other_lines")
        for (line, side), taken in sorted(best.items(), key=lambda item: item[0]):
            pair = references.get(line)
            if pair is None:
                # Not a bookmaker's main line: priced only inside the set price range, and tagged.
                if not limits or not limits["min_price"] <= taken["odds"] <= limits["max_price"]:
                    continue
                pair = next((by_book[book][line] for book in config["bookmakers"]
                             if "over" in by_book.get(book, {}).get(line, {}) and "under" in by_book[book][line]), None)
            over, push, under = MODEL.chances(line, mean, params["alpha"])
            win, lose = (over, under) if side == "over" else (under, over)
            market = ""
            if pair:
                market_over = (1 / pair["over"]["odds"]) / (1 / pair["over"]["odds"] + 1 / pair["under"]["odds"])
                market = market_over if side == "over" else 1 - market_over
            # One display name per fixture, whatever spelling the best-priced bookmaker uses.
            source = dict(taken, home_team=names["home_team"], away_team=names["away_team"])
            edge = MODEL.expected_return(taken["odds"], win, lose)
            share = win / (win + lose)
            row = V.candidate_row(model=config["model"], source=source, team="", side=side, probability=share, raw_probability=share,
                                  market_probability=market or 0.0, edge=edge, matchday=0, team_neff=form.played(home), opponent_neff=form.played(away),
                                  model_mean=mean, distribution_parameter=params["alpha"], status="eligible",
                                  blocked_reason="" if edge >= config["minimum_edge"] else "edge_below_5pct")
            row.update(model_input_version=config["model_version"], feature_asof=taken["captured_at_dt"].date().isoformat(),
                       stake_units=config["stake_units"], real_stake_units=config["real_stake_units"], push_probability=round(push, 6),
                       probability_reference_bookmaker=pair[side]["bookmaker"] if pair else "",
                       probability_reference_captured_at_utc=PUB.fmt_dt(pair[side]["captured_at_dt"]) if pair else "",
                       line_role="main" if line in references else "other")
            if not pair:
                row.update(market_fair_probability="", model_market_gap="")
            candidates.append(row)
    return candidates, skipped


def register(existing, candidates, config, now):
    """Add at most one new selection per match; what is already registered never changes."""
    if config["status"] != "ACTIVE_SHADOW" or now < PUB.parse_dt(config["activated_at"]):
        return list(existing), []
    taken = {row.get("match_id") for row in existing}
    best = {}
    for row in candidates:
        if row["blocked_reason"] or PUB.parse_dt(row["kickoff_utc"]) <= now or row["match_id"] in taken:
            continue
        if row["match_id"] not in best or float(row["edge"]) > float(best[row["match_id"]]["edge"]):
            best[row["match_id"]] = row
    fresh = [dict(row, book_price_at_publication=row["book_odds"], result="pending") for row in sorted(best.values(), key=lambda row: (row["kickoff_utc"], row["pick_id"]))]
    V.stamp_publications(existing, fresh, now)
    merged = V.merge_shadow_ledger(existing, fresh)
    kept = {row["pick_id"] for row in merged}
    return merged, [row for row in fresh if row["pick_id"] in kept]


# ---------- after registration ----------
def follow_closing(ledger, price_rows, now):
    """Once a match has started: the last pre-kick-off price on the same line and side at the bookmaker taken."""
    waiting = {}
    for row in ledger:
        kickoff = PUB.parse_dt(row.get("kickoff_utc"))
        if row.get("closing_odds") or not kickoff or kickoff > now:
            continue
        scope = (row["league"], key(row["home_team"]), key(row["away_team"]), kickoff.date(), row["bookmaker"], float(row["line"]), row["side"])
        waiting[scope] = (row, kickoff, None)
    if not waiting:
        return
    for quote in price_rows:
        if quote.get("market") != "MATCH_CORNERS":
            continue
        league, kickoff, captured = SHOTS.COMPETITIONS.get(quote.get("competition")), PUB.parse_dt(quote.get("kickoff_at")), PUB.parse_dt(quote.get("captured_at"))
        line, odds = PUB.pf(quote.get("line")), PUB.pf(quote.get("odds_decimal"))
        if not league or not kickoff or not captured or line is None or not odds or odds <= 1:
            continue
        scope = (league, key(quote.get("home_team")), key(quote.get("away_team")), kickoff.date(), (quote.get("bookmaker") or "").strip(), line,
                 str(quote.get("side") or "").lower())
        if scope not in waiting:
            continue
        row, start, last = waiting[scope]
        if captured < start and (last is None or captured > last[0]):
            waiting[scope] = (row, start, (captured, odds))
    for row, start, last in waiting.values():
        if last is None:
            continue
        lag = (start - last[0]).total_seconds() / 60
        row.update(closing_odds=round(last[1], 6), closing_captured_at_utc=PUB.fmt_dt(last[0]), close_lag_minutes=round(lag, 1),
                   true_close="true" if lag <= TRUE_CLOSE_MINUTES else "false",
                   published_to_close_clv=round(float(row["book_price_at_publication"]) / last[1] - 1, 6))


def settle(ledger, results, now):
    """Settle from the exact saved match result; a whole-number line pushes on the exact total."""
    done = 0
    for row in ledger:
        if SETTLE.is_settled(row) or row.get("result") == "void":
            continue
        row["result"] = "pending"
        found = exact_result(row, results, now)
        total = found.get("total_corners") if found else None
        if total is None:
            continue
        outcome, profit = SETTLE.settle_market(row["side"], float(row["line"]), float(total), float(row["book_price_at_publication"]))
        row.update(actual_total_corners=int(total), result=outcome, pnl_units=round(profit * float(row.get("stake_units") or 1), 3), settled_at=PUB.fmt_dt(now))
        done += 1
    return done


def _resolved_team(_league, team_id):
    return team_id


def expected_goals(forms, saved, now, fetch=SHOTS.fetch_csv, *, team_matcher=None):
    """{(league, home id, away id): (home goals, away goals, source time)}: the scans' own prices first, the public file behind."""
    public, note = {}, ""
    try:
        public = SHOTS.upcoming_goals(fetch("fixtures.csv"), {league: {name: tid for tid, name in form.names.items()} for league, form in forms.items()})
    except Exception as problem:  # the public file being away must not stop the run
        note = f" Public match-odds file unavailable ({type(problem).__name__})."
    rosters = {league: form.names for league, form in forms.items()}
    legacy = {league: {key(name): name for name in names.values()} for league, names in rosters.items()}
    renamed = []
    for row in saved:
        league = SHOTS.COMPETITIONS.get(row.get("competition"))
        if league not in rosters:
            continue
        names = (row.get("home_team"), row.get("away_team"))
        if team_matcher is None:
            home, away = (legacy[league].get(key(name)) for name in names)
        else:
            home, away = (team_matcher(league, name) for name in names)
        if home and away:
            renamed.append(dict(row, home_team=home, away_team=away))
    # Already resolved IDs let both sides use the same grouping across price sources.
    live = SHOTS.live_goals(renamed, rosters, now, team_matcher=None if team_matcher is None else _resolved_team)
    note += f" Match odds: {len(live)} fixtures from this scan's own prices, {len(set(public) - set(live))} from the public file."
    return {**public, **live}, note


# ---------- reporting ----------
def telegram(text):
    token, chat = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        raise SystemExit("Telegram is not configured for this run")
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=20) as reply:
        if json.load(reply).get("ok") is not True:
            raise SystemExit("Telegram did not confirm the message")


def signal_text(row, name):
    kickoff = PUB.parse_dt(row["kickoff_utc"]).astimezone(ZoneInfo("Europe/London"))
    return (f"{name} | {row['match']}\n{row['selection']} corners @ {float(row['book_odds']):.2f} ({row['bookmaker']})\n"
            f"Model {float(row['model_mean']):.1f} corners, fair {float(row['model_fair_odds']):.2f}, edge {float(row['edge']) * 100:+.1f}%\n"
            f"1u paper, kick-off {kickoff.day} {kickoff:%b %H:%M} UK time")


def notify():
    """Second step, after the ledger is safely committed: tell Telegram about this run's new selections."""
    if not NEW_SIGNALS.exists():
        print("Corners Fable: nothing new to send")
        return
    payload = json.loads(NEW_SIGNALS.read_text("utf-8"))
    for row in payload["rows"]:
        telegram(signal_text(row, payload["name"]))
    NEW_SIGNALS.unlink()
    print(f"Corners Fable: {len(payload['rows'])} new selection(s) sent")


def summary(rows):
    """The whole record, and the same figures for main lines and for other lines."""
    out = _record(rows)
    out["line_roles"] = {role: _record([row for row in rows if (row.get("line_role") or "main") == role]) for role in ("main", "other")}
    return out


def _record(rows):
    done = [row for row in rows if SETTLE.is_settled(row)]
    voids = sum(row.get("result") == "void" for row in rows)
    profit = sum(float(row.get("pnl_units") or 0) for row in done)
    closes = OPP.closing_values(done)
    return dict(signals=len(rows), settled=len(done), void=voids, pending=len(rows) - len(done) - voids,
                wins=sum(row.get("result") == "won" for row in done), losses=sum(row.get("result") == "lost" for row in done),
                pushes=sum(row.get("result") == "push" for row in done), pnl_units=profit, roi=profit / len(done) if done else None,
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
    prices = PUB.load_csv(PRICES)
    quotes, left_out = latest_quotes(prices, config, now)
    params = config["parameters"]
    matches, read_notes = history(ROOT, config, save=not args.dry_run)   # a dry run must not touch the saved history
    forms = {league: MODEL.Form(rows, params["k"], params["half_life_days"]) for league, rows in matches.items() if rows}
    path = os.environ.get("FOOTBALL_CLUB_MAP_FILE")
    matcher = club_matcher(forms, now, Path(path) if path else None)
    goals, lines_note = {}, ""
    if quotes:
        saved = [row for path in (MATCH_ODDS, MATCH_GOALS) if path.exists() for row in PUB.load_csv(path)]
        goals, lines_note = expected_goals(forms, saved, now, team_matcher=matcher)
    candidates, skipped = score(quotes, forms, goals, config, team_matcher=matcher)
    club_matches = matcher.counts()
    print(f"Corners Fable club matching ({club_matches['source']}): "
          f"{club_matches['matched']}/{club_matches['lookups']} distinct team-name lookups matched; "
          f"{club_matches['legacy_fallbacks']} per-name legacy fallbacks")
    left_out.update(skipped)
    ledger, new = register(PUB.load_csv(LEDGER) if LEDGER.exists() else [], candidates, config, now)
    follow_closing(ledger, prices, now)
    from football_count_results import waiting_count_results
    results = count_result_index(ROOT, now)
    settled_now = settle(ledger, results, now)
    print(f"Corners Fable settled this run {settled_now}")
    waiting = waiting_count_results(ledger, results, now, "corners")
    if waiting:
        print(f"Corners Fable waiting for verified counts {waiting}")
    history_to = max((rows[-1]["date"] for rows in matches.values() if rows), default="")
    reads = Counter(read_notes.values())
    fixtures = len({row["match_id"] for row in candidates})
    explanation = (f"{len(quotes)} fresh prices on {fixtures} priced fixtures; {len(candidates)} sides scored on the bookmakers' main lines; {len(new)} new selection(s). "
                   f"One 1u paper selection per match at 5% expected return or more, at the highest price among {', '.join(config['bookmakers'])}; real stake 0. "
                   f"Corner and shot history to {history_to} ({', '.join(f'{count} league(s) {how}' for how, count in sorted(reads.items()))})." + lines_note)
    if left_out:
        explanation += " Left out: " + ", ".join(f"{name}={count}" for name, count in sorted(left_out.items())) + "."
    payload = dict(generated_at=PUB.fmt_dt(now), activated_at=config["activated_at"], status=config["status"], display_name=config["display_name"],
                   model=config["model"], model_version=config["model_version"], count_gate="FROZEN 7 DEC 2026", market_gate="PAPER TRACKING",
                   promotion_gate="PAPER ONLY", live_routing=False, prospective=summary(ledger), history_to=history_to,
                   latest_scan=dict(scored_rows=len(candidates), scored_fixtures=fixtures,
                                     club_matching=club_matches, explanation=explanation))
    print(f"Corners Fable 5.2: {len(ledger)} registered, {payload['prospective']['settled']} settled, {len(new)} new; {len(quotes)} fresh prices, {fixtures} fixtures priced; "
          + ", ".join(f"{name}={count}" for name, count in sorted(left_out.items())))
    if args.dry_run:
        for row in sorted(candidates, key=lambda row: (row["kickoff_utc"], row["match"], -float(row["edge"]))):
            print("  ", row["match"], "|", row["selection"], "@", row["book_odds"], row["bookmaker"], "model", round(float(row["model_mean"]), 2),
                  "edge", round(float(row["edge"]), 3), row["blocked_reason"])
        return
    extras = [*V.FIELDS, *EXTRA_FIELDS]
    SETTLE.write_csv(LEDGER, ledger, extras=extras)
    SETTLE.write_csv(CANDIDATES, candidates, extras=extras)
    STATUS.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf8")
    if new:
        NEW_SIGNALS.write_text(json.dumps({"name": config["display_name"], "rows": new}, default=str), encoding="utf8")
    elif NEW_SIGNALS.exists():
        NEW_SIGNALS.unlink()


if __name__ == "__main__":
    main()
