#!/usr/bin/env python3
"""Shots Fable 5.2 paper tracker: register, follow and settle 1u selections on team total shots.
New ones go to the private Telegram, marked as paper, only while the record is in profit (telegram_gate).

Reads the saved price archive and shot history; the only outside read is the public match-odds file used for
each side's expected goals. Registers future fixtures only, from fresh two-way prices. Real stake is zero.
"""
from __future__ import annotations

import argparse
import importlib.util
import itertools
import json
import math
import os
import random
import sys
import tempfile
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import shots_fable as MODEL
from football_count_results import count_result_index, identity
from football_fixture_identity import archive_index
from shots_fable_identity_shadow import RunMatcher


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


OPP = module("fable_opponent_shadow", "team-shots-opponent-shadow.py")
V, PUB, SETTLE, ROOT, key = OPP.V, OPP.PUB, OPP.SETTLE, OPP.ROOT, OPP.key
CONFIG = ROOT / "data/team-shots/shots-fable-config.json"
FORM = ROOT / "data/football-form"
LEDGER, CANDIDATES, STATUS = FORM / "shots-fable-shadow.csv", FORM / "shots-fable-candidates.csv", FORM / "shots-fable-status.json"
LINE_NAMES = FORM / "shots-fable-line-names.json"
# This run's new selections wait here for the Telegram step; outside the repository so they are never committed.
NEW_SIGNALS = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "shots-fable-new-signals.json"
HISTORY = ROOT / "data/goalscorer/pitchapi"
GATE_START, BACK_AT = datetime(2026, 12, 30, tzinfo=timezone.utc), 3.0
MATCH_ODDS, MATCH_GOALS = FORM / "football-1x2-odds-history.csv", FORM / "football-goals-odds-history.csv"


def main_lines(pairs):
    """One contract per team, match and bookmaker: that bookmaker's two-way line whose prices are closest together."""
    best = {}
    for pair in pairs:
        over, under = pair["over"], pair["under"]
        scope = (over["league_slug"], over["home_team"], over["away_team"], over["team"], (over.get("bookmaker") or "").strip())
        gap = abs(over["odds"] - under["odds"])
        if scope not in best or gap < best[scope][0]:
            best[scope] = (gap, pair)
    return [pair for _, pair in best.values()]


def best_prices(prices, config):
    """Highest price for each team, match, line and side among the listed bookmakers, two-way or not."""
    best = {}
    for row in prices:
        if (row.get("bookmaker") or "").strip() not in config["bookmakers"]:
            continue
        scope = tuple(str(row.get(field) or "") for field in ("league_slug", "home_team", "away_team", "team", "line_label")) + (str(row.get("side") or "").lower(),)
        if scope not in best or row["odds"] > best[scope]["odds"]:
            best[scope] = row
    return best


