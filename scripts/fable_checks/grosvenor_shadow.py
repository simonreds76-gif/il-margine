"""Replay normalized direct Grosvenor/Kambi shots and shots-on-target quotes offline."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path

from fable_checks.direct_book_shadow import audit, frozen, reject
from fable_dataset import document, sha
from football_identity_names import ClubNames
from football_identity_review import fingerprint
from football_prop_names import NameIndex, decide, exact, utc


SOURCE = "grosvenor-kambi"


def observations(raw, counts):
    """One price per selection and actual observation, independent of outcome ID churn."""
    unique = {}
    for q in raw:
        if q["source"] != SOURCE or q["book"] != "Grosvenor":
            continue
        counts["raw"] += 1
        if q["market"] not in ("shots", "shots_on_target") or q["stale"] or q["suspended"]:
            counts["inactive-or-out-of-scope"] += 1
            continue
        q = dict(q, conflict=False, captured=utc(q["captured"]), kickoff=utc(q["kickoff"]))
        issue = reject(q)
        if issue:
            counts[issue] += 1
            continue
        changed = q.get("price_changed_at")
        if changed and (not utc(changed) or datetime.fromisoformat(changed) > datetime.fromisoformat(q["captured"])):
            counts["invalid-change-time"] += 1
            continue
        # The archived outcome ID identifies a wager. It is never a player claim.
        key = tuple(q[k] for k in ("source", "book", "event", "kickoff", "name", "team",
                                    "market", "line", "direction", "captured"))
        previous = unique.setdefault(key, q)
        if previous is not q:
            counts["additional-observations-at-key"] += 1
            if any(previous[k] != q[k] for k in ("price", "home_text", "away_text", "league")):
                previous["conflict"] = True
    for key, q in unique.items():
        q["key"] = hashlib.sha256(json.dumps(key).encode()).hexdigest()
        yield q


class Adapter:
    def __init__(self, replay, names):
        self.replay, self.names = replay, names
        self.original = NameIndex(replay.index.people)

    @lru_cache(maxsize=2048)
    def club(self, league, name):
        matches = self.names.find(league, name) if name and league else set()
        return next(iter(matches)) if len(matches) == 1 else None

    @lru_cache(maxsize=32768)
    def baseline(self, game, name, stated):
        ref = self.replay.games.get(game, {})
        if not ref.get("sheet") or ref.get("error"):
            return None, None, "no-verified-sheet"
        pid, side, reason = decide(self.original, game, ref["sheet"], name, stated)
        index = self.replay.index
        if pid and (fingerprint(pid, "spelling", SOURCE, name, side) in index.blocked or
                    index.people[pid].get("links", {}).get(SOURCE, {}).get("status") == "review"):
            return None, None, "disputed-spelling"
        return pid, side, reason

    def bind(self, q):
        home, away, stated = (self.club(q["league"], q[k]) for k in ("home_text", "away_text", "team"))
        game = q["kickoff"], home, away
        ref = self.replay.games.get(game, {})
        if q["team"] and not stated:
            pid, club, reason = None, None, "unknown-source-club"
        else:
            pid, club, reason = self.baseline(game, q["name"], stated)
        return dict(q, home=home, away=away, stated_club=stated, fixture=ref.get("id"),
                    player=pid, club=club, rule=reason)

    def bound(self, observations):
        # Retain the frozen baseline's cross-fixture collision hold. A new candidate
        # cannot displace an existing link or borrow another club's spelling.
        known, proposed = defaultdict(set), defaultdict(set)
        rows = []
        for q in observations:
            row = self.bind(q)
            pid, side = row["player"], row["club"]
            game = row["kickoff"], row["home"], row["away"]
            key = None
            if not row["conflict"] and self.replay.checks.get((row["fixture"], row["market"])) == "agree":
                if row["rule"] == "absent-from-sheet":
                    pid, side, _ = self.replay.resolve(game, SOURCE, row["name"], row["stated_club"])
                if pid:
                    key = exact(row["name"]), side
                    proposed[key].add(pid)
                    if row["player"]:
                        known[key].add(pid)
            rows.append((row, key))
        for row, key in rows:
            if key and (len(known[key]) > 1 or (not row["player"] and len(proposed[key]) > 1)):
                row.update(player=None, club=None, rule="spelling-collision")
            yield row


def run(base, archive, golden, quotes, output):
    replay = frozen(base, archive)
    names = ClubNames(replay.clubs, document(archive / "identity/leagues.json"), golden,
                      document(archive / "registry/state.json")["teams"], replay.index.blocked)
    adapter = Adapter(replay, names)
    counts = Counter()
    output.mkdir(parents=True, exist_ok=True)
    with gzip.open(quotes, "rt", encoding="utf8") as source, gzip.open(
            output / "grosvenor.jsonl.gz", "xt", encoding="utf8") as log:
        rows = observations(map(json.loads, source), counts)
        report = audit(replay, adapter.bound(rows), log)
    if not report["all"]["quotes"]:
        raise ValueError("No valid Grosvenor quotes")
    result = dict(identity=document(base / "report.json")["private_archive"],
                  input_sha256=sha(quotes), Grosvenor=dict(report, observations=dict(counts)))
    with (output / "report.json").open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("base", "archive", "golden", "quotes", "output"):
        parser.add_argument(arg, type=Path)
    run(**vars(parser.parse_args()))
