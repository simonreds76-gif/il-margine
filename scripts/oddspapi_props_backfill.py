"""OddsPapi player props price history (one paid month) into the private archive, one gzip file per fixture.

Books: Bet365, Paddy Power, Ladbrokes, in one call per fixture. Markets: player shots, shots on target, tackles,
fouls committed, goalkeeper saves (every period the provider lists), plus team and match shots and corners.
Every price change before kick-off is kept with its time; records at or after kick-off are counted, not kept.

Order: top five leagues 2026/27, then the Champions League 2026/27, then January to May 2026.
Mode pilot: five fixtures spread over the season (three inside August to November, two after 13 December, so the
two late ones stay outside the blind test's forecasts), each checked for props present, line and price order,
player links by ID, first price time and quotes after kick-off. Mode full runs only after a pilot report exists.
Nothing here is scored, and no results are read. Prints counts only, never the key, a name or a URL.
"""
import argparse
import csv
import json
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import requests

import oddspapi_backfill as bf
import oddspapi_backfill_map as fm

BOOKS = (("bet365", "paddypower", "ladbrokes"),)
PLAYER_WORDS = ("shot", "tackle", "foul", "save")   # player shots, shots on target, tackles, fouls committed, saves
TEAM_WORDS = ("shot", "corner")
TOP5 = ("premier-league", "serie-a", "laliga", "bundesliga", "ligue-1")
SEASON_START, JAN_MAY_END = "2026-07-01", "2026-06-01"
SAVED_LISTS_END = date(2026, 12, 16)          # the football backfill's saved lists run to this date
BLIND_END = "2026-12-14"                       # blind forecasts run to 13 Dec; late pilot picks come after it
PILOT_WINDOWS = (("2026-08-20", "2026-09-15"), ("2026-09-15", "2026-10-20"), ("2026-10-20", "2026-11-20"))
BATCHES = ("top5-2026-27", "ucl-2026-27", "jan-may-2026")
KINDS = ("shots", "shotsongoal", "tackles", "foulscommitted")   # the four Bet365 player markets reported per match
V5 = "https://v5.oddspapi.io/en"
GAP_PLAYERS = 1.2   # seconds between player-name lookups (cross-check list only, never the link)
LABELS = {"pilot": "Props pilot", "top5-2026-27": "Top five 2026/27", "ucl-2026-27": "Champions League 2026/27",
          "jan-may-2026": "January to May 2026"}

README = """# OddsPapi player props price history (private)

One paid OddsPapi month. Bet365, Paddy Power and Ladbrokes, one call per fixture.
- raw/<batch>/<YYYY-MM>/<fixtureId>.json.gz: the provider's own records (createdAt, price, limit, active) for player
  shots, shots on target, tackles, fouls committed and goalkeeper saves (every period listed), plus team and match
  shots and corners. Player markets are keyed by the provider's player id. Only records before kick-off are kept
  (cutoff in the file: true start, else scheduled); later records are counted per book.
- pilot/report.json and report.md: the five-fixture check before the full run.
- fixtures/<batch>.csv, index/<batch>.jsonl, progress.json: what was listed and pulled.
Nothing here is joined to results. Keep the data private.

## Known faults (do not use these prices)
- Paddy Power players-foulscommitted 1+ is not the real price: it matched our own Paddy Power captures only 37% of
  the time (median 1.53 against 1.36 in our captures; found 22 Dec 2026). Its 2+ and 3+ lines matched about 91%.
  The raw files are kept as received and were not re-pulled; leave the 1+ line out of any test.
- Bet365 playertotals-shots and playertotals-shotsongoal (over/under) in Aug to Oct 2026 are one snapshot about two
  minutes before kick-off, with prices out of order. Use the players-* "1+, 2+" ladders for Bet365.
- Player ids are OddsPapi's own, not Sofascore ids. Never link players by equal numbers. players/oddspapi-players.json
  is a cross-check list only.
"""


