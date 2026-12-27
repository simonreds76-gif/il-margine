"""The desk's private corners and cards file.

Runs after each football book price save, with no provider calls: it reads what the two price jobs have already kept
in the private archive and writes one sealed file for the Odds Drop Desk. Pinnacle's odds come from both jobs and
make one line; UK books appear where the archive has them. Times are when the odds were read or changed.
"""
import gzip
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

NAME = "side-markets-v1.bin"
DAYS = 5  # how far back opening odds are looked for
AFTER = 86400  # started matches stay for a day
TOGETHER = 1800  # lines first seen within this of the earliest one opened together
CURRENT = 600  # a line is current when seen this close to the market's latest reading
BOOKS = {"pinnacle", "paddypower", "bet365", "betfairexchange", "william-hill", "ladbrokes", "skybet", "betfred",
         "unibetuk", "betvictor", "grosvenor", "888sport", "betfair"}


def seconds(text):
    return round(datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp())


# In too many team names to show that two matches are the same one.
COMMON = {"united", "city", "town", "rovers", "athletic", "wanderers", "county", "albion", "sporting", "real", "club", "women"}


def words(name):
    text = unicodedata.normalize("NFKD", name.replace("ø", "o").replace("Ø", "O")).encode("ascii", "ignore").decode()
    found = {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 3}
    return found - COMMON or found or {text.lower().strip()}


def fair_over(over, under):
    """Chance of over with the margin removed by the power method."""
    a, b, low, high = 1 / over, 1 / under, 0.3, 4.0
    for _ in range(50):
        k = (low + high) / 2
        low, high = (k, high) if a**k + b**k > 1 else (low, k)
    return a**low / (a**low + b**low)


class Board:
    def __init__(self, now):
        self.now, self.matches, self.ids = now, {}, {}

    def wanted(self, kickoff):
        return kickoff > self.now - AFTER

    def match(self, key, home, away, league, kickoff):
        found = self.matches.setdefault(key, dict(odds={}, seen={}, stakes={}, currency="USD"))
        found.update(id=key, home=home, away=away, league=league, kickoff=kickoff)
        return found

    def add(self, match, market, line, book, side, at, odds, seen=None):
        """One reading. Only pre-match ones, kept when the odds differ from the reading before."""
        if at >= match["kickoff"] or not odds > 1:
            return
        match["odds"].setdefault((market, line), {}).setdefault(book, {}).setdefault(side, []).append((at, odds))
        if book == "pinnacle":
            held = match["seen"]
            held[market, line] = max(held.get((market, line), 0), seen or at)

    def receipts(self, folder):
        """The full readings before kick-offs, four a day at most: corners and cards of every match, with Pinnacle's stake limit."""
        first = str((datetime.fromtimestamp(self.now, timezone.utc) - timedelta(days=DAYS)).date())
        last, own = 0, {}
        for path in sorted(p for d in folder.glob("20*") if d.name >= first for p in d.glob("*.json.gz")):
            data = json.loads(gzip.decompress(path.read_bytes()))
            rows = data.get("lines", []) + data.get("all_corners", []) + data.get("cards", [])
            for r in rows:
                if r.get("route") not in ("sharp feed", "direct") or not r.get("home"):
                    continue
                kickoff, at = seconds(r["kickoff"]), seconds(r.get("observed_at") or data["observed_at"])
                if not self.wanted(kickoff):
                    continue
                names = (r["home"], r["away"], r["kickoff"])
                if r.get("parent_id"):
                    own[names] = key = "p" + str(r["parent_id"])
                else:
                    key = own.get(names)
                    if key is None:
                        continue  # a direct pair for a match the full readings do not have
                match = self.match(key, r["home"], r["away"], r["league"] if r.get("parent_id") else
                                   self.matches[key]["league"], kickoff)
                for side in ("over", "under"):
                    self.add(match, r["market"], float(r["line"]), "pinnacle", side, at, float(r[side]))
                if r.get("max") is not None:
                    match["stakes"].setdefault(r["market"], []).append((at, r["max"]))
                    # The feed leaves the currency out of side markets. Checked by hand on 27 Dec 2026: dollars.
                    match["currency"] = r.get("currency") or match["currency"]
                last = max(last, at)
        return last

    def link(self, eid, info):
        """The same match in the other feed: same kick-off, one shared word in both names, and only one such match."""
        if eid not in self.ids:
            kickoff, home, away = seconds(info["kickoff"]), words(info["home"]), words(info["away"])
            same = [k for k, m in self.matches.items() if k[0] == "p" and abs(m["kickoff"] - kickoff) <= 900
                    and words(m["home"]) & home and words(m["away"]) & away]
            self.ids[eid] = same[0] if len(same) == 1 else "b" + eid
            if len(same) != 1:
                self.match("b" + eid, info["home"], info["away"], info.get("league", ""), kickoff)
        return self.matches[self.ids[eid]]

    def books(self, folder):
        """Corner odds saved every 15 minutes, changes only, for fewer matches but with UK books."""
        path = folder / "matches.json"
        names = json.loads(path.read_text("utf-8")) if path.exists() else {}
        names = {k: v for k, v in names.items() if v["home"] and v["away"] and self.wanted(seconds(v["kickoff"]))}
        first = str((datetime.fromtimestamp(self.now, timezone.utc) - timedelta(days=DAYS)).date())
        last = 0
        for path in sorted(p for d in folder.glob("20*") if d.name >= first for p in d.glob("*.jsonl.gz")):
            for raw in gzip.decompress(path.read_bytes()).splitlines():
                if b"total_corners" not in raw:
                    continue
                r = json.loads(raw)
                name, side = str(r.get("bookmaker_slug")).casefold(), str(r.get("outcome")).lower()
                info = names.get(str(r["event_id"]))
                if not info or name not in BOOKS or side not in ("over", "under") or r.get("line") is None:
                    continue
                at = seconds(r.get("updated_at") or r["observed_at"])
                self.add(self.link(str(r["event_id"]), info), "total_corners", float(r["line"]), name, side, at,
                         float(r["decimal_odds"]))
                last = max(last, seconds(r["observed_at"]))
        return last