def score_pairs(pairs, leagues, goals, config, prices=(), *, team_matcher=None):
    """Both sides of each main line priced by the frozen model. Returns (candidate rows, reasons skipped).

    The line and the market's own probability come from a bookmaker quoting both sides. The price taken is the
    highest on that line among all listed bookmakers in `prices`, so one quoting overs only still counts."""
    candidates, skipped = [], Counter()
    params = config["parameters"]
    top = best_prices(prices, config)
    priced, main_keys = {}, set()
    for pair in main_lines(pairs):
        over, under = pair["over"], pair["under"]
        slug = over["league_slug"]
        league = leagues.get(slug)
        if slug not in config["allowed_leagues"] or league is None:
            skipped["league_not_registered"] += 1
            continue
        line = PUB.pf(over["line_label"])
        if line is None or abs(line % 1 - 0.5) > 1e-8:
            skipped["unsupported_line"] += 1
            continue
        names = (over["home_team"], over["away_team"], over["team"])
        if team_matcher is None:
            home, away, team = (MODEL.team_id(name, league.names) for name in names)
        else:
            home, away, team = (team_matcher(slug, name) for name in names)
        if not home or not away or home == away or team not in (home, away):
            skipped["club_not_recognised"] += 1
            continue
        side = "home" if team == home else "away"
        opponent = away if side == "home" else home
        lines = goals.get((slug, home, away))
        if not lines:
            skipped["no_match_odds_yet"] += 1
            continue
        parts = league.parts(team, opponent, side, over["kickoff"].date().toordinal())
        if parts is None or league.played(team) < 6 or league.played(opponent) < 6:
            skipped["fewer_than_six_prior_matches"] += 1
            continue
        mean = MODEL.mean_shots(parts, lines[0] if side == "home" else lines[1], lines[1] if side == "home" else lines[0], params["beta"])
        p_over = MODEL.prob_over(line, mean, params["alpha"])
        market = (1 / over["odds"]) / (1 / over["odds"] + 1 / under["odds"])
        match_id = "|".join([over["kickoff"].date().isoformat(), slug, key(league.names[home]), key(league.names[away])])
        team_scope = tuple(str(over.get(field) or "") for field in ("league_slug", "home_team", "away_team", "team"))
        priced[team_scope] = (mean, league, team, opponent, match_id)
        main_keys.update((*team_scope, str(over.get("line_label") or ""), bet) for bet in ("over", "under"))
        for bet, source, p, market_p in (("over", over, p_over, market), ("under", under, 1 - p_over, 1 - market)):
            scope = tuple(str(source.get(field) or "") for field in ("league_slug", "home_team", "away_team", "team", "line_label")) + (bet,)
            if scope in top and top[scope]["odds"] > source["odds"]:
                source = top[scope]
            edge = p * source["odds"] - 1
            row = V.candidate_row(model=config["model"], source=source, team=source["team"], side=bet, probability=p, raw_probability=p,
                                  market_probability=market_p, edge=edge, matchday=0, team_neff=league.played(team),
                                  opponent_neff=league.played(opponent), model_mean=mean, distribution_parameter=params["alpha"],
                                  status="eligible", blocked_reason="" if edge >= config["minimum_edge"] else "edge_below_5pct")
            row.update(model_input_version=config["model_version"], feature_asof=over["captured_at_dt"].date().isoformat(),
                       stake_units=config["stake_units"], real_stake_units=config["real_stake_units"], match_id=match_id,
                       team_scope=match_id + "|" + key(league.names[team]),
                       probability_reference_bookmaker=(over.get("bookmaker") or "").strip(),
                       probability_reference_captured_at_utc=PUB.fmt_dt(over["captured_at_dt"]), line_role="main")
            row["pick_id"] = "|".join([config["model"], row["team_scope"], bet, str(line)])
            candidates.append(row)
    candidates += other_lines(top, priced, main_keys, config)
    return candidates, skipped


def other_lines(top, priced, main_keys, config):
    """Every other line on offer for a priced team, at its highest price, when that price is inside the set range.

    These lines have no two-way reference, so they carry no market probability; they are tagged so the
    record can be read separately from the main lines the model was tested on."""
    limits = config.get("other_lines")
    if not limits:
        return []
    params, rows = config["parameters"], []
    for scope, source in sorted(top.items(), key=lambda item: item[0]):
        known = priced.get(scope[:4])
        line = PUB.pf(scope[4])
        if scope in main_keys or known is None or line is None or abs(line % 1 - 0.5) > 1e-8:
            continue
        if not limits["min_price"] <= source["odds"] <= limits["max_price"]:
            continue
        mean, league, team, opponent, match_id = known
        p_over = MODEL.prob_over(line, mean, params["alpha"])
        p = p_over if scope[5] == "over" else 1 - p_over
        edge = p * source["odds"] - 1
        row = V.candidate_row(model=config["model"], source=source, team=source["team"], side=scope[5], probability=p, raw_probability=p,
                              market_probability=0.0, edge=edge, matchday=0, team_neff=league.played(team), opponent_neff=league.played(opponent),
                              model_mean=mean, distribution_parameter=params["alpha"], status="eligible",
                              blocked_reason="" if edge >= config["minimum_edge"] else "edge_below_5pct")
        row.update(model_input_version=config["model_version"], feature_asof=source["captured_at_dt"].date().isoformat(),
                   stake_units=config["stake_units"], real_stake_units=config["real_stake_units"], match_id=match_id,
                   team_scope=match_id + "|" + key(league.names[team]), probability_reference_bookmaker="",
                   probability_reference_captured_at_utc="", market_fair_probability="", model_market_gap="", line_role="other")
        row["pick_id"] = "|".join([config["model"], row["team_scope"], scope[5], str(line)])
        rows.append(row)
    return rows


