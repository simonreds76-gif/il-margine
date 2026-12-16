"""One manual, read-only coverage check of OddsPapi's free price history.

Football: which UK and Italian books carry player prop and team prop histories, how many price
changes per line, and how far before kickoff the first price is. Tennis: whether Pinnacle and the
soft books have match price histories since January. Prints counts only and never the key.
A few metered list calls are used; the account allowance is checked first and the Atlas reserve kept.
"""
import gzip
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from oddspapi_probe import BASE, KEEP, remaining

METERED = 10
PREMIER_LEAGUE = 17
SOFT_UK = ("bet365", "williamhill", "paddypower", "skybet", "ladbrokes", "betfred", "coral", "unibet", "betvictor")
SOFT_IT = ("sisal.it", "snai.it", "goldbet.it", "lottomatica.it", "eurobet.it")
SHARP = ("pinnacle", "singbet", "sbobet")
# Fixture lists by sport must span under 10 days, so each event gets its own week.
TENNIS_WINDOWS = (("2026-01-24", "2026-02-01", "australian open"), ("2026-10-26", "2026-11-02", "paris"),
                  ("2026-10-19", "2026-10-26", "basel"), ("2026-11-09", "2026-11-16", "challenger"))
OUT = Path(os.environ.get("PROBE_OUT", "oddspapi-coverage"))


