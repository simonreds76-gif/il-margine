# How the verdict cases were made

`src/app/ops/odds-drop-desk/verdict-cases.json` was written by the lab's own Python functions at 2c86745 (rule v3, pull request #1053), on made-up odds. It includes the inputs of FairTests, BoardTests, VerdictTests and OnTheLineTests, and the example match of ScoreTests with the slow book on the line, with it gone and with it only 1 to 2% above fair. Cases with a 2% bar are v3, the rule on the desk. Those with a 1% bar are v2, or v1 without scans, which the lab keeps for comparison.

To repeat it, take that commit's `scripts/odds_drop*.py` files into an empty folder, save the script below next to `scripts` as `cases.py` and run `python cases.py > verdict-cases.json`. It needs `requests` and `cryptography` installed. It reads no data and makes no calls. It is kept here as text because the collector must know every Python file by name.

```python
"""Runs the lab's own functions on fixed inputs and saves what they answer."""
import json
import random
import sys

sys.path.insert(0, "scripts")
import odds_drop as d
import odds_drop_lab as lab
import odds_drop_steam as steam

rnd = random.Random(20261223)
KEYS = ("fair", "last_scan", "standing", "market_at", "opportunity", "verdict", "waves", "board")
out = {k: [] for k in KEYS}


def add(kind, name, given, answer):
    out[kind].append({"name": name, "in": given, "out": answer})


# fair(): FairTests, then random markets with and without margin.
lists = [[1.30, 5.0, 9.0], [1.93, 1.93], [2.2, 3.3, 3.4], [1.05, 12.0], [2.0, 2.0], [2.1, 2.1], [2.0, 4.0, 4.0]]
for _ in range(40):
    n, total = rnd.choice((2, 3)), rnd.uniform(0.97, 1.16)
    raw = [rnd.uniform(0.05, 1) for _ in range(n)]
    lists.append([max(1.01, round(sum(raw) / r / total, 2)) for r in raw])
for prices in lists:
    for method in lab.METHODS:
        add("fair", "FairTests" if len(out["fair"]) < 21 else "random", [prices, method], lab.fair(prices, method))

# standing(): BoardTests, with the edges of the 420 seconds.
runs = [(100, 200, {"home": 2.0}), (260, 300, {"home": 1.9})]
for t in (99, 100, 200, 230, 259.9, 260, 300, 300 + lab.GRACE, 300.001 + lab.GRACE, 301 + lab.GRACE):
    add("standing", "BoardTests", [runs, t, None], lab.standing(runs, t))
add("standing", "a gap longer than the wait", [[(0, 10, {"home": 2.0}), (900, 950, {"home": 1.9})], 600, None], lab.standing([(0, 10, {"home": 2.0}), (900, 950, {"home": 1.9})], 600))

# v2: a book counts only if it was on the line at the match's latest scan.
one = [(100, 200, {"home": 2.0})]
for t, seen in ((260, None), (260, 200), (260, 201), (260, 201.001), (260, 247), (621, 200), (150, 150)):
    add("standing", "OnTheLineTests", [one, t, seen], lab.standing(one, t, last_scan=seen))
for scans, t in (([100, 147, 194, 241], 200), ([100, 147], 147), ([100], 50), ([], 50), (None, 50)):
    add("last_scan", "OnTheLineTests", [scans, t], lab.last_scan(scans, t))

# market_at(): BoardTests, then random boards.
BOOKS = ("crown", "sbobet", "macau", "m8bet", "nova88", "hkjc")
SIDES = {"1x2": ("home", "draw", "away"), "asian_handicap": ("home", "away"), "totals": ("over", "under")}


def some_board(market, spread=0.03):
    raw = [rnd.uniform(0.2, 1) for _ in SIDES[market]]
    board = {}
    for book in rnd.sample(BOOKS, rnd.randint(2, 6)):
        total, found, t = rnd.uniform(1.02, 1.12), [], 0.0
        for _ in range(rnd.randint(1, 3)):
            start = round(t + rnd.uniform(0, 500), 3)
            end = round(start + rnd.uniform(0, 500), 3)
            prices = {s: max(1.0, round(sum(raw) / r / total * rnd.uniform(1 - spread, 1 + spread), 2)) for s, r in zip(SIDES[market], raw)}
            if rnd.random() < 0.08:
                prices.pop(rnd.choice(list(prices)))
            found.append((start, end, prices))
            t = end
        board[book] = found
    return board


books = {"crown": [(0, 100, {"home": 2.0, "draw": 3.4, "away": 3.9})], "macau": [(0, 100, {"home": 2.1, "away": 3.5})]}
add("market_at", "BoardTests: a book missing a side is left out", [books, "1x2", "home", 50, None], lab.market_at(books, "1x2", "home", 50))
full = {"home": 2.0, "draw": 3.4, "away": 3.9}
books = {"crown": [(0, 300, full)], "sbobet": [(0, 300, full)], "hkjc": [(0, 200, dict(full, home=2.3))]}
for t, scans in ((260, None), (260, [0, 47, 100, 153, 200, 253, 300]), (210, [0, 47, 100, 153, 200, 253, 300])):
    add("market_at", "OnTheLineTests", [books, "1x2", "home", t, scans], lab.market_at(books, "1x2", "home", t, scans=scans))
for number in range(80):
    market = rnd.choice(list(SIDES))
    # Every other board is scanned as a real match is: all books of the match in one reply.
    board, side, t = some_board(market), rnd.choice(SIDES[market]), round(rnd.uniform(200, 1700), 2)
    scans = None
    if number % 2:
        board = {b: [(60 * round(s / 60), 60 * round(max(s, e) / 60), p) for s, e, p in runs] for b, runs in board.items()}
        scans = sorted({float(x) for runs in board.values() for s, e, _ in runs for x in (s, e)} | {60.0 * rnd.randint(0, 28)})
    add("market_at", "random", [board, market, side, t, scans], lab.market_at(board, market, side, t, scans=scans))


# opportunity(): BoardTests, ties, then every random board above.
def quotes(*rows):
    return [{"book": b, "odds": o, "margin": m, "fair": {k: p for k in lab.METHODS}} for b, o, m, p in rows]


for name, given in (
    ("BoardTests: fair odds come from the other books only", quotes(("hkjc", 2.20, 0.10, 0.60), ("crown", 2.00, 0.04, 0.50), ("sbobet", 2.02, 0.05, 0.52))),
    ("BoardTests: two books are not enough", quotes(("hkjc", 2.2, 0.1, 0.5), ("crown", 2.0, 0.04, 0.5))),
    ("two books share the best odds", quotes(("crown", 2.2, 0.1, 0.45), ("sbobet", 2.2, 0.04, 0.46), ("macau", 2.0, 0.04, 0.5), ("hkjc", 2.1, 0.04, 0.48))),
):
    add("opportunity", name, given, lab.opportunity(given))
for case in out["market_at"][1:]:
    add("opportunity", "random", case["out"], lab.opportunity(case["out"]))


# verdict(): VerdictTests, the exact edges of every rule, then a random spread.
def opp(odds, p, margin=0.05, book="crown"):
    return {"book": book, "odds": odds, "margin": margin, "books": 5, "p": {m: p for m in lab.METHODS}, "edge": {m: odds * p - 1 for m in lab.METHODS}}


fixed = [
    ("VerdictTests", opp(2.05, 0.5), "full_time", 3600, 4),
    ("VerdictTests", opp(2.01, 0.5), "full_time", 3600, 4),
    ("VerdictTests", opp(1.97, 0.5), "full_time", 3600, 4),
    ("VerdictTests", opp(2.05, 0.5, 0.07), "full_time", 3600, 4),
    ("VerdictTests", opp(2.05, 0.5, 0.05), "full_time", 3600, 3),
    ("VerdictTests", opp(2.05, 0.5), "half_time", 3600, 4),
    ("VerdictTests", opp(6.0, 0.2), "full_time", 3600, 4),
    ("VerdictTests", opp(2.05, 0.5), "full_time", 60, 4),
]
for seconds in (119.999, 120, 120.001):
    fixed.append(("two minutes to kick-off", opp(2.05, 0.5), "full_time", seconds, 4))
for odds, p in ((1.49, 0.7), (1.5, 0.7), (4.0, 0.26), (4.01, 0.26)):
    fixed.append(("the odds band", opp(odds, p), "full_time", 3600, 4))
for odds in (1.98, 1.9801, 1.979, 2.0, 2.0199, 2.02, 2.0201, 2.021):
    fixed.append(("one percent either side of fair", opp(odds, 0.5), "full_time", 3600, 4))
for margin in (0.0599, 0.06, 0.0601):
    fixed.append(("six percent margin", opp(2.05, 0.5, margin), "full_time", 3600, 5))
for odds, p in ((2.0, 0.40625), (2.0, 0.53125), (2.5, 0.4125), (2.0, 0.49), (3.0, 0.3125)):
    fixed.append(("rounding halves", opp(odds, p), "full_time", 3600, 4))
for edge in (-0.01, 0.01):
    fixed.append(("an edge of exactly one percent", dict(opp(2.0, 0.5), edge={m: edge for m in lab.METHODS}), "full_time", 3600, 4))
for odds in (2.0399, 2.04, 2.0401, 2.03, 2.021):
    fixed.append(("two percent above fair", opp(odds, 0.5), "full_time", 3600, 4))
fixed.append(("an edge of exactly two percent", dict(opp(2.0, 0.5), edge={m: 0.02 for m in lab.METHODS}), "full_time", 3600, 4))
fixed.append(("a half-time market between the bars", opp(2.03, 0.5), "half_time", 3600, 4))
fixed.append(("a half-time skip", opp(1.9, 0.5), "half_time", 3600, 4))
for _ in range(150):
    odds = round(rnd.uniform(1.3, 4.6), rnd.choice((2, 3)))
    fixed.append(("random", opp(odds, (1 + rnd.uniform(-0.05, 0.05)) / odds, round(rnd.uniform(0.01, 0.12), 4), rnd.choice(BOOKS)), rnd.choice(("full_time", "full_time", "half_time")), round(rnd.uniform(0, 9000), 1), rnd.randint(3, 6)))
for name, o, period, seconds, moved in fixed:
    # Rule v3 is what the desk shows. The 1% bar of v1 and v2 is there for comparison.
    for bar in (lab.V3_EDGE,) if name == "random" else (lab.V3_EDGE, lab.MIN_EDGE):
        add("verdict", name, [o, period, seconds, moved, bar], lab.verdict(o, period, seconds, moved, bar))


# waves(): the collector's own rule, on random runs of moves.
def store(moves):
    db = d.connect(":memory:")
    names = [r[1] for r in db.execute("PRAGMA table_info(moves)")]
    with db:
        for m in moves:
            row = {"poll": m["received"], "sport": "football", "event": "ev1", "kickoff": m["kickoff"], "kind": "price", **m}
            row["drop_pct"] = 100 * (float(m["old"]) - float(m["new"])) / float(m["old"])
            db.execute("INSERT INTO moves VALUES(" + ",".join("?" * len(names)) + ")", [row[n] for n in names])
    steam.connect(db)
    return db


for number in range(70):
    kickoff, moves = 100000.0, []
    market = rnd.choice(list(SIDES))
    side, line = rnd.choice(SIDES[market]), "" if market == "1x2" else "0.5"
    for book in rnd.sample(BOOKS, rnd.randint(2, 6)):
        t, price = 50000 + rnd.uniform(0, 900), round(rnd.uniform(1.8, 2.4), 2)
        for _ in range(rnd.randint(1, 7)):
            t += rnd.choice((30, 90, 200, 500, 1500)) * rnd.uniform(0.6, 1.4)
            new = round(price * (1 - rnd.uniform(-0.015, 0.045)), 2)
            if new == price or new <= 1.01:
                continue
            moves.append({"book": book, "market": market, "period": "full_time", "line": line, "side": side, "old": f"{price:.2f}", "new": f"{new:.2f}",
                          "quoted": round(t - rnd.uniform(0, 60), 3), "received": round(t, 3), "kickoff": kickoff})
            price = new
    moves.sort(key=lambda m: m["received"])
    if number % 9 == 0 and len(moves) > 3:
        moves[2]["received"] = moves[1]["received"]  # two books in the same reply
    db = store(moves)
    found = steam.waves(db, "football", 0)
    db.close()
    add("waves", "random", moves, [{"end": w["end"], "detected": w["detected"], "median": w["median"], "leaders": w["leaders"], "books": [[b["book"], b["after"], b["change"], b["price"]] for b in w["books"]]} for w in found])

# The whole way: the board of ScoreTests, three books cut the home side and a
# fourth is slow. Then the one of OnTheLineTests, where the fourth has left the line,
# and one where the fourth is only 1 to 2% above fair: a Bet in v2, a Watch in v3.
T0 = 1798020000.0
KICKOFF = T0 + 7200
old, new, slow, last = ({"home": a, "draw": b, "away": c} for a, b, c in ((2.10, 3.40, 3.60), (2.00, 3.45, 3.85), (2.12, 3.40, 3.55), (1.95, 3.50, 4.00)))


def whole(name, board, market, side, period, kickoff, t, moved, scans, bar=lab.V3_EDGE):
    o = lab.opportunity(lab.market_at(board, market, side, t, scans=scans))
    add("board", name, [board, market, side, period, kickoff, t, moved, scans, bar], o and dict(lab.verdict(o, period, kickoff - t, moved, bar), book=o["book"], odds=o["odds"], books=o["books"]))


for board_name in ("ScoreTests", "OnTheLineTests", "ThinTests"):
    left = board_name == "OnTheLineTests"
    fourth = dict(slow, home=2.10) if board_name == "ThinTests" else slow
    board = {b: [(T0 - 5000, T0 + 10 * n - 40, old), (T0 + 10 * n, T0 + 3000, new), (T0 + 3040, KICKOFF - 60, last)] for n, b in enumerate(("crown", "sbobet", "nova88"))}
    board["hkjc"] = [(T0 - 5000, T0 + (15 if left else 200), fourth)] + ([] if left else [(T0 + 240, KICKOFF - 60, last)])
    scans = sorted({float(x) for runs in board.values() for s, e, _ in runs for x in (s, e)})
    for rule in ("v3", "v2", "v1"):
        for delay in (0, 20, 60, 300, 7000, 7100):
            whole(f"{board_name} {rule}: {delay} seconds after the move", board, "1x2", "home", "full_time", KICKOFF, T0 + delay, 3, None if rule == "v1" else scans, lab.V3_EDGE if rule == "v3" else lab.MIN_EDGE)
for case in [c for c in out["market_at"] if c["name"] == "random"]:
    b, market, side, t, scans = case["in"]
    whole("random", b, market, side, "full_time", 9000, t, 4, scans)

print(json.dumps({"commit": "2c86745", "code": "scripts/odds_drop_lab.py and scripts/odds_drop_steam.py on main", "python": sys.version.split()[0], **out}, separators=(",", ":")))
```
