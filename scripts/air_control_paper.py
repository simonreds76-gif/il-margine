"""Air Control paper record: the model against Bet365 "Headed Shots on Target" (1+). No stakes, nothing public.

Two records, each fixed when first written and never changed:
  first  the first Bet365 odds we hold once an expected or confirmed eleven is known (main record)
  late   Bet365 odds read in the last 3 hours, with the confirmed eleven
Every priced starter is kept, so the chances can be checked; a bet is one that passes the rule below.
A player who does not start is void. The substitute rule is not counted. Forecasts written after kick-off are refused.
"""
from __future__ import annotations

import base64
import gzip
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import air_control as ac
from match_odds_board import instant, stamp

VERSION = "air-control-paper-1"
STORE, REPORT = "air-control-v1/paper.json", "air-control-v1/paper-report.json"
# Taken unchanged from Skyline v1 (18 October 2026), set before any result of this record.
RULE = dict(chance=0.08, ev=0.10, low=1.5, high=20.0, minutes=60)
REVIEWS = [100, 300, 1000]
MARKET = "Headed Shots on Target"
ARMS = {"first": timedelta(hours=13), "late": timedelta(hours=3)}      # oldest odds each record may use
LETTERS = str.maketrans({"ø": "o", "Ø": "o", "ł": "l", "Ł": "l", "ı": "i", "đ": "d", "Đ": "d", "ß": "ss", "æ": "ae", "Æ": "ae", "ð": "d", "œ": "oe"})


def words(name):
    text = unicodedata.normalize("NFKD", (name or "").translate(LETTERS))
    return tuple(re.sub(r"[^a-z ]", " ", "".join(c for c in text if not unicodedata.combining(c)).lower()).split())