def props_scope(catalogue):
    """Market ids to keep: the five player prop types (all periods), and team or match shots and corners."""
    out = set()
    for r in catalogue:
        kind = str(r.get("marketType") or "").lower()
        if r.get("marketId") is None:
            continue
        if r.get("playerProp"):
            if any(w in kind for w in PLAYER_WORDS):
                out.add(str(r["marketId"]))
        elif any(w in kind for w in TEAM_WORDS):
            out.add(str(r["marketId"]))
    return out


def scope_for(raw, scope, known):
    """Scope for one fixture: the wanted markets plus any market id the catalogue does not list (kept, counted)."""
    seen = {m for body in ((raw or {}).get("bookmakers") or {}).values() for m in ((body or {}).get("markets") or {})}
    unknown = sorted(seen - set(known))
    return set(scope) | set(unknown), unknown


def outcome_index(catalogue):
    out = {}
    for r in catalogue:
        for o in r.get("outcomes") or []:
            out[str(o["outcomeId"])] = {"type": str(r.get("marketType") or ""), "line": float(r.get("handicap") or 0),
                                        "period": str(r.get("period") or ""), "side": str(o.get("outcomeName") or "").lower(),
                                        "player": bool(r.get("playerProp"))}
    return out


def _start(r):
    return str(r.get("startTime") or "")


def queue(rows):
    """{batch: fixtures in kick-off order}, in the agreed batch order. A fixture appears once."""
    seen, out = set(), {b: [] for b in BATCHES}
    for r in sorted(rows, key=_start):
        if r["fixtureId"] in seen:
            continue
        seen.add(r["fixtureId"])
        s, g = _start(r), r.get("group")
        if s >= SEASON_START and g in TOP5:
            out["top5-2026-27"].append(r)
        elif s >= SEASON_START and g == "champions-league":
            out["ucl-2026-27"].append(r)
        elif s < JAN_MAY_END and (g in TOP5 or g == "champions-league"):
            out["jan-may-2026"].append(r)
    return out


def pilot_pick(rows):
    """Five top-five fixtures: the earliest in each of three windows (a Premier League one when there is one),
    then the earliest and the latest after the blind forecasts end (the latest a Premier League one if possible)."""
    top = sorted((r for r in rows if r.get("group") in TOP5), key=_start)
    picks = []
    for a, b in PILOT_WINDOWS:
        inside = [r for r in top if a <= _start(r) < b]
        pl = [r for r in inside if r["group"] == "premier-league"]
        if inside:
            picks.append((pl or inside)[0])
    late = [r for r in top if _start(r) >= BLIND_END]
    if late:
        picks.append(late[0])
        pl = [r for r in late if r["group"] == "premier-league" and r is not late[0]]
        last = (pl or late[1:])[-1:] if len(late) > 1 else []
        picks += last
    return picks


def allowance(account):
    subs = [s for s in (account or {}).get("subscriptions", []) if s.get("is_active") and bf.FOOTBALL_SPORT in (s.get("sport_ids") or [])]
    if not subs:
        raise bf.Stop("No active football plan on the account")
    best = max(subs, key=lambda s: int(s["request_limit"]) - int(s["request_count"]))
    return int(best["request_limit"]) - int(best["request_count"])


def bet365_markets(doc, cat):
    """Which of the four player markets Bet365 priced (an active price before kick-off) in this file."""
    found = set()
    for market in (((doc.get("bookmakers") or {}).get("bet365") or {}).get("markets") or {}).values():
        for oid, outcome in (market.get("outcomes") or {}).items():
            c = cat.get(oid)
            if not c or not c["player"]:
                continue
            kind = c["type"].split("-", 1)[-1]
            if kind in KINDS and any(e.get("active") and (e.get("price") or 0) > 1.0
                                     for entries in (outcome.get("players") or {}).values() for e in entries):
                found.add(kind)
    return sorted(found)


def player_ids(doc):
    ids = {pid for body in (doc.get("bookmakers") or {}).values() for market in (body.get("markets") or {}).values()
           for outcome in (market.get("outcomes") or {}).values() for pid in (outcome.get("players") or {}) if pid != "0"}
    return sorted(ids, key=lambda x: int(x) if x.isdigit() else 0)


