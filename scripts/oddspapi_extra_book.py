"""Player props price history for ONE more bookmaker, for the matches the props backfill already listed.

Simone can swap a bookmaker in the paid OddsPapi month (22 Dec 2026). Mode check: five matches spread over the season,
and what the book really has (player markets, players, first active price). Mode full: every listed match; it runs only
after a check that found player prices. Saved apart, under <out>/<bookmaker>, so earlier files are never touched.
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
import oddspapi_props_backfill as pb

BATCHES = pb.BATCHES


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
    for row in spread(queue["top5-2026-27"]):
        doc, state = pull(client, root, "top5-2026-27", row, book, scope, known)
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


def full(client, root, queue, book, scope, known, minutes):
    if not (root / "check.json").exists() or not json.loads((root / "check.json").read_text())["with_player_prices"]:
        raise bf.Stop("Full run refused: no check with player prices yet")
    end, stopped, failed, fresh = time.monotonic() + minutes * 60, None, defaultdict(int), 0
    try:
        for batch in BATCHES:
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
    for batch in BATCHES:
        have = sum(bf.raw_path(root, batch, r).exists() for r in queue[batch])
        batches[batch] = {"listed": len(queue[batch]), "pulled": have, "failed": failed[batch], "pending": len(queue[batch]) - have}
    progress = {"batches": batches, "updatedAt": bf.utc_now().isoformat(timespec="seconds"), "stopped": stopped,
                "telegram": {"title": f"OddsPapi {book}", "labels": {b: pb.LABELS[b] for b in BATCHES},
                             "done_notes": {b: "" for b in BATCHES}}}
    (root / "progress.json").write_text(json.dumps(progress, indent=1), encoding="utf-8")
    return progress


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--props", required=True, help="prices/oddspapi-props in the archive checkout")
    ap.add_argument("--out", required=True, help="prices/oddspapi-extra in the archive checkout")
    ap.add_argument("--book", required=True)
    ap.add_argument("--mode", choices=("check", "full"), required=True)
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
        root = out / book
        root.mkdir(exist_ok=True)
        catalogue = bf.as_rows(bf.read_gz(Path(args.props) / "lists" / "markets-10.json.gz")["body"])
        scope, cat = pb.props_scope(catalogue), pb.outcome_index(catalogue)
        known = {str(r["marketId"]) for r in catalogue if r.get("marketId") is not None}
        queue = listed(args.props)
        if args.mode == "check":
            report = check(client, root, queue, book, scope, known, cat)
            print(json.dumps({k: report[k] for k in ("book", "with_player_prices", "summary")}, indent=1))
            return
        progress = full(client, root, queue, book, scope, known, args.minutes)
    except bf.Stop as why:
        sys.exit(f"Stopped: {why}")
    print(json.dumps(progress["batches"]))
    if progress["stopped"]:
        sys.exit(f"Stopped: {progress['stopped']}")


if __name__ == "__main__":
    main()