def _team_key(row):
    """One team in one match, whatever way its row was written."""
    kickoff = PUB.parse_dt(row.get("kickoff_at") or row.get("kickoff_utc"))
    if not kickoff or not row.get("team"):
        return None
    return PUB.team_fixture_key(kickoff.date().isoformat(), PUB.league_slug(row.get("competition") or row.get("league") or ""),
                                PUB.clean_display_team(row.get("home_team") or ""), PUB.clean_display_team(row.get("away_team") or ""), row["team"])


def still_offered(latest):
    """Only what each bookmaker showed at its newest read of the team, feed by feed. A line it has moved or taken down since is no
    longer a bet, and with six hours allowed (30 Dec 2026) an old one would otherwise stay for half a day."""
    newest = {}
    for row in latest:
        scope = (row["bookmaker"], row.get("source"), _team_key(row))
        newest[scope] = max(newest.get(scope, row["captured_at_dt"]), row["captured_at_dt"])
    return [row for row in latest if newest[(row["bookmaker"], row.get("source"), _team_key(row))] - row["captured_at_dt"] <= timedelta(minutes=V.MAX_CAPTURE_SKEW_MINUTES)]


def tag_reads(candidates, pairs, odds, now, config):
    """Which two-way read each selection came from, and whether it was the first one we held for that team.

    From 30 Dec 2026 Bet365 is read more often. A team that only reaches 5% on a later read is another kind of bet
    from one that has it at first sight, so the two are told apart inside one record. Older selections carry no
    tag and are in neither group: they were a mix of both. Reads too far ahead for any scan to have used them
    (kick-off within 24 hours, odds up to 6 hours old, so 30 hours) do not count as a first look (Fable)."""
    reach = timedelta(hours=config["max_kickoff_hours"] + config["max_price_age_hours"])
    source = {(_team_key(pair["over"]), pair["over"]["bookmaker"]): pair["over"] for pair in pairs}
    teams, first = {team for team, _ in source}, {}
    for row in odds:
        read, team = PUB.parse_dt(row.get("captured_at")), _team_key(row)
        if team in teams and read and read <= now and PUB.parse_dt(row["kickoff_at"]) - read <= reach:
            scope = (team, (row.get("bookmaker") or "").strip())
            first[scope] = min(first.get(scope, read), read)
    for row in candidates:
        team = _team_key(row)
        mine = [(scope, over) for scope, over in source.items() if scope[0] == team
                and over["bookmaker"] == (row.get("probability_reference_bookmaker") or over["bookmaker"])]
        if not mine:
            continue
        scope, over = min(mine, key=lambda item: item[1]["captured_at_dt"])
        read, kickoff = over["captured_at_dt"], over["kickoff"]
        row["read_slot"] = ("line-ups" if kickoff - read <= timedelta(minutes=90) else ("late evening" if read.hour >= 21 else "day before") if read.date() < kickoff.date()
                            else "morning" if read.hour < 11 else "midday" if read.hour < 15 else "afternoon")
        row["first_look"] = "yes" if read <= first.get(scope, read) else "no"
    return candidates


def _team_fixture_keys(row):
    """The fixture's lasting identities (a moved date is the same fixture) for this team."""
    return {(*fixture, key(row.get("team"))) for fixture in archive_index(ROOT).keys(row)}


