"""Registered price test: candidate v3 scorer prices against Paddy Power's closing prices.

Reads the saved match files, bookmaker match lines and the private price archive; prints totals only (no
player, no single price). The rules below were written down before any price was joined.
"""
import argparse
import datetime as dt
import gzip
import json
import random
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import goalscorer_v3 as V3

BOOK, MARKET = "Paddy Power", "anytime goalscorer"
START = "2026-03-01"
LETTERS = str.maketrans({"ø": "o", "Ø": "o", "đ": "d", "Đ": "d", "ß": "ss", "æ": "ae", "Æ": "ae", "ł": "l", "Ł": "l",
                         "ı": "i", "þ": "th", "ð": "d", "œ": "oe"})


def plain(text):
    return unicodedata.normalize("NFKD", str(text or "").translate(LETTERS)).encode("ascii", "ignore").decode().lower()


def fold(text):
    return re.sub(r"[^a-z0-9]", "", plain(text))


def tokens(text):
    return {fold(part) for part in re.split(r"[\s\-'.]+", plain(text)) if len(fold(part)) > 1}


def moment(text):
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def price_of(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 1 else None


def read_events(folder):
    """{league: [saved events]} from the monthly files."""
    out = defaultdict(list)
    for path in sorted(Path(folder).glob("*/*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            out[path.parent.name].extend(json.load(handle).get("events", {}).values())
    return out


def join(events, rows):
    """Pair each Paddy Power anytime-scorer price with the model row for the same starter in the same fixture."""
    by_day = defaultdict(lambda: defaultdict(list))
    for row in rows:
        by_day[(row["league"], row["date"])][row["fixture"]].append(row)
    joined, counts, used = [], {}, set()
    for league, listed in events.items():
        count = counts.setdefault(league, dict(events=0, events_with_market=0, markets_after_kick_off=0, events_unmatched=0,
                                              fixtures_joined=0, labels=0, labels_unmatched=0, rows_joined=0))
        for event in listed:
            count["events"] += 1
            market = next((m for m in (event.get("books") or {}).get(BOOK) or [] if str(m.get("name", "")).strip().lower() == MARKET and m.get("odds")), None)
            if not market:
                continue
            count["events_with_market"] += 1
            start, updated = moment(event.get("date")), moment(market.get("updatedAt"))
            if start and updated and updated > start:
                count["markets_after_kick_off"] += 1
                continue
            labels = [(str(item.get("label", "")), price_of(item.get("over"))) for item in market["odds"]]
            labels = [(label, price) for label, price in labels if label and price]
            day = str(event.get("date"))[:10]
            fixtures = {}
            for near in V3.near(day):
                fixtures.update(by_day.get((league, near), {}))
            wanted = {fold(label) for label, _ in labels}
            scores = sorted(((sum(fold(r["name"]) in wanted for r in group), fixture) for fixture, group in fixtures.items()), reverse=True)
            if not scores or scores[0][0] < 4 or (len(scores) > 1 and scores[1][0] == scores[0][0]) or (league, scores[0][1]) in used:
                count["events_unmatched"] += 1
                continue
            fixture = scores[0][1]
            used.add((league, fixture))
            count["fixtures_joined"] += 1
            group, taken = fixtures[fixture], set()
            for label, price in labels:
                count["labels"] += 1
                hit = [r for r in group if fold(r["name"]) == fold(label)]
                if len(hit) != 1:
                    parts = tokens(label)
                    hit = [r for r in group if parts and (parts <= tokens(r["name"]) or tokens(r["name"]) <= parts)]
                if len(hit) == 1 and hit[0]["pid"] not in taken:
                    taken.add(hit[0]["pid"])
                    joined.append((hit[0], price))
                    count["rows_joined"] += 1
                else:
                    count["labels_unmatched"] += 1
    return joined, counts


def would_bet(price, p):
    ev = price * p - 1
    return (1.60 <= price <= 3.50 and ev >= 0.10) or (1.60 <= price <= 5.00 and ev >= 0.08) or (5.00 < price <= 7.00 and ev >= 0.12)


def book(pairs, seed=20261207, draws=2000):
    """Flat one unit on every pair; ROI interval from a bootstrap over fixtures."""
    bets = len(pairs)
    wins = sum(r["y"] for r, _ in pairs)
    profit = sum((price - 1) if r["y"] else -1 for r, price in pairs)
    per = defaultdict(lambda: [0.0, 0])
    for r, price in pairs:
        cell = per[(r["league"], r["fixture"])]
        cell[0] += (price - 1) if r["y"] else -1
        cell[1] += 1
    out = dict(bets=bets, fixtures=len(per), wins=wins, profit=round(profit, 2), roi=round(profit / bets, 4) if bets else None,
               mean_price=round(sum(price for _, price in pairs) / bets, 2) if bets else None,
               model_expected_wins=round(sum(r["p"] for r, _ in pairs), 1))
    if bets:
        cells, rng, sims = list(per.values()), random.Random(seed), []
        for _ in range(draws):
            money = count = 0
            for _ in cells:
                cell = cells[rng.randrange(len(cells))]
                money += cell[0]
                count += cell[1]
            sims.append(money / count)
        sims.sort()
        out.update(roi_low=round(sims[int(0.025 * draws)], 4), roi_high=round(sims[int(0.975 * draws) - 1], 4))
    return out


def implied(pairs):
    """Bookmaker probability with the margin taken out: 1/price raised to the power that matches the model's total."""
    target = sum(r["p"] for r, _ in pairs)
    low, high = 0.5, 4.0
    for _ in range(60):
        mid = (low + high) / 2
        if sum((1 / price) ** mid for _, price in pairs) > target:
            low = mid
        else:
            high = mid
    power = (low + high) / 2
    return power, [(1 / price) ** power for _, price in pairs]


def buckets(pairs):
    edges = [("1 under -20%", -9, -0.20), ("2 -20% to 0", -0.20, 0.0), ("3 0 to 10%", 0.0, 0.10), ("4 10% to 25%", 0.10, 0.25), ("5 over 25%", 0.25, 99)]
    out = {}
    for name, low, high in edges:
        part = [(r, price) for r, price in pairs if low <= price * r["p"] - 1 < high]
        summary = book(part, draws=200)
        out[name] = dict(rows=len(part), model_expected_wins=summary["model_expected_wins"], wins=summary["wins"], profit=summary["profit"],
                         roi=summary["roi"], mean_price=summary["mean_price"])
    return out


def report(pairs):
    if not pairs:
        return dict(rows=0)
    rows = [r for r, _ in pairs]
    power, probs = implied(pairs)
    market = [dict(r, p=p) for r, p in zip(rows, probs)]
    bets = [(r, price) for r, price in pairs if would_bet(price, r["p"])]
    return dict(rows=len(pairs), fixtures=len({(r["league"], r["fixture"]) for r in rows}), scorers=sum(r["y"] for r in rows),
                model=V3.summary(rows), bookmaker_margin_removed=dict(V3.summary(market), power=round(power, 3)),
                logloss_model_minus_bookmaker=[round(x, 5) for x in V3.paired_boot(rows, market)],
                live_rule=book(bets),
                live_rule_by_price={name: book([(r, price) for r, price in bets if low <= price <= high], draws=200)
                                    for name, low, high in (("1.60 to 3.50", 1.6, 3.5), ("3.51 to 5.00", 3.5001, 5.0), ("5.01 to 7.00", 5.0001, 7.0))},
                by_ev=buckets(pairs), every_row=book(pairs, draws=200),
                by_window={name: dict(rows=len(part), live_rule=book([(r, price) for r, price in part if would_bet(price, r["p"])], draws=200))
                           for name, part in (("2025/26 March to May", [x for x in pairs if x[0]["date"] < "2026-07-01"]),
                                              ("2026/27", [x for x in pairs if x[0]["date"] >= "2026-07-01"]))},
                by_league={league: dict(rows=sum(1 for r in rows if r["league"] == league),
                                        live_rule=book([(r, price) for r, price in bets if r["league"] == league], draws=200))
                           for league in sorted({r["league"] for r in rows})})


def load(pitch, lines):
    matches, outcome = [], {}
    for league, code in V3.LEAGUES.items():
        old = V3.load_season(pitch / f"{league}-2025-2026.json.gz", league)
        V3.attach_lines(old, lines / f"2526-{code}.csv")
        raw = json.load(gzip.open(pitch / f"{league}.json.gz"))
        held = {mid for mid, m in raw["matches"].items() if any(p.get("s") and p["s"].get("minutes_played") is None for p in m["players"])}
        new = [m for m in V3.load_season(pitch / f"{league}.json.gz", league) if m["id"] not in held]
        V3.attach_lines(new, lines / f"2627-{code}.csv")
        matches += old + new
        for match in old + new:
            for side in ("home", "away"):
                for player in match[side]["starters"]:
                    outcome[(league, match["id"], player["pid"])] = int(player["goals"] >= 1)
    return matches, outcome


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pitch", type=Path, required=True)
    parser.add_argument("--lines", type=Path, required=True)
    parser.add_argument("--prices", type=Path, required=True)
    args = parser.parse_args()
    matches, outcome = load(args.pitch, args.lines)
    events = read_events(args.prices)
    out = {}
    for name, config in (("board_version", V3.BOARD_VERSION), ("frozen_primary", V3.FROZEN_PRIMARY)):
        rows = [dict(r, y=outcome[(r["league"], r["fixture"], r["pid"])]) for r in V3.run(matches, config) if r["date"] >= START]
        pairs, counts = join(events, rows)
        out.setdefault("coverage", counts)
        out.setdefault("model_rows_from_march", len(rows))
        out[name] = report(pairs)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