def as_rows(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("data", "fixtures", "tournaments", "bookmakers", "sports", "markets"):
            if isinstance(body.get(key), list):
                return body[key]
    return []


def pick(rows, words, id_key, name_key):
    """First row id per word, in the order of the words, no repeats."""
    chosen = []
    for word in words:
        for row in rows:
            name = str(row.get(name_key) or "").lower()
            if word in name and row.get(id_key) not in chosen:
                chosen.append(row.get(id_key))
                break
    return chosen


def atp_singles(rows, word, names=None):
    """Finished men's singles from the named event; no doubles, no women's events."""
    out = []
    for r in rows:
        name = str(r.get("tournamentName") or (names or {}).get(r.get("tournamentId")) or "").lower()
        players = str(r.get("participant1Name") or "") + str(r.get("participant2Name") or "")
        if (r.get("fixtureId") and r.get("statusId") == 2 and word in name and "doubles" not in name
                and "wta" not in name and "women" not in name and "/" not in players):
            out.append(r)
    return out


def _when(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def lines_report(raw, catalogue, kickoff):
    """Per bookmaker: market types, player prop types, players, price changes per line, time span before kickoff."""
    index = {str(r.get("marketId")): r for r in catalogue if isinstance(r, dict)}
    start = _when(kickoff)
    report = {}
    for slug, book in ((raw or {}).get("bookmakers") or {}).items():
        types, player_types, players, deepest, stamps, limits = {}, {}, set(), 0, [], False
        for market_id, market in ((book or {}).get("markets") or {}).items():
            row = index.get(str(market_id)) or {}
            kind = str(row.get("marketType") or "unknown")
            types[kind] = types.get(kind, 0) + 1
            if row.get("playerProp"):
                player_types[kind] = player_types.get(kind, 0) + 1
            for outcome in ((market or {}).get("outcomes") or {}).values():
                for player, entries in ((outcome or {}).get("players") or {}).items():
                    if str(player) != "0":
                        players.add(str(player))
                    entries = entries if isinstance(entries, list) else [entries]
                    deepest = max(deepest, len(entries))
                    for e in entries:
                        if isinstance(e, dict) and e.get("createdAt"):
                            stamps.append(_when(e["createdAt"]))
                            limits = limits or e.get("limit") is not None
        before = [start - s for s in stamps if s <= start]
        report[slug] = {
            "types": types, "player_types": player_types, "players": len(players),
            "max_prices_per_line": deepest, "has_limits": limits,
            "earliest_hours_before": round(max(before).total_seconds() / 3600, 1) if before else None,
            "latest_minutes_before": round(min(before).total_seconds() / 60, 1) if before else None,
        }
    return report


class Reader:
    def __init__(self, key):
        self.key, self.metered, self.last, self.codes = key, 0, None, {}

    def get(self, path, metered=True, **params):
        if metered and self.metered >= METERED:
            raise RuntimeError("Metered call budget used")
        if self.last is not None:
            time.sleep(max(0, 3.4 - (time.monotonic() - self.last)))
        self.metered += metered
        try:
            r = requests.get(BASE + path, params={**params, "apiKey": self.key}, timeout=60, allow_redirects=False)
        except requests.RequestException:
            self.codes[path] = "no_status"
            return {}
        finally:
            self.last = time.monotonic()
        self.codes[path] = r.status_code
        if r.status_code in (401, 403, 429):
            raise RuntimeError(f"Stopped on HTTP {r.status_code} for {path}")
        try:
            return r.json() if r.status_code == 200 else {}
        except ValueError:
            return {}


def history(reader, fixture, books, catalogue, raw_out):
    out = {}
    for i in range(0, len(books), 3):
        group = books[i:i + 3]
        raw = reader.get("/historical-odds", metered=False, fixtureId=fixture["fixtureId"], bookmakers=",".join(group))
        raw_out.append({"fixtureId": fixture["fixtureId"], "books": group, "raw": raw})
        out.update(lines_report(raw, catalogue, fixture["startTime"]))
    for b in books:
        out.setdefault(b, "no history returned")
    return out


def label(f):
    return f"{f.get('participant1Name')} v {f.get('participant2Name')} {f.get('startTime')}"


def main():
    key = os.environ.get("ODDSPAPI_API_KEY", "").strip()
    if not key:
        sys.exit("Missing configuration")
    reader = Reader(key)
    left = remaining(reader.get("/account", metered=False), KEEP + METERED)
    report = {"allowance_left_before": left}
    known = {str(b.get("slug")) for b in as_rows(reader.get("/bookmakers")) if isinstance(b, dict)}
    report["books_known"] = {b: b in known for b in SOFT_UK + SOFT_IT + SHARP}
    uk = [b for b in SOFT_UK if b in known][:6]
    it = [b for b in SOFT_IT if b in known][:3]
    sharp = [b for b in SHARP if b in known][:3]
    raw_out = []

    # Football: two settled Premier League matches from last weekend.
    catalogue = as_rows(reader.get("/markets", sportId=10))
    now = datetime.now(timezone.utc)
    window = {"from": (now - timedelta(days=10)).strftime("%Y-%m-%dT00:00:00Z"), "to": now.strftime("%Y-%m-%dT00:00:00Z")}
    games = [f for f in as_rows(reader.get("/fixtures", tournamentId=PREMIER_LEAGUE, statusId=2, **window)) if f.get("fixtureId")][:1]
    report["football"] = {label(f): history(reader, f, uk + it, catalogue, raw_out) for f in games}

    # Tennis: one finished men's singles match per event week.
    sports = as_rows(reader.get("/sports"))
    tennis = next((s.get("sportId") for s in sports if "tennis" in str(s.get("slug") or s.get("sportName") or "").lower()), None)
    report["tennis_sport_id"] = tennis
    if tennis is not None:
        t_catalogue = as_rows(reader.get("/markets", sportId=tennis))
        names = {e.get("tournamentId"): e.get("tournamentName") for e in as_rows(reader.get("/tournaments", sportId=tennis))}
        tennis_report = {}
        for start, end, word in TENNIS_WINDOWS:
            if reader.metered >= METERED:
                break
            rows = as_rows(reader.get("/fixtures", sportId=tennis, statusId=2,
                                      **{"from": start + "T00:00:00Z", "to": end + "T00:00:00Z"}))
            for f in atp_singles(rows, word, names)[-1:]:
                tennis_report[word + ": " + label(f)] = history(reader, f, sharp + ["bet365"] + it[:2], t_catalogue, raw_out)
            if not atp_singles(rows, word, names):
                tennis_report[word] = f"no finished men's singles found ({len(rows)} fixtures in the window)"
        report["tennis"] = tennis_report

    report["allowance_left_after"] = remaining(reader.get("/account", metered=False), 0)
    report["metered_calls"] = reader.metered
    report["http"] = reader.codes
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    with gzip.open(OUT / "raw.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(raw_out, fh)
    print(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