def batch_summary(root, batch, rows, index, cat):
    """Matches pulled, matches with no Bet365 price for each of the four player markets, failed pulls."""
    pulled, missing, failed = 0, {k: 0 for k in KINDS}, []
    for r in rows:
        rec = index.get(r["fixtureId"]) or {}
        path = bf.raw_path(root, batch, r)
        if path.exists():
            pulled += 1
            have = rec.get("bet365")
            if have is None:
                have = bet365_markets(bf.read_gz(path), cat)
            for k in KINDS:
                missing[k] += k not in have
        elif not bf.retry_allowed(rec):
            failed.append({"fixture": r["fixtureId"], "http": rec.get("http")})
    return {"listed": len(rows), "pulled": pulled, "no_bet365": missing, "failed": failed}


def summary_line(out):
    m = out["no_bet365"]
    return (f"{out['pulled']} pulled, {len(out['failed'])} failed. No Bet365 player shots {m['shots']}, "
            f"shots on target {m['shotsongoal']}, tackles {m['tackles']}, fouls {m['foulscommitted']}.")


def save_players(key, root, ids, budget, chunk=50):
    """Provider player names for ids not yet saved (cross-check only, never used to link). Returns names added."""
    file = Path(root) / "players" / "oddspapi-players.json"
    data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"players": {}, "not_found": []}
    have = set(data["players"]) | set(data["not_found"])
    todo = [i for i in ids if i not in have]
    added = calls = 0
    for start in range(0, len(todo), chunk):
        if calls >= budget:
            break
        part = todo[start:start + chunk]
        time.sleep(GAP_PLAYERS)
        try:
            r = requests.get(V5 + "/players", params={"playerIds": ",".join(part)}, headers={"X-API-Key": key}, timeout=60)
            status = r.status_code
        except requests.RequestException:
            status = "no_status"
        calls += 1
        if status != 200:
            break
        try:
            body = r.json()
        except ValueError:
            break
        got = {str(p.get("playerId")): {"name": p.get("playerName"), "slug": p.get("playerSlug")} for p in bf.as_rows(body) if p.get("playerId")}
        data["players"].update(got)
        data["not_found"] += [i for i in part if i not in got]
        added += len(got)
    if calls:
        data["updatedAt"] = bf.utc_now().isoformat(timespec="seconds")
        data["note"] = "OddsPapi's own player list. Cross-check only: never link players by these ids or names."
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return added


def pull(client, root, batch, row, scope, known, cat=None):
    """One call, three books. Keeps the wanted markets and any market the catalogue does not list."""
    path = bf.raw_path(root, batch, row)
    if path.exists():
        return {"fixture": row["fixtureId"], "status": "already"}
    status, body = client.get("/historical-odds", bf.GAP_HISTORY, fixtureId=row["fixtureId"], bookmakers=",".join(BOOKS[0]))
    if status == 404:
        body = {"bookmakers": {}}
    elif status != 200:
        return {"fixture": row["fixtureId"], "status": "failed", "http": str(status)}
    cut = row.get("trueStartTime") or row.get("startTime")
    fixture_scope, unknown = scope_for(body, scope, known)
    kept, stats = bf.trim({"fixtureId": row["fixtureId"], "bookmakers": (body or {}).get("bookmakers") or {}}, cut, fixture_scope)
    doc = {"fixtureId": row["fixtureId"], "fetchedAt": bf.utc_now().isoformat(timespec="seconds"), "books_requested": list(BOOKS[0]),
           "cutoff": cut, "cutoff_source": "trueStartTime" if row.get("trueStartTime") else "startTime",
           "no_history": status == 404, "unknown_markets": unknown, "counts": stats, "bookmakers": kept["bookmakers"]}
    bf.write_gz(path, doc)
    return {"fixture": row["fixtureId"], "status": "pulled", "books": sorted(b for b, v in stats.items() if v["kept"]),
            "kept": sum(v["kept"] for v in stats.values()), "in_play_dropped": sum(v["in_play_dropped"] for v in stats.values()),
            "unknown_markets": len(unknown),
            **({"bet365": bet365_markets(kept, cat), "players": player_ids(kept)} if cat is not None else {})}


