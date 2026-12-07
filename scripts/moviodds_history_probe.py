"""How far back do MoviOdds' saved Bet365 closing prices go, and which market groups do they hold?

Read-only and small: for each chosen date it lists finished soccer matches, takes one from a top league and
counts that match's closing prices by market group. Prints group names, ids and counts only.
"""
import json
import os
import sys
import time

import requests

BASE = "https://moviodds.com"
TOP = ("england premier league", "italy serie a", "spain la liga", "germany bundesliga", "france ligue 1")
PLAYER_WORDS = ("player", "goalscorer", "scorer", "saves", "shots", "assist", "tackle", "foul", "card", "booked")
DEFAULT_DATES = "2026-12-05,2026-11-29,2026-10-31,2026-10-17,2026-10-03,2026-09-26,2026-09-19"


def group_counts(closing):
    counts = {}
    for sel in (closing or {}).get("selections") or []:
        row = counts.setdefault(str(sel.get("group_id")), {"name": sel.get("group_name"), "selections": 0, "with_closing_price": 0})
        row["selections"] += 1
        row["with_closing_price"] += bool((sel.get("pre_close") or {}).get("odds_dec"))
    return counts


def history_counts(history):
    counts = {}
    seen = {}
    for point in (history or {}).get("points") or []:
        gid, ts = str(point.get("group_id")), str(point.get("ts"))
        row = counts.setdefault(gid, {"name": point.get("group_name"), "points": 0, "selections": 0, "first": ts, "last": ts})
        row["points"] += 1
        row["first"], row["last"] = min(row["first"], ts), max(row["last"], ts)
        seen.setdefault(gid, set()).add(point.get("sel_id"))
        row["selections"] = len(seen[gid])
    return counts


def pick(rows):
    return next((r for r in rows or [] if any(str(r.get("league") or "").lower().startswith(name) for name in TOP)), None)


def player_groups(counts):
    return {gid: row for gid, row in counts.items() if any(word in str(row.get("name") or "").lower() for word in PLAYER_WORDS)}


PROP_WORDS = ("shot", "foul", "tackle", "card", "booked", "pass", "offside")
PROP_IDS = ("50920", "50921")


def prop_lines(closing):
    """One short line per player shots, fouls, tackles, cards or passes group: counts and one priced example."""
    groups = {}
    for sel in (closing or {}).get("selections") or []:
        gid, name = str(sel.get("group_id")), str(sel.get("group_name") or "")
        if gid not in PROP_IDS and not any(word in name.lower() for word in PROP_WORDS):
            continue
        row = groups.setdefault(gid, {"name": name, "selections": 0, "priced": 0, "example": ""})
        row["selections"] += 1
        price = (sel.get("pre_close") or {}).get("odds_dec")
        if price:
            row["priced"] += 1
            row["example"] = row["example"] or f"{sel.get('line')} | {sel.get('side')} @ {price}"
    lines = [f"{gid} {row['name']}: {row['selections']} selections, {row['priced']} with a closing price; e.g. {row['example'] or 'none priced'}"
             for gid, row in sorted(groups.items(), key=lambda item: item[1]["name"])]
    return lines or ["no player shots, fouls, tackles, cards or passes groups"]


def live_lines(board):
    """One line per market group on the live board: prices and matches, top leagues first."""
    groups = {}
    for match in (board or {}).get("matches") or []:
        top = any(str(match.get("league") or "").lower().startswith(name) for name in TOP)
        for quote in match.get("quotes") or []:
            gid = str(quote.get("group_id"))
            row = groups.setdefault(gid, {"name": quote.get("group_name"), "all": 0, "all_matches": set(), "top": 0, "top_matches": set(), "example": ""})
            row["all"] += 1
            row["all_matches"].add(match.get("id"))
            if top:
                row["top"] += 1
                row["top_matches"].add(match.get("id"))
                row["example"] = row["example"] or f"{match.get('home')} v {match.get('away')} | {quote.get('line')} | {quote.get('side')} @ {quote.get('odds_dec')}"
    lines = [f"{gid} {row['name']}: {row['top']} prices on {len(row['top_matches'])} top-league matches ({row['all']} prices on {len(row['all_matches'])} matches in all); "
             f"e.g. {row['example'] or 'no top-league match'}" for gid, row in sorted(groups.items())]
    return lines or ["no prices returned for the requested groups"]


