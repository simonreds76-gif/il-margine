"""Player props price history for ONE more bookmaker, for the matches the props backfill already listed.

Simone can swap a bookmaker in the paid OddsPapi month (22 Dec 2026). Mode check: five matches spread over the season,
and what the book really has (player markets, players, first active price). Mode full: every listed match; it runs only
after a check that found player prices. Saved apart, under <out>/<bookmaker>, so earlier files are never touched.
Mode auto: the check, then the full run if the check found prices.
Set main: shots, fouls, tackles, saves (as the props backfill). Set more: scorer, cards and assists for the same
matches, under <bookmaker>/more. Set topup: every player market above for matches from 22 December on, under
<bookmaker>/topup; it reads six new match lists a day (metered) into topup-lists, and no more that day.
Set leagues: the same markets for this season's matches of five more leagues, under <bookmaker>/leagues; it reads five
match lists a day (metered) into league-lists, so starting it again later picks up only the new matches.
Prints counts only, never the key, a name or a URL. Nothing is scored and no results are read.
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from statistics import median

import oddspapi_backfill as bf
import oddspapi_backfill_notify as note
import oddspapi_props_backfill as pb

BATCHES = pb.BATCHES
MORE = {"anytimegoalscorer", "firstgoalscorer", "lastgoalscorer", "goals", "cards", "firstcard", "assists"}
NEW, SINCE = "after-22-dec", "2026-12-22T00:00:00Z"
# Leagues with past player odds, checked on 29 December 2026, most useful first. 2. Bundesliga had none for shots or fouls.
SEASON, OTHERS = "2026-08-01T00:00:00Z", {"championship": 18, "brazil-serie-a": 325, "eredivisie": 37, "serie-b": 53, "laliga-2": 54}
LABELS = {**pb.LABELS, NEW: "Matches from 22 Dec", "championship": "Championship", "brazil-serie-a": "Brazil Serie A", "eredivisie": "Eredivisie",
          "serie-b": "Serie B", "laliga-2": "LaLiga 2"}
TITLES = {"main": "", "more": " scorer, cards, assists", "topup": " top-up", "leagues": " more leagues"}


def scope_of(catalogue, what):
    """Market ids for a set. More: player markets for scorer, cards and assists, by exact type."""
    more = {str(r["marketId"]) for r in catalogue if r.get("playerProp") and r.get("marketId") is not None
            and str(r.get("marketType") or "").lower().split("-", 1)[-1] in MORE}
    return {"main": pb.props_scope(catalogue), "more": more, "topup": pb.props_scope(catalogue) | more,
            "leagues": pb.props_scope(catalogue) | more}[what]


def match_lists(client, folder, leagues, since, today):
    """{league: finished matches since then}. One metered call per league a day; a 404 is an empty list."""
    todo = [(g, tid) for g, tid in leagues.items() if not (folder / f"{g}-{today}.json.gz").exists()]
    if todo:
        status, account = client.get("/account", bf.GAP_LIST)
        if status != 200 or pb.allowance(account) - len(todo) < bf.KEEP:
            raise bf.Stop("Too few metered calls left for the new match lists")
    for league, tid in todo:
        status, body = client.get("/fixtures", bf.GAP_LIST, tournamentId=tid, statusId=2, **{"from": since, "to": f"{today}T23:59:59Z"})
        if status not in (200, 404):
            raise bf.Stop(f"New match list not read ({status})")
        bf.write_gz(folder / f"{league}-{today}.json.gz", {"fetchedAt": bf.utc_now().isoformat(timespec="seconds"), "body": body or []})
    out = {}
    for league, tid in leagues.items():
        rows = {}
        for file in sorted(folder.glob(f"{league}-20*.json.gz")):
            for r in bf.as_rows(bf.read_gz(file)["body"]):
                if r.get("statusId") == 2 and r.get("tournamentId") == tid and str(r.get("startTime") or "") >= since:
                    rows[r["fixtureId"]] = {"league": league, **{k: r.get(k) or None for k in ("fixtureId", "startTime", "trueStartTime")}}
        out[league] = sorted(rows.values(), key=lambda r: (r["startTime"], r["fixtureId"]))
    return out


def new_matches(client, out, today):
    """Finished matches from 22 December on, all leagues of the props backfill in one batch."""
    lists = match_lists(client, Path(out) / "topup-lists", {g: tid for g, (tid, _) in bf.FOOTBALL_LEAGUES.items()}, SINCE, today)
    return {NEW: sorted((r for rows in lists.values() for r in rows), key=lambda r: (r["startTime"], r["fixtureId"]))}


def league_matches(client, out, today):
    """This season's finished matches of the other leagues, one batch each."""
    return {league: rows for league, rows in match_lists(client, Path(out) / "league-lists", OTHERS, SEASON, today).items() if rows}