def pilot_done(root):
    return (Path(root) / "pilot" / "report.json").exists()


def check_fixture(doc, cat, people, fixture_imcs):
    """Props present per book, ladder order, player links by id, first price time, quotes at or after kick-off."""
    cutoff = bf.when(doc.get("cutoff")) if doc.get("cutoff") else None
    out = {"fixture": doc.get("fixtureId"), "cutoff": doc.get("cutoff"), "counts": doc.get("counts", {}), "books": {},
           "after_kickoff": 0, "unknown_markets": len(doc.get("unknown_markets") or [])}
    players, ladders = set(), defaultdict(dict)
    for book, body in (doc.get("bookmakers") or {}).items():
        markets, first, first_active = Counter(), {}, {}
        inactive = starts_inactive = 0
        for market in (body.get("markets") or {}).values():
            for oid, outcome in (market.get("outcomes") or {}).items():
                c = cat.get(oid)
                if not c:
                    continue
                for pid, entries in (outcome.get("players") or {}).items():
                    stamps = sorted(e["createdAt"] for e in entries if e.get("createdAt"))
                    if not stamps:
                        continue
                    if cutoff is not None:
                        out["after_kickoff"] += sum(1 for s in stamps if bf.when(s) >= cutoff)
                    first[c["type"]] = min(first.get(c["type"], stamps[0]), stamps[0])
                    ordered = sorted(entries, key=lambda e: e.get("createdAt") or "")
                    inactive += sum(1 for e in ordered if not e.get("active"))
                    starts_inactive += not ordered[0].get("active")
                    live = [e["createdAt"] for e in ordered if e.get("active") and e.get("price") and e["price"] > 1.0]
                    if live:
                        first_active[c["type"]] = min(first_active.get(c["type"], live[0]), live[0])
                    if c["player"]:
                        players.add(pid)
                        if c["side"] == "over":
                            standing = [e for e in sorted(entries, key=lambda e: e["createdAt"])
                                        if cutoff is None or bf.when(e["createdAt"]) < cutoff]
                            if standing and standing[-1].get("active") and standing[-1].get("price"):
                                ladders[(book, c["type"], c["period"], pid)][c["line"]] = standing[-1]["price"]
                if c["player"]:
                    markets[c["type"]] += 1
        hours = {k: round((cutoff - bf.when(v)).total_seconds() / 3600, 1) for k, v in first_active.items()} if cutoff else {}
        out["books"][book] = {"player_markets": dict(markets), "first_price": first, "first_active_price": first_active,
                              "first_active_hours_before": hours, "inactive_records": inactive,
                              "series_starting_inactive": starts_inactive}
    linked = [p for p in players if p in people]
    out["players"] = {"seen": len(players), "linked_by_id": len(linked),
                      "linked_and_in_this_match": sum(1 for p in linked if people[p]["clubs"] & set(fixture_imcs))}
    checked = bad = 0
    for ladder in ladders.values():
        if len(ladder) < 2:
            continue
        checked += 1
        prices = [ladder[k] for k in sorted(ladder)]
        bad += any(b < a for a, b in zip(prices, prices[1:]))
    out["ladder"] = {"checked": checked, "out_of_order": bad}
    return out