def main():
    key = (os.environ.get("MOVIODDS_API_KEY") or "").strip()
    if not key:
        sys.exit("No MoviOdds key in the environment")
    http = requests.Session()
    http.headers.update({"X-API-Key": key, "Accept-Encoding": "gzip", "User-Agent": "IlMargineResearch/1.0"})

    def get(path, **params):
        time.sleep(1.5)
        try:
            reply = http.get(BASE + path, params=params, timeout=30, allow_redirects=False)
        except requests.RequestException as problem:
            print(f"{path}: {type(problem).__name__}")
            return None
        print(f"{path} {json.dumps({k: v for k, v in params.items()})}: HTTP {reply.status_code}, {len(reply.content)} bytes")
        if reply.status_code != 200:
            print(f"{path}: answer says {' '.join(reply.text.split())[:300]}")
        try:
            return reply.json() if reply.status_code == 200 else None
        except ValueError:
            return None

    for groups in [g.strip() for g in (os.environ.get("LIVE_GROUPS") or "").split(";") if g.strip()]:
        board = get("/odds", sport="soccer", groups=groups, links="1", site="com") or {}
        matches = board.get("matches") or []
        notes = {k: (v if isinstance(v, (str, int, float, bool)) or v is None else type(v).__name__) for k, v in board.items() if k != "matches"}
        first = next((m for m in matches if any(str(m.get("league") or "").lower().startswith(name) for name in TOP)), {})
        print(f"LIVE {groups}: {len(matches)} matches, {sum(len(m.get('quotes') or []) for m in matches)} prices; answer notes {json.dumps(notes)[:500]}")
        print(f"LIVE {groups}: first top-league match {first.get('home')} v {first.get('away')} {first.get('kickoff') or first.get('start') or ''} group status {json.dumps(first.get('group_status'))[:300]}")
        for line in live_lines(board):
            print(f"LIVE {groups}: {line}")
    for date in [d.strip() for d in (os.environ.get("DATES") or DEFAULT_DATES).split(",") if d.strip()]:
        results = get("/results", sport="soccer", date=date)
        rows = results if isinstance(results, list) else (results or {}).get("results") or (results or {}).get("data") or []
        match = pick(rows)
        print(f"{date}: {len(rows)} finished matches listed; top-league match found: {bool(match)}")
        if not match:
            if isinstance(results, dict):
                print(f"{date}: answer keys {sorted(results)[:12]}")
            continue
        print(f"{date}: {match.get('league')} | {match.get('home')} v {match.get('away')}")
        closing = get("/closing", fi=match.get("fixture_id")) or get("/closing", fi=match.get("fixture_id"), site="com")
        counts = group_counts(closing)
        if not counts:
            history = get("/history", fi=match.get("fixture_id"), limit=50000)
            points = history_counts(history)
            print(f"{date}: price history groups={len(points)} points={sum(r['points'] for r in points.values())} "
                  f"truncated={(history or {}).get('truncated')} match ids={str((history or {}).get('fixture_ids'))[:80]}")
            print(f"{date}: history player groups {json.dumps(player_groups(points), ensure_ascii=False)[:1800]}")
            print(f"{date}: history group names {json.dumps(sorted(str(r['name']) for r in points.values()), ensure_ascii=False)[:1500]}")
        priced = sum(row["with_closing_price"] for row in counts.values())
        print(f"{date}: closed={(closing or {}).get('closed')} kickoff={(closing or {}).get('kickoff_utc')} "
              f"groups={len(counts)} selections={sum(r['selections'] for r in counts.values())} with closing price={priced}")
        print(f"{date}: player groups {json.dumps(player_groups(counts), ensure_ascii=False)[:1800]}")
        for line in prop_lines(closing):
            print(f"{date}: PROPS {line}")
        main_lines = {gid: row for gid, row in counts.items() if any(w in str(row['name']).lower() for w in ("full time result", "goals over", "match goals", "asian handicap", "goal line", "team goals", "team total"))}
        print(f"{date}: main groups {json.dumps(main_lines, ensure_ascii=False)[:900]}")


if __name__ == "__main__":
    main()