def tell(text):
    token, chat = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", ""), os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "")
    if token and chat:
        note.send(token, chat, text)


def listed(props):
    """{batch: fixtures} from the props backfill's own lists."""
    out = {}
    for batch in BATCHES:
        with (Path(props) / "fixtures" / f"{batch}.csv").open(encoding="utf-8") as f:
            out[batch] = [{k: r.get(k) or None for k in ("fixtureId", "league", "startTime", "trueStartTime")} for r in csv.DictReader(f)]
    return out


def slug_for(wanted, rows):
    """The provider's own name for the book: the exact one, else the only one that contains what was asked."""
    plain = lambda x: re.sub(r"[^a-z0-9]", "", str(x).lower())
    slugs = sorted({str(r.get("slug") or r.get("bookmaker") or r.get("name")) for r in rows if isinstance(r, dict)}
                   | {r for r in rows if isinstance(r, str)})
    exact = [s for s in slugs if s == wanted] or [s for s in slugs if plain(s) == plain(wanted)]
    near = exact or [s for s in slugs if plain(wanted) in plain(s)]
    if len(near) != 1:
        raise bf.Stop(f"Bookmaker '{wanted}' matches {near or 'nothing'} in the provider's list")
    return near[0]


def spread(rows, n=5):
    rows = sorted(rows, key=lambda r: r["startTime"])
    return [rows[round(i * (len(rows) - 1) / (n - 1))] for i in range(n)] if len(rows) >= n else rows


def pull(client, root, batch, row, book, scope, known):
    path = bf.raw_path(root, batch, row)
    if path.exists():
        return bf.read_gz(path), "already"
    status, body = client.get("/historical-odds", bf.GAP_HISTORY, fixtureId=row["fixtureId"], bookmakers=book)
    if status not in (200, 404):
        return None, "failed"
    fixture_scope, unknown = pb.scope_for(body, scope, known)
    cut = row.get("trueStartTime") or row.get("startTime")
    kept, stats = bf.trim({"fixtureId": row["fixtureId"], "bookmakers": (body or {}).get("bookmakers") or {}}, cut, fixture_scope)
    doc = {"fixtureId": row["fixtureId"], "fetchedAt": bf.utc_now().isoformat(timespec="seconds"), "books_requested": [book],
           "cutoff": cut, "no_history": status == 404, "unknown_markets": unknown, "counts": stats, "bookmakers": kept["bookmakers"]}
    bf.write_gz(path, doc)
    return doc, "pulled"


def look(doc, cat):
    """Per player market: players, price records and hours from the first active price to kick-off."""
    cut, out = bf.when(doc["cutoff"]), defaultdict(lambda: {"players": set(), "records": 0, "first": None})
    for body in doc["bookmakers"].values():
        for market in body["markets"].values():
            for oid, outcome in market["outcomes"].items():
                c = cat.get(oid)
                if not c or not c["player"]:
                    continue
                m = out[f"{c['type']} ({c['period']})"]
                for pid, entries in outcome["players"].items():
                    m["players"].add(pid)
                    m["records"] += len(entries)
                    live = [bf.when(e["createdAt"]) for e in entries if e.get("active") and (e.get("price") or 0) > 1]
                    if live:
                        m["first"] = min([min(live)] + ([m["first"]] if m["first"] else []))
    return {k: {"players": len(v["players"]), "records": v["records"],
                "first_active_hours_before": round((cut - v["first"]).total_seconds() / 3600, 1) if v["first"] else None}
            for k, v in sorted(out.items())}