def steps(readings):
    """Readings in time order with repeats dropped."""
    out = []
    for at, odds in sorted(readings):
        if not out or out[-1][1] != odds:
            out.append([at, odds])
    return out


def at_time(points, t):
    return next((odds for at, odds in reversed(points) if at <= t), None)


def line_row(line, books, seen):
    """One line of one market, or None when Pinnacle never showed both sides of it."""
    books = {b: {s: steps(v) for s, v in sides.items()} for b, sides in books.items()}
    pin = books.get("pinnacle", {})
    if set(pin) != {"over", "under"}:
        return None
    start = max(pin["over"][0][0], pin["under"][0][0])
    opened = [at_time(pin[s], start) for s in ("over", "under")]
    now = [pin[s][-1][1] for s in ("over", "under")]
    before, after = fair_over(*opened), fair_over(*now)
    return dict(line=line, opened=start, seen=seen, open=opened, now=now, fair=[round(before, 4), round(after, 4)],
                changed=max(pin["over"][-1][0], pin["under"][-1][0]), books=books)


def even(rows, which):
    return min(rows, key=lambda r: (abs(r["fair"][which] - 0.5), r["line"]))


def market_row(match, market):
    rows = [line_row(line, books, match["seen"].get((m, line), 0))
            for (m, line), books in match["odds"].items() if m == market]
    rows = sorted((r for r in rows if r), key=lambda r: r["line"])
    if not rows:
        return None
    latest, earliest = max(r["seen"] for r in rows), min(r["opened"] for r in rows)
    current = [r for r in rows if r["seen"] >= latest - CURRENT]
    first = [r for r in rows if r["opened"] <= earliest + TOGETHER]
    # The headline is the most even line today among those that were up from the start, so the drop covers all of it.
    lead = even([r for r in current if r in first] or current, 1)
    # One figure for the whole market. It usually rises towards kick-off.
    stakes = steps(match["stakes"].get(market, []))
    for r in rows:
        r["current"] = r in current
    return dict(id=match["id"], home=match["home"], away=match["away"], league=match["league"],
                kickoff=match["kickoff"], market=market[6:], opened=earliest, seen=latest,
                main=[even(first, 0)["line"], even(current, 1)["line"]], lead=lead["line"],
                max=stakes[-1][1] if stakes else None, stakes=stakes, currency=match["currency"], lines=rows)


def build(root, now):
    board = Board(now)
    full = board.receipts(root / "football-corners")
    quick = board.books(root / "football-books")
    rows = [market_row(m, market) for m in board.matches.values() for market in ("total_corners", "total_cards")]
    return dict(schema=1, written=round(now), full=full, quick=quick,
                rows=sorted(filter(None, rows), key=lambda r: (r["kickoff"], r["id"], r["market"])))


def main(root):
    from odds_drop_worker import DESK, Storage

    data = build(Path(root), time.time())
    Storage().put(DESK, NAME, json.dumps(data, separators=(",", ":"), allow_nan=False).encode())
    print("Side markets saved:", sum(r["market"] == "corners" for r in data["rows"]), "corners,",
          sum(r["market"] == "cards" for r in data["rows"]), "cards")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as exc:  # noqa: BLE001 - the log is public: no odds, address or key
        sys.exit("Side market desk failed (" + type(exc).__name__ + ")")