def register(existing, candidates, config, now):
    """Add at most one new selection per team and match; what is already registered never changes.

    Both teams of a match can hold a selection. The saved ledger and the list returned for the alert are the
    same rows: until 8 Dec 2026 the ledger kept one selection per match while the alert went out for both."""
    if config["status"] != "ACTIVE_SHADOW" or now < PUB.parse_dt(config["activated_at"]):
        return list(existing), []
    scope = lambda row: row.get("team_scope") or "|".join(str(row.get("pick_id", "")).split("|")[1:6])
    taken = {scope(row) for row in existing}
    held = set().union(*(_team_fixture_keys(row) for row in existing))
    best = {}
    for row in candidates:
        if row["blocked_reason"] or PUB.parse_dt(row["kickoff_utc"]) <= now or scope(row) in taken or _team_fixture_keys(row) & held:
            continue
        if scope(row) not in best or float(row["edge"]) > float(best[scope(row)]["edge"]):
            best[scope(row)] = row
    fresh = sorted(best.values(), key=lambda row: (row["kickoff_utc"], row["pick_id"]))
    V.stamp_publications(existing, fresh, now)
    return sorted([*existing, *fresh], key=lambda row: (row.get("kickoff_utc", ""), row.get("pick_id", ""))), fresh


def expected_goals_for_fixtures(leagues, matches, fetch=MODEL.fetch_csv):
    """Each upcoming fixture's expected goals from the public match-odds file; club spellings are learned once."""
    names = json.loads(LINE_NAMES.read_text("utf-8")) if LINE_NAMES.exists() else {}
    fixtures = fetch("fixtures.csv")
    codes = {code: league for league, code in MODEL.LEAGUES.items()}
    unknown = {codes[row["Div"]] for row in fixtures if row.get("Div") in codes
               and not {row.get("HomeTeam"), row.get("AwayTeam")} <= set(names.get(codes[row["Div"]], {}))}
    for league in sorted(unknown):
        learned = {}
        for season in ("2526", "2627"):
            learned.update(MODEL.learn_line_names(matches[league], fetch(f"mmz4281/{season}/{MODEL.LEAGUES[league]}.csv")))
        names[league] = {**names.get(league, {}), **learned}
    return MODEL.upcoming_goals(fixtures, names), names


def telegram(text):
    token, chat = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        raise SystemExit("Telegram is not configured for this run")
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=20) as reply:
        if json.load(reply).get("ok") is not True:
            raise SystemExit("Telegram did not confirm the message")


def _uk(value):
    return PUB.parse_dt(value).astimezone(ZoneInfo("Europe/London"))


def telegram_gate(rows):
    """Do the signals go to Simone's private Telegram? 30 Dec 2026: yes, as paper, while the model is in profit.

    Paused when the whole record is at zero or below, and back by itself at +3 units, so it does not flip with every
    match (Fable: a plain zero line would have flipped 8 times in the first 104 bets). Switched off for good by Fable's limits, on
    signals with kick-off from 30 December: at 100 settled the range is all below zero or the odds moved against us;
    selections from a later Bet365 read stop alone if 200 of them are losing for sure;
    at 200 no profit or fewer wins than break-even; at any time 20 units below the high point. Once such a limit is
    hit it stays off, because it is worked out again from the same bets every run; only a change here turns it on."""
    done = sorted((row for row in rows if SETTLE.is_settled(row) and row.get("result") in ("won", "lost")),
                  key=lambda row: (row["kickoff_utc"], row["pick_id"]))
    pnl = lambda some: sum(float(row["pnl_units"]) for row in some)
    since = [row for row in done if PUB.parse_dt(row["kickoff_utc"]) >= GATE_START]
    later = [row for row in since if row.get("first_look") == "no"][:200]
    out = dict(settled=len(done), units=round(pnl(done), 2), roi=round(100 * pnl(done) / len(done), 1) if done else None, since_gate=len(since),
               later_reads=not (len(later) == 200 and _range_high(later) < 0))
    total = high = 0.0
    for row in since:
        total += float(row["pnl_units"])
        high = max(high, total)
        if high - total >= 20:
            return dict(out, on=False, final=True, why="20 units below its high point")
    first = since[:100]
    if len(first) == 100:
        closes = OPP.closing_values(first)
        if _range_high(first) < 0:
            return dict(out, on=False, final=True, why="losing for sure after 100 bets")
        if closes and sum(closes) < 0:
            return dict(out, on=False, final=True, why="the odds moved against it over 100 bets")
    first = since[:200]
    if len(first) == 200 and (pnl(first) <= 0 or sum(row["result"] == "won" for row in first) < sum(1 / float(row["book_odds"]) for row in first)):
        return dict(out, on=False, final=True, why="no profit after 200 bets")
    on, total = False, 0.0
    for _, together in itertools.groupby(done, key=lambda row: row["kickoff_utc"]):   # matches of one hour count as one step
        total += pnl(together)
        on = total > 1e-9 and (on or total >= BACK_AT)
    return dict(out, on=on, final=False, why="in profit" if on else f"the record is not in profit, or not back at +{BACK_AT:g}u yet")