def read_quotes(folder):
    """Each saved Bet365 read that holds the market: league, kick-off, read time and 1+ odds by player."""
    found = []
    for path in sorted(Path(folder).glob("*/*.json.gz")):
        try:
            doc = json.loads(gzip.decompress(path.read_bytes()))
            groups = {k for k, v in doc["groups"].items() if v.get("name") == MARKET and not v.get("stale")}
            at = doc["fields"]
            col = {name: at.index(name) for name in ("group_id", "side", "line", "odds", "suspended")}
            odds = {}
            for q in doc["quotes"]:
                if q[col["group_id"]] in groups and q[col["side"]] == "1+" and not q[col["suspended"]] and q[col["odds"]] and 1 < q[col["odds"]] < 1001:
                    odds.setdefault(words(q[col["line"]]), []).append(float(q[col["odds"]]))
            kickoff, read = instant(doc["kickoff_utc"]), instant(doc["read_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # The same name twice cannot be told apart, so neither is used.
        odds = {name: values[0] for name, values in odds.items() if name and len(values) == 1}
        if odds and kickoff and read and read < kickoff:
            found.append(dict(kickoff=kickoff, read=read, odds=odds))
    return found


def price(name, odds):
    """Full name, then one name inside the other, then initial and surname. Two candidates means no price."""
    mine = words(name)
    if not mine:
        return None
    for same in (lambda n: n == mine, lambda n: set(n) <= set(mine) or set(mine) <= set(n), lambda n: n[-1] == mine[-1] and n[0][0] == mine[0][0]):
        hits = [value for n, value in odds.items() if same(n)]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


def match_quotes(match, quotes):
    """This match's reads: same kick-off, and at least eight of the twenty-two starters by full name."""
    kickoff, names = instant(match["kickoff"]), {words(n) for n in match["names"]}
    return sorted((q for q in quotes if abs(q["kickoff"] - kickoff) <= timedelta(minutes=90) and len(names & set(q["odds"])) >= 8), key=lambda q: q["read"])


def is_bet(p, odds, minutes):
    return p >= RULE["chance"] and p * odds - 1 >= RULE["ev"] and RULE["low"] <= odds <= RULE["high"] and minutes >= RULE["minutes"]


def capture(records, exact, quotes, now):
    """Write each player's forecast once per record. Existing ones are left alone."""
    added, seen = Counter(), Counter()
    if now - instant(exact["at"]) > timedelta(minutes=30):
        raise ValueError("The chances are not from this run")
    for match in exact["matches"]:
        kickoff = instant(match["kickoff"])
        if match["status"] == "last" or kickoff - now < timedelta(minutes=5):
            continue
        reads = [q for q in match_quotes(match, quotes) if q["read"] <= now]
        for arm, oldest in ARMS.items():
            if arm == "late" and match["status"] != "confirmed":
                continue
            fresh = [q for q in reads if now - q["read"] <= oldest]
            if not fresh:
                seen["no_odds_" + arm] += 1
                continue
            quote = fresh[-1]
            for p in match["players"]:
                key = f"{arm}|{match['id']}|{p['id']}"
                odds = price(p["n"], quote["odds"])
                if key in records or odds is None:
                    continue
                records[key] = dict(arm=arm, event=match["id"], league=match["league"], kickoff=match["kickoff"], match=f"{match['home']} v {match['away']}", player=p["n"], pid=p["id"],
                                    p=p["p"], minutes=p["minutes"], odds=odds, read=stamp(quote["read"]), at=stamp(now), eleven=match["status"], bet=is_bet(p["p"], odds, p["minutes"]))
                added[arm] += 1
    return dict(added=dict(added), **seen)


def settle(records, matches, now):
    """From the finished match row. A result that later changes is held for review, never rewritten."""
    rows, done = {str(m["id"]): m for m in matches}, Counter()
    for r in records.values():
        match = rows.get(str(r["event"]))
        if not match or now < instant(r["kickoff"]) + timedelta(hours=2) or abs(ac.ordinal(match["d"]) - ac.ordinal(r["kickoff"])) > 2:
            continue
        own = [p for p in match["p"] if p[ac.PID] == r["pid"]]
        if own and own[0][ac.START]:
            if own[0][ac.ON] is None:
                continue
            result = "win" if own[0][ac.ON] else "loss"
        else:
            result = "void"
        if "result" not in r:
            r.update(result=result, settled=stamp(now))
            done[result] += 1
        elif r["result"] != result and r["result"] != "review":
            r.update(was=r["result"], result="review")
            done["review"] += 1
    return dict(done)


def log_loss(pairs):
    return round(-sum(math.log(p if y else 1 - p) for p, y in pairs) / len(pairs), 5) if pairs else None


def summary(records, arm, now):
    rows = [r for r in records.values() if r["arm"] == arm]
    bets, scored = [r for r in rows if r["bet"]], [r for r in rows if r.get("result") in ("win", "loss")]
    done = [r for r in bets if r.get("result") in ("win", "loss")]
    profit = sum(r["odds"] - 1 if r["result"] == "win" else -1 for r in done)
    hits = sum(r["result"] == "win" for r in scored)
    # Bet365's one-sided odds, scaled so their chances add up to the real number of hits: the kindest reading of them.
    scale = hits / sum(1 / r["odds"] for r in scored) if hits else None
    return dict(bets=len(bets), settled=len(done), wins=sum(r["result"] == "win" for r in done), losses=sum(r["result"] == "loss" for r in done),
                voids=sum(r.get("result") == "void" for r in bets), pending=sum("result" not in r for r in bets), review=sum(r.get("result") == "review" for r in bets),
                overdue=sum("result" not in r and now - instant(r["kickoff"]) > timedelta(days=4) for r in bets), matches=len({r["event"] for r in done}),
                profit=round(profit, 2), roi=round(100 * profit / len(done), 2) if done else None, average_odds=round(sum(r["odds"] for r in done) / len(done), 2) if done else None,
                expected_wins=round(sum(r["p"] for r in done), 1), forecasts=len(rows), scored=len(scored), hits=hits,
                expected_hits=round(sum(r["p"] for r in scored), 1), log_loss=log_loss([(r["p"], r["result"] == "win") for r in scored]),
                bet365_log_loss=log_loss([(min(0.95, max(0.002, scale / r["odds"])), r["result"] == "win") for r in scored]) if scale else None)


def report(records, now, started):
    bets = sorted((r for r in records.values() if r["bet"]), key=lambda r: (r["kickoff"], r["match"], r["player"]), reverse=True)
    keep = ("arm", "kickoff", "match", "player", "p", "odds", "read", "at", "result")
    return dict(version=VERSION, at=stamp(now), started=started, rule=RULE, reviews=REVIEWS, arms={arm: summary(records, arm, now) for arm in ARMS},
                bets=[{k: r.get(k) for k in keep} for r in bets[:1500]], bets_total=len(bets))


def load(store):
    saved = store.get(STORE)
    if not saved:
        return dict(version=VERSION, started=None, records={})
    book = json.loads(gzip.decompress(base64.b64decode(saved["body"])))
    if book.get("version") != VERSION:
        raise ValueError("The saved record belongs to another version")
    return book


def main(argv):
    from soccer_data_feed import PrivateStore

    now, path = datetime.now(timezone.utc), Path(argv[0])
    if not path.exists():
        print("Air Control paper record: the page was not due, nothing to record.")
        return 0
    store, exact, quotes = PrivateStore(), json.loads(path.read_text(encoding="utf-8")), read_quotes(argv[1])
    book = load(store)
    book["started"] = book["started"] or stamp(now)
    before = len(book["records"])
    taken = capture(book["records"], exact, quotes, now)
    done = settle(book["records"], ac.load_state(store)["matches"], now)
    if len(book["records"]) < before:
        raise ValueError("Records went missing; nothing saved")
    out = report(book["records"], now, book["started"])
    store.put(STORE, ac.pack(book))
    store.put(REPORT, out)
    print("Air Control paper record:", json.dumps(dict(reads=len(quotes), **taken, settled=done, records=len(book["records"]), bets=out["bets_total"])))
    if any(a["review"] or a["overdue"] for a in out["arms"].values()):
        print("::warning::Some paper bets are overdue or need a look.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
