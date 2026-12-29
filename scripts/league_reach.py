"""One look at whether player bets are possible in more leagues: past odds, today's Grosvenor odds and player stats.

Started by hand. For each league it reads three played matches at OddsPapi (one metered call per league for the match
list), Grosvenor's open matches, and three matches a season in our stats feed. Prints counts only: never a key, a name
or an address. It saves nothing and changes nothing.
"""
import json
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import oddspapi_backfill as bf
import oddspapi_extra_book as eb
import oddspapi_props_backfill as pb

# league: OddsPapi id and a word its name must hold, our stats feed's id, Grosvenor's path
LEAGUES = {
    "Championship": (18, "championship", 12, "england/the_championship"),
    "Serie B": (53, "serie b", 100, "italy/serie_b"),
    "LaLiga 2": (54, "laliga 2", 38, "spain/la_liga_2"),
    "2. Bundesliga": (44, "bundesliga", 94, "germany/2__bundesliga"),
    "Eredivisie": (37, "eredivisie", 10, "netherlands/eredivisie"),
    "Brazil Serie A": (325, "brasileir", 9, "brazil/brasileirao_serie_a"),
}
FIELDS = {"total_shots": "shots", "shots_on_target": "shots on target", "fouls": "fouls", "was_fouled": "fouls won",
          "total_tackle": "tackles", "saves": "saves", "yellow_card": "cards"}
SEASONS = (("2026/27", "2026-08-15", "2026-12-28"), ("2025/26", "2025-08-15", "2026-05-20"), ("2024/25", "2024-08-15", "2025-05-20"))
MATCHES = 3
WHOLE_MATCH = ("(result)", "(fulltime)")   # the provider uses the first for shots and fouls, the second for scorers


def spread(rows, n=MATCHES):
    return [rows[round(i * (len(rows) - 1) / (n - 1))] for i in range(n)] if len(rows) > n else list(rows)


def safe(work, *args):
    """The answer, or only the kind of failure: a message could hold an address."""
    try:
        return work(*args)
    except bf.Stop as why:
        return {"stopped": str(why)}          # our own words, never an address
    except Exception as why:  # noqa: BLE001 - one league or book must not hide the others
        return {"failed": type(why).__name__}


def played(rows, tournament, word):
    good = [r for r in rows if r.get("fixtureId") and r.get("statusId") == 2 and r.get("tournamentId") == tournament
            and word in str(r.get("tournamentName") or r.get("tournamentSlug") or word).lower().replace("-", " ")]
    return sorted(good, key=lambda r: str(r.get("startTime")))


def kinds(look):
    """Player markets with a real price before kick-off: [players, hours before kick-off of the first price]."""
    return {k.split(" (")[0]: [m["players"], m["first_active_hours_before"]] for k, m in look.items()
            if m["first_active_hours_before"] is not None and k.endswith(WHOLE_MATCH)}


def past_odds(client, catalogue, book, matches, temp):
    scope, cat = eb.scope_of(catalogue, "topup"), pb.outcome_index(catalogue)
    known = {str(r["marketId"]) for r in catalogue if r.get("marketId") is not None}
    out = []
    for m in matches:
        row = {"fixtureId": m["fixtureId"], "startTime": m["startTime"], "trueStartTime": m.get("trueStartTime")}
        doc, state = eb.pull(client, Path(temp) / book, "x", row, book, scope, known)
        out.append({"day": str(m["startTime"])[:10], **(kinds(eb.look(doc, cat)) if doc else {"state": state})})
    return out


def grosvenor(feed, path):
    events = [e["event"] for e in (feed.get(f"listView/football/{path}.json") or {}).get("events", [])]
    events = [e for e in events if e.get("homeName") and e.get("awayName")]
    found, asked = Counter(), events[:6]
    for e in asked:
        found.update({kind for kind, _, _ in feed.overs(feed.get(f"betoffer/event/{e['id']}.json") or {})})
    return {"listed": len(events), "asked": len(asked), "with": dict(sorted(found.items()))}


def stats_of(docs):
    players = [p for p in (docs.get("player-stats") or {}).get("player_stats") or [] if (p.get("minutes_played") or 0) > 0]
    teams = docs.get("lineups") or {}
    sides = [(teams.get("lineups") or {}).get(s) or {} for s in ("home", "away")]
    return {"players": len(players), "missing": [label for key, label in FIELDS.items() if not players or all(p.get(key) is None for p in players)],
            "official_teams": teams.get("lineup_status") == "confirmed" and all(len(s.get("players") or []) == 11 for s in sides),
            "formation": all(s.get("formation") for s in sides)}


def season(collect, feed, league, start, end):
    matches = collect.fixtures(feed, league, start, end)
    return {"played": len(matches), "looked_at": [
        {"day": m["event_date"][:10], **stats_of({part: feed.get(f"/api/v2/events/{m['id']}/{part}/") for part in ("player-stats", "lineups")})}
        for m in spread(matches)]}


def main():
    archive = Path(sys.argv[1])
    sys.path[:0] = [str(archive / "models/history"), str(archive / "models/props5-paper")]
    import collect
    import feed as grosvenor_feed
    books = [b.strip() for b in os.environ["BOOKS"].split(",") if b.strip()]
    client = bf.Client(os.environ["ODDSPAPI_API_KEY"].strip())
    status, account = client.get("/account", bf.GAP_LIST)
    left = pb.allowance(account) if status == 200 else 0
    if left - len(LEAGUES) < bf.KEEP:
        raise SystemExit("Too few metered calls left")
    print(json.dumps({"metered_calls_left": left}))
    catalogue = bf.as_rows(bf.read_gz(archive / "prices/oddspapi-props/lists/markets-10.json.gz")["body"])
    stats = collect.Feed(collect.origin(), os.environ["FOOTBALL_CONTEXT_KEY"], 200)
    today = datetime.now(timezone.utc)
    window = {"from": f"{today - timedelta(days=45):%Y-%m-%d}T00:00:00Z", "to": f"{today:%Y-%m-%d}T00:00:00Z"}
    with tempfile.TemporaryDirectory() as temp:
        for name, (tournament, word, league, path) in LEAGUES.items():
            status, body = client.get("/fixtures", bf.GAP_LIST, tournamentId=tournament, statusId=2, **window)
            rows = bf.as_rows(body) if status == 200 else []
            matches = played(rows, tournament, word)
            print(json.dumps({"league": name, "list_status": status, "listed": len(rows), "played": len(matches),
                              "called": sorted({str(r.get("tournamentName") or r.get("tournamentSlug")) for r in rows})[:3]}, ensure_ascii=False))
            for book in books:
                print(json.dumps({"league": name, "book": book, "past_odds": safe(past_odds, client, catalogue, book, spread(matches), temp)}))
            print(json.dumps({"league": name, "grosvenor_now": safe(grosvenor, grosvenor_feed, path)}))
            for label, start, end in SEASONS:
                print(json.dumps({"league": name, "season": label, "stats": safe(season, collect, stats, league, start, end)}), flush=True)


if __name__ == "__main__":
    main()