def _range_high(rows, draws=4000):
    """Upper end of the 95% range of the units per bet, whole matches at a time."""
    matches = {}
    for row in rows:
        units, bets = matches.get(row["match_id"], (0.0, 0))
        matches[row["match_id"]] = (units + float(row["pnl_units"]), bets + 1)
    pool, chance, means = list(matches.values()), random.Random(0), []
    for _ in range(draws):
        drawn = chance.choices(pool, k=len(pool))
        means.append(sum(units for units, _ in drawn) / sum(bets for _, bets in drawn))
    return sorted(means)[int(draws * 0.975)]


def signal_text(row, now=None):
    kickoff, read = _uk(row["kickoff_utc"]), _uk(row["price_captured_at_utc"])
    fair = float(row["model_fair_odds"])
    hours = (now - PUB.parse_dt(row["price_captured_at_utc"])).total_seconds() / 3600 if now else 0
    age = f", {hours:.0f} h ago" if hours >= 1 else ""
    return (f"{row['team']} {str(row['side']).capitalize()} {float(row['line']):g} team shots\n"
            f"{row['match']}, {kickoff.day} {kickoff:%b %H:%M}\n"
            f"{float(row['book_odds']):.2f} {row['bookmaker']} (read {read.day} {read:%b %H:%M}{age}), fair {fair:.2f}, edge {float(row['edge']) * 100:+.0f}%\n"
            f"Take {math.ceil(fair * 105 - 1e-9) / 100:.2f} or more, below that no bet")


def messages(rows, gate, now=None, limit=3500):
    """This run's new signals in as few messages as fit, each with the warnings and the record."""
    head = "PAPER TEST, team shots. Not a tip. Odds can be up to 6 hours old: check them first."
    rows = [row for row in rows if gate.get("later_reads", True) or row.get("first_look") != "no"]
    foot = ("Count on half the edge shown. If you bet it: 0.25u at most. If the odds are below the take price, skip it: no other line or bookmaker instead. "
            "Settled on the bookmaker's own shot count; void rules not checked.\n"
            f"Record since 7 Dec: {gate['settled']} settled, {gate['units']:+.1f}u, ROI {gate['roi']:+.1f}%. Times are UK.")
    out, body = [], ""
    for row in sorted(rows, key=lambda row: (row["kickoff_utc"], -float(row["edge"]))):
        text = signal_text(row, now)
        if body and len(head) + len(body) + len(text) + len(foot) + 8 > limit:
            out.append(body)
            body = ""
        body += "\n\n" + text
    return [f"{head}{body}\n\n{foot}" for body in [*out, body] if body]


def change_text(before, gate):
    """One line when the messages stop or come back. Nothing on the first run."""
    if not before or (before.get("on"), bool(before.get("final"))) == (gate["on"], gate["final"]):
        return None
    if gate["on"]:
        return f"Team shots signals are back on Telegram, as paper: the record is in profit again ({gate['units']:+.1f}u on {gate['settled']})."
    return (f"Team shots signals {'are switched off' if gate['final'] else 'are paused'} on Telegram: {gate['why']} "
            f"({gate['units']:+.1f}u on {gate['settled']}). They stay in Admin." + (" Ask Claude and Fable before they come back." if gate["final"] else ""))