def check(client, root, queue, book, scope, known, cat):
    report = {"book": book, "at": bf.utc_now().isoformat(timespec="seconds"), "matches": []}
    first = next(iter(queue))
    for row in spread(queue[first]):
        doc, state = pull(client, root, first, row, book, scope, known)
        report["matches"].append({"fixture": row["fixtureId"], "league": row["league"], "kickoff": row["startTime"], "state": state,
                                  "markets": look(doc, cat) if doc else {}})
    report["with_player_prices"] = sum(any(m["first_active_hours_before"] is not None for m in f["markets"].values()) for f in report["matches"])
    leads = defaultdict(list)
    for f in report["matches"]:
        for k, m in f["markets"].items():
            leads[k].append(m["first_active_hours_before"] or 0)
    report["summary"] = {k: {"matches": len(v), "median_hours_before": median(v)} for k, v in sorted(leads.items())}
    (root / "check.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def check_line(report, title, follow):
    found = defaultdict(int)
    for f in report["matches"]:
        for kind in {k.split(" (")[0] for k, m in f["markets"].items() if m["first_active_hours_before"] is not None}:
            found[kind] += 1
    kinds = " " + ", ".join(f"{k} {n}" for k, n in sorted(found.items())) + "." if found else ""
    return f"{title}, 5-match check: {report['with_player_prices']} of {len(report['matches'])} have odds.{kinds}{follow}"


def full(client, root, queue, book, scope, known, minutes, title=None):
    if not (root / "check.json").exists() or not json.loads((root / "check.json").read_text())["with_player_prices"]:
        raise bf.Stop("Full run refused: no check with player prices yet")
    said = root / "notify.json"   # new matches in a finished batch: its "done" message may go out again
    if said.exists():
        state = json.loads(said.read_text())
        state["done"] = [b for b in state.get("done", []) if b in queue and all(bf.raw_path(root, b, r).exists() for r in queue[b])]
        said.write_text(json.dumps(state, indent=1))
    end, stopped, failed, fresh = time.monotonic() + minutes * 60, None, defaultdict(int), 0
    try:
        for batch in queue:
            for row in queue[batch]:
                if time.monotonic() > end:
                    break
                state = pull(client, root, batch, row, book, scope, known)[1]
                fresh += state == "pulled"
                failed[batch] += state == "failed"
    except bf.Stop as why:
        stopped = str(why)
    if not stopped and not fresh and sum(failed.values()):
        stopped = f"{sum(failed.values())} matches keep failing, nothing new was read"
    batches = {}
    for batch in queue:
        have = sum(bf.raw_path(root, batch, r).exists() for r in queue[batch])
        batches[batch] = {"listed": len(queue[batch]), "pulled": have, "failed": failed[batch], "pending": len(queue[batch]) - have}
    progress = {"batches": batches, "updatedAt": bf.utc_now().isoformat(timespec="seconds"), "stopped": stopped,
                "telegram": {"title": title or f"OddsPapi {book}", "labels": {b: LABELS[b] for b in queue},
                             "done_notes": {b: "" for b in queue}}}
    (root / "progress.json").write_text(json.dumps(progress, indent=1), encoding="utf-8")
    return progress


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--props", required=True, help="prices/oddspapi-props in the archive checkout")
    ap.add_argument("--out", required=True, help="prices/oddspapi-extra in the archive checkout")
    ap.add_argument("--book", required=True)
    ap.add_argument("--mode", choices=("check", "full", "auto"), required=True)
    ap.add_argument("--set", dest="what", choices=tuple(TITLES), default="main")
    ap.add_argument("--minutes", type=float, default=10.0)
    args = ap.parse_args(argv)
    key = os.environ.get("ODDSPAPI_API_KEY", "").strip()
    if not key:
        sys.exit("Missing configuration")
    if not re.fullmatch(r"[a-z0-9.\-]{3,30}", args.book):
        sys.exit("Bookmaker name not accepted")
    client = bf.Client(key)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    names = out / "bookmakers.json"
    try:
        if not names.exists():
            status, body = client.get("/bookmakers", bf.GAP_LIST)
            if status != 200:
                raise bf.Stop(f"Bookmaker list not read ({status})")
            names.write_text(json.dumps(bf.as_rows(body) or (body or {}).get("bookmakers") or []), encoding="utf-8")
        book = slug_for(args.book, json.loads(names.read_text(encoding="utf-8")))
        root = out / book if args.what == "main" else out / book / args.what
        root.mkdir(parents=True, exist_ok=True)
        title = f"OddsPapi {book}{TITLES[args.what]}"
        catalogue = bf.as_rows(bf.read_gz(Path(args.props) / "lists" / "markets-10.json.gz")["body"])
        scope, cat = scope_of(catalogue, args.what), pb.outcome_index(catalogue)
        known = {str(r["marketId"]) for r in catalogue if r.get("marketId") is not None}
        fresh = {"topup": new_matches, "leagues": league_matches}.get(args.what)
        queue = fresh(client, out, bf.utc_now().date()) if fresh else listed(args.props)
        passed = (root / "check.json").exists() and json.loads((root / "check.json").read_text())["with_player_prices"]
        if args.mode == "check" or (args.mode == "auto" and not passed):
            report = check(client, root, queue, book, scope, known, cat)
            print(json.dumps({k: report[k] for k in ("book", "with_player_prices", "summary")}, indent=1))
            go = args.mode == "auto" and report["with_player_prices"]
            tell(check_line(report, title, "" if args.mode == "check" else " Full run starts now." if go else " No full run."))
            if not go:
                return
        progress = full(client, root, queue, book, scope, known, args.minutes, title)
    except bf.Stop as why:
        sys.exit(f"Stopped: {why}")
    print(json.dumps(progress["batches"]))
    if progress["stopped"]:
        sys.exit(f"Stopped: {progress['stopped']}")


if __name__ == "__main__":
    main()