def people_index(path):
    """Provider player id (tested as the Sofascore id, which our identity map keeps as statshub) -> our player."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = raw.get("players", raw) if isinstance(raw, dict) else raw
    rows = rows.values() if isinstance(rows, dict) else rows
    out = {}
    for r in rows:
        sid = (r.get("ids") or {}).get("statshub")
        if sid:
            out[str(sid)] = {"imp": r.get("id"), "clubs": {c.get("club") for c in r.get("clubs") or [] if c.get("club")}}
    return out


def load_fixtures(saved_lists, lists, today):
    """Saved football lists (to 16 Dec) plus one new metered list per league from 16 Dec to today."""
    rows, held = [], {}
    for league, (tid, _) in bf.FOOTBALL_LEAGUES.items():
        file = Path(saved_lists) / "football" / f"{league}.json.gz"
        if file.exists():
            rows += [dict(r, group=league) for r in bf.as_rows(bf.read_gz(file)["body"]) if r.get("statusId") == 2 and r.get("tournamentId") == tid]
        else:
            held[league] = "saved list missing"
        if today > SAVED_LISTS_END:
            doc = lists.fetch(f"football/{league}-{SAVED_LISTS_END}_{today}.json.gz", "/fixtures", tournamentId=tid, statusId=2,
                              **{"from": f"{SAVED_LISTS_END}T00:00:00Z", "to": f"{today}T00:00:00Z"})
            if doc is None:
                held[league + "-new"] = "new list not read"
            else:
                rows += [dict(r, group=league) for r in bf.as_rows(doc["body"]) if r.get("statusId") == 2 and r.get("tournamentId") == tid]
    return rows, held


def team_links(rows, pitchapi, clubs_path):
    """{fixtureId: set of our club ids} from the id-only football join; empty when a team is not linked."""
    ours = fm.load_pitchapi(Path(pitchapi))
    clubs = {(r.get("ids") or {}).get("pitchapi"): cid for cid, r in json.loads(Path(clubs_path).read_text()).items()
             if (r.get("ids") or {}).get("pitchapi")}
    odds = [{"fixtureId": r["fixtureId"], "group": r["group"], "startTime": r["startTime"],
             "participant1Id": r.get("participant1Id"), "participant2Id": r.get("participant2Id")} for r in rows]
    links = fm.link_participants(odds, ours)
    return {f["fixtureId"]: {x for x in (f["home_imc"], f["away_imc"]) if x} for f in fm.link_fixtures(odds, ours, links, clubs)}


def summarise(fixtures):
    """One line per check across the pilot fixtures."""
    ok = [f for f in fixtures if not f.get("error")]
    seen = sum(f["players"]["seen"] for f in ok)
    linked = sum(f["players"]["linked_by_id"] for f in ok)
    return {"pulled": len(ok), "of": len(fixtures),
            "with_player_props": {b: sum(1 for f in ok if f["books"].get(b, {}).get("player_markets")) for b in BOOKS[0]},
            "player_ids_seen": seen, "linked_by_id_share": round(linked / seen, 3) if seen else None,
            "linked_in_this_match": sum(f["players"]["linked_and_in_this_match"] for f in ok),
            "ladders_checked": sum(f["ladder"]["checked"] for f in ok), "ladders_out_of_order": sum(f["ladder"]["out_of_order"] for f in ok),
            "records_after_kickoff": sum(f["after_kickoff"] for f in ok),
            "inactive_records": sum(b.get("inactive_records", 0) for f in ok for b in f["books"].values()),
            "unknown_markets": sum(f.get("unknown_markets", 0) for f in ok)}


def write_md(report, path):
    lines = [f"# Props pilot, {report['at']} UK", "", f"Fixtures: {len(report['fixtures'])}. Nothing scored.", "",
             f"Summary: {report.get('summary')}", f"Catalogue: {report.get('catalogue')}. Requests left at start: {report.get('allowance_left_at_start')}.", ""]
    for f in report["fixtures"]:
        lines.append(f"## {f['fixture']} ({f['league']}, kick-off {f['kickoff']})")
        if f.get("error"):
            lines += [f"- not pulled: {f['error']}", ""]
            continue
        if not any(b["player_markets"] or b["first_price"] for b in f["books"].values()):
            lines.append("- no bookmaker returned any record in scope")
        for book, b in f["books"].items():
            lines.append(f"- {book}: player lines {b['player_markets'] or 'none'}; first ACTIVE price, hours before kick-off: {b['first_active_hours_before'] or 'none'}; inactive records {b['inactive_records']}, series starting inactive {b['series_starting_inactive']}")
        lines.append(f"- players: {f['players']}; ladders: {f['ladder']}; records after kick-off kept: {f['after_kickoff']}; market ids not in the catalogue (kept) {f['unknown_markets']}; file size {f['bytes']} bytes")
        lines.append("")
    lines.append(f"Estimated size of the full run: {report['estimate_mb']} MB for {report['listed']} fixtures.")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--saved-lists", required=True, help="prices/oddspapi-backfill/lists in the archive checkout")
    ap.add_argument("--identity", required=True, help="identity folder in the archive checkout")
    ap.add_argument("--pitchapi", required=True)
    ap.add_argument("--mode", choices=("pilot", "full"), required=True)
    ap.add_argument("--minutes", type=float, default=10.0)
    args = ap.parse_args()
    key = os.environ.get("ODDSPAPI_API_KEY", "").strip()
    if not key:
        sys.exit("Missing configuration")
    root = Path(args.out)
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text(README, encoding="utf-8")
    if args.mode == "full" and not pilot_done(root):
        sys.exit("Full run refused: no pilot report yet")
    client = bf.Client(key)
    status, account = client.get("/account", bf.GAP_LIST)
    left = allowance(account) if status == 200 else None
    account = None
    lists = bf.Lists(client, root, left)
    frozen = root / "lists" / "end-date.txt"
    today = date.fromisoformat(frozen.read_text().strip()) if frozen.exists() else bf.utc_now().date()
    if not frozen.exists():
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_text(str(today))
    rows, held = load_fixtures(args.saved_lists, lists, today)
    fresh = lists.fetch("markets-10.json.gz", "/markets", sportId=bf.FOOTBALL_SPORT)   # read on the paid plan
    catalogue = bf.as_rows((fresh or bf.read_gz(Path(args.saved_lists) / "markets-10.json.gz"))["body"])
    scope, cat = props_scope(catalogue), outcome_index(catalogue)
    known = {str(r["marketId"]) for r in catalogue if r.get("marketId") is not None}
    q = queue(rows)
    listed = sum(len(v) for v in q.values())
    stopped = None
    if args.mode == "pilot":
        imcs = team_links(rows, args.pitchapi, Path(args.identity) / "clubs.json")
        people = people_index(Path(args.identity) / "players.json")
        report = {"at": bf.utc_now().isoformat(timespec="seconds"), "listed": listed, "lists_held": held, "fixtures": []}
        sizes = []
        for row in pilot_pick(rows):
            batch = next(b for b, v in q.items() if row in v)
            bf.raw_path(root, batch, row).unlink(missing_ok=True)   # the pilot always reads its five fixtures afresh
            try:
                rec = pull(client, root, batch, row, scope, known)
            except bf.Stop as e:
                stopped = str(e)
                break
            entry = {"fixture": row["fixtureId"], "league": row["group"], "kickoff": row["startTime"], "batch": batch}
            path = bf.raw_path(root, batch, row)
            if rec["status"] not in ("pulled", "already") or not path.exists():
                entry["error"] = f"HTTP {rec.get('http')}"
            else:
                entry.update(check_fixture(bf.read_gz(path), cat, people, imcs.get(row["fixtureId"], set())))
                entry["bytes"] = path.stat().st_size
                sizes.append(entry["bytes"])
            report["fixtures"].append(entry)
        report["estimate_mb"] = round(sum(sizes) / len(sizes) * listed / 1e6) if sizes else None
        report["summary"] = summarise(report["fixtures"])
        report["catalogue"] = "read on the paid plan" if fresh else "saved 16 Dec copy (paid read failed)"
        report["allowance_left_at_start"] = left
        report["stopped"] = stopped
        (root / "pilot").mkdir(exist_ok=True)
        (root / "pilot" / "report.json").write_text(json.dumps(report, indent=1, default=sorted), encoding="utf-8")
        write_md(report, root / "pilot" / "report.md")
        progress = {"batches": {"pilot": {"listed": len(report["fixtures"]), "pulled": len(sizes),
                                          "failed": len(report["fixtures"]) - len(sizes), "pending": 0}}}
    else:
        done_notes = {}
        deadline = time.monotonic() + args.minutes * 60
        try:
            for batch in BATCHES:
                index = bf.load_index(root, batch)
                for row in q[batch]:
                    if time.monotonic() > deadline:
                        break
                    prior = index.get(row["fixtureId"]) or {}
                    if bf.raw_path(root, batch, row).exists() or not bf.retry_allowed(prior):
                        continue
                    rec = pull(client, root, batch, row, scope, known, cat)
                    if rec["status"] == "failed":
                        rec["attempts"] = prior.get("attempts", 0) + 1
                    rec["at"] = bf.utc_now().isoformat(timespec="seconds")
                    bf.append_index(root, batch, rec)
        except bf.Stop as e:
            stopped = str(e)
        seen, filled = set(), 0
        for batch in BATCHES:
            index = bf.load_index(root, batch)
            for row in q[batch]:
                path, rec = bf.raw_path(root, batch, row), index.get(row["fixtureId"]) or {}
                if not path.exists():
                    continue
                if "players" not in rec and filled < 300:
                    doc = bf.read_gz(path)
                    rec = {"fixture": row["fixtureId"], "status": "pulled", "bet365": bet365_markets(doc, cat),
                           "players": player_ids(doc), "at": bf.utc_now().isoformat(timespec="seconds"), "filled_later": True}
                    bf.append_index(root, batch, rec)
                    filled += 1
                seen |= set(rec.get("players") or [])
        if not stopped and left is not None:
            room = max(0, left - lists.spent - bf.KEEP - 50)
            save_players(key, root, sorted(seen, key=lambda x: int(x) if x.isdigit() else 0), budget=min(room, 200))
        progress, done_notes = {"batches": {}}, {}
        for batch in BATCHES:
            index = bf.load_index(root, batch)
            pulled = sum(1 for r in q[batch] if bf.raw_path(root, batch, r).exists())
            failed = sum(1 for r in q[batch] if not bf.raw_path(root, batch, r).exists() and not bf.retry_allowed(index.get(r["fixtureId"]) or {}))
            progress["batches"][batch] = {"listed": len(q[batch]), "pulled": pulled, "failed": failed, "pending": len(q[batch]) - pulled - failed}
            if progress["batches"][batch]["pending"] == 0 and q[batch]:
                summary = batch_summary(root, batch, q[batch], index, cat)
                (root / "summaries").mkdir(exist_ok=True)
                (root / "summaries" / f"{batch}.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
                done_notes[batch] = " " + summary_line(summary)
            (root / "fixtures").mkdir(exist_ok=True)
            with (root / "fixtures" / f"{batch}.csv").open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["fixtureId", "league", "startTime", "trueStartTime", "participant1Id", "participant2Id", "status"])
                for r in q[batch]:
                    st = "pulled" if bf.raw_path(root, batch, r).exists() else ("pending" if bf.retry_allowed(index.get(r["fixtureId"]) or {}) else "failed")
                    w.writerow([r["fixtureId"], r["group"], r.get("startTime"), r.get("trueStartTime"), r.get("participant1Id"), r.get("participant2Id"), st])
    progress.update(updatedAt=bf.utc_now().isoformat(timespec="seconds"), metered_calls_this_run=lists.spent,
                    allowance_left_at_start=left, lists_held=held, stopped=stopped,
                    telegram={"title": "OddsPapi props", "labels": {b: LABELS[b] for b in progress["batches"]},
                              "done_notes": {"pilot": " Report in prices/oddspapi-props/pilot/report.md; full run waits for Simone's go.",
                                             **(done_notes if args.mode == "full" else {})}})
    (root / "progress.json").write_text(json.dumps(progress, indent=1), encoding="utf-8")
    print(json.dumps({"mode": args.mode, "batches": progress["batches"], "metered": lists.spent, "stopped": stopped}))
    if stopped:
        sys.exit(2)


if __name__ == "__main__":
    main()