def notify():
    """Second step, after the ledger is safely committed: tell Telegram about this run's new selections."""
    if not NEW_SIGNALS.exists():
        print("Shots Fable: nothing new to send")
        return
    payload = json.loads(NEW_SIGNALS.read_text("utf-8"))
    NEW_SIGNALS.unlink()   # first: a message that may have gone out is never sent twice
    lost = 0
    for text in payload["texts"]:
        try:
            telegram(text)
        except (OSError, ValueError, SystemExit) as problem:
            lost += 1
            print(f"::warning::Shots Fable: a Telegram message was not confirmed ({type(problem).__name__}); its signals are in Admin only.")
    print(f"Shots Fable: {len(payload['texts']) - lost} message(s) sent, {lost} not confirmed")


def summary(rows):
    """The whole record, and the same figures for main lines and for other lines (an untagged older bet was a main line)."""
    out = _record(rows)
    out["reads"] = {name: _record([row for row in rows if row.get("first_look") == flag]) for name, flag in (("first", "yes"), ("later", "no"))}
    out["line_roles"] = {role: _record([row for row in rows if (row.get("line_role") or "main") == role]) for role in ("main", "other")}
    return out


def _record(rows):
    done = [row for row in rows if SETTLE.is_settled(row)]
    voids = sum(row.get("result") == "void" for row in rows)
    pnl = sum(float(row.get("pnl_units") or 0) for row in done)
    closes = OPP.closing_values(done)
    return dict(signals=len(rows), settled=len(done), void=voids, pending=len(rows) - len(done) - voids,
                wins=sum(row.get("result") == "won" for row in done), losses=sum(row.get("result") == "lost" for row in done),
                pnl_units=pnl, roi=pnl / len(done) if done else None, true_close_count=len(closes),
                mean_clv=sum(closes) / len(closes) if closes else None)


def waiting(ledger, index, reads, now):
    """One line for every bet still open a day after kick-off: why, and the shots each source gave."""
    given = {tuple(read.get("fixture", ())): read for read in reads}
    out = []
    for row in ledger:
        kickoff = PUB.parse_dt(row.get("kickoff_utc"))
        if row.get("result") != "pending" or not kickoff or now - kickoff < timedelta(days=1):
            continue
        fixture = identity(row)
        evidence = index.get(fixture)
        reason = "no verified result found" if evidence is None else evidence.get("pending_counts", {}).get("shots", "counts found, not settled")
        shots = [(source, (given.get(fixture, {}).get(source) or {}).get("counts", {}).get("shots")) for source in ("private-feed", "pitchapi")]
        seen = ", ".join(f"{source} {pair[0]}-{pair[1]}" for source, pair in shots if pair)
        out.append(f"Shots Fable waiting: {row.get('match')} {row.get('match_date')}, {row.get('selection')}: {reason}" + (f" ({seen})" if seen else ""))
    return out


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
    odds = PUB.load_csv(PUB.DEFAULT_TEAM_ODDS)
    fresh, rejected = OPP.fresh_prices(odds, config, now)
    latest = [row for row in PUB.latest_team_shots_odds(fresh, now) if (row.get("bookmaker") or "").strip() in config["bookmakers"]]
    latest = still_offered(latest)
    pairs = V.paired_rows(latest, OPP.PAIR_FIELDS)
    params = config["parameters"]
    matches = {league: MODEL.load_league(HISTORY, league) for league in config["allowed_leagues"]}
    leagues = {league: MODEL.League(rows, params["k"], params["half_life_days"], params["carry_team_matches"]) for league, rows in matches.items() if rows}
    names_by_league = {slug: walk.names for slug, walk in leagues.items()}
    path = os.environ.get("FOOTBALL_CLUB_MAP_FILE")
    matcher = RunMatcher(names_by_league, now, Path(path) if path else None)
    goals, line_names, lines_note = {}, None, ""
    if pairs:
        try:
            goals, line_names = expected_goals_for_fixtures(leagues, matches)
        except Exception as problem:  # the public file being away must not stop the run
            lines_note = f" Public match-odds file unavailable ({type(problem).__name__})."
        # The scans' own fresh prices come first; the public file only fills fixtures they do not cover yet.
        saved = [row for path in (MATCH_ODDS, MATCH_GOALS) if path.exists() for row in PUB.load_csv(path)]
        live = MODEL.live_goals(saved, names_by_league, now, team_matcher=matcher)
        lines_note += f" Match odds: {len(live)} fixtures from this scan's own prices, {len(set(goals) - set(live))} from the public file."
        goals = {**goals, **live}
    candidates, skipped = score_pairs(pairs, leagues, goals, config, latest, team_matcher=matcher)
    tag_reads(candidates, pairs, odds, now, config)
    club_matches = matcher.counts()
    print(f"Shots Fable club matching ({club_matches['source']}): "
          f"{club_matches['matched']}/{club_matches['lookups']} distinct team-name lookups matched; "
          f"{club_matches['legacy_fallbacks']} per-name legacy fallbacks")
    rejected.update(skipped)
    ledger, new = register(PUB.load_csv(LEDGER) if LEDGER.exists() else [], candidates, config, now)
    ledger, _, _ = OPP.track(ledger, odds, config)
    evidence_file = os.environ.get("FOOTBALL_COUNT_SETTLEMENT_FILE")
    if evidence_file and Path(evidence_file).exists():  # only the daily run looks results up
        reads = json.loads(Path(evidence_file).read_text("utf-8")).get("fixtures", [])
        print("\n".join(waiting(ledger, count_result_index(ROOT, now), reads, now)) or "Shots Fable: no old bet is open")
    history_to = max((rows[-1]["date"] for rows in matches.values() if rows), default="")
    explanation = (f"{len(pairs)} fresh paired contracts; {len(candidates)} sides scored on the main line; {len(new)} new selection(s). "
                   f"One 1u paper selection per team per match at 5% edge or more; real stake 0. Shot history to {history_to}." + lines_note)
    if rejected:
        explanation += " Left out: " + ", ".join(f"{name}={count}" for name, count in sorted(rejected.items())) + "."
    gate = telegram_gate(ledger)
    before = json.loads(STATUS.read_text("utf-8")).get("telegram") if STATUS.exists() else None
    payload = dict(generated_at=PUB.fmt_dt(now), telegram=gate, activated_at=config["activated_at"], status=config["status"], display_name=config["display_name"],
                   model=config["model"], model_version=config["model_version"], count_gate="FROZEN 7 DEC 2026", market_gate="PAPER TRACKING",
                   promotion_gate="PAPER ONLY", live_routing=False, prospective=summary(ledger), history_to=history_to,
                   latest_scan=dict(scored_rows=len(candidates), scored_fixtures=len({row["match_id"] for row in candidates}),
                                  club_matching=club_matches), explanation=explanation)
    print(f"Shots Fable 5.2: {len(ledger)} registered, {payload['prospective']['settled']} settled, {len(new)} new; {len(pairs)} paired markets; "
          + ", ".join(f"{name}={count}" for name, count in sorted(rejected.items())))
    texts = [text for text in (change_text(before, gate),) if text] + (messages(new, gate, now) if new and gate["on"] else [])
    if args.dry_run:
        print("Telegram:", gate, *texts, sep="\n")
        for row in candidates:
            print("  ", row["match"], "|", row["selection"], "@", row["book_odds"], "model", round(float(row["model_mean"]), 2), "edge", round(float(row["edge"]), 3), row["blocked_reason"])
        return
    extras = [*V.FIELDS, "team_scope", "line_role", "read_slot", "first_look"]
    SETTLE.write_csv(LEDGER, ledger, extras=extras)
    SETTLE.write_csv(CANDIDATES, candidates, extras=extras)
    STATUS.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf8")
    if line_names is not None:
        LINE_NAMES.write_text(json.dumps(line_names, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf8")
    if texts:
        NEW_SIGNALS.write_text(json.dumps({"texts": texts}), encoding="utf8")
    elif NEW_SIGNALS.exists():
        NEW_SIGNALS.unlink()


if __name__ == "__main__":
    main()
