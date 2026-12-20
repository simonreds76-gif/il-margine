"""Offline direct-book replay on the frozen Fable cohort. No posting-time inference."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from functools import lru_cache
import gzip
import json
from pathlib import Path
import sqlite3

from fable_checks.price_identity_shadow import Index
from fable_checks.statshub_book_audit import Comparison, combine
from fable_dataset import document, sha
from football_identity_review import disputed_keys
from football_prop_names import fixture_index, utc


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def reject(q):
    if q["conflict"]:
        return "conflicting-quote"
    if not (q["price"] and q["price"] > 1 and q["line"] is not None and q["line"] >= 0
            and q["direction"] in ("over", "under")):
        return "invalid-quote"
    if not utc(q["captured"]) or not utc(q["kickoff"]):
        return "unknown-time"
    if datetime.fromisoformat(q["captured"]) >= datetime.fromisoformat(q["kickoff"]):
        return "at-or-after-kickoff"


class Replay:
    def __init__(self, index, clubs, games, checks, facts):
        self.index, self.clubs, self.games = index, clubs, games
        self.checks, self.facts = checks, facts

    @lru_cache(maxsize=65536)
    def resolve(self, game, source, name, stated):
        link = dict(kickoff=game[0], source=source, name=name, club=stated,
                    reason="absent-from-sheet")
        return self.index.match(link, self.games[game]["sheet"])

    def result(self, q, player, club, reason):
        if not player:
            return "", reason
        key = (q["fixture"], q["market"], player, self.index.people[player]["ids"]["feed"],
               self.clubs[club]["ids"]["feed"])
        minutes, value = self.facts.get(key, (None, None))
        if (minutes or 0) <= 0 or value is None:
            return "", "no-verified-minutes-or-stat"
        return value, "joined"

    def compare(self, q):
        game = q["kickoff"], q["home"], q["away"]
        fixture, market = q["fixture"], q["market"]
        ref = self.games.get(game, {})
        check = self.checks.get((fixture, market))
        issue = None
        if not fixture or check is None:
            issue = "outside-frozen-cohort"
        elif ref.get("id") != fixture or ref.get("error"):
            issue = ref.get("error") or "fixture-mismatch"
        elif check != "agree":
            issue = "market-check-" + check
        if issue:
            return dict(fixture=fixture, fixture_check=issue, before="", after="", old_value="",
                        value="", old_reason=issue, reason=issue, rule=issue)

        # Additive shadow only. Preserve the original verified and repeated-name cohorts,
        # never try to rescue a disputed link, and never infer an identity from an outcome.
        old, club, rule = q["player"], q["club"], q["rule"]
        if old and (club not in game[1:] or rule not in ("verified-sheet", "repeated-near-match")):
            raise ValueError("Unexpected original player assignment")
        new, side, method = old, club, rule
        if not old and rule == "absent-from-sheet" and ref.get("sheet"):
            new, side, method = self.resolve(game, q["source"], q["name"], q["stated_club"])
        before, why = self.result(q, old, club, rule)
        after, reason = self.result(q, new, side, method)
        return dict(fixture=fixture, fixture_check="ok", before=old or "", after=new or "",
                    old_value=before, value=after, old_reason=why, reason=reason, rule=method)


def frozen(base, archive):
    meta = document(base / "report.json")
    root = archive / "identity"
    evidence = base / "prop-name-evidence.json.gz"
    for path, key in [(root / "players.json", "map"), (root / "clubs.json", "clubs"),
                      (root / "review.json", "review"), (evidence, "evidence")]:
        if sha(path) != meta[key + "_sha256"]:
            raise ValueError("Frozen input mismatch: " + path.name)
    review = document(root / "review.json")
    index = Index(document(root / "players.json"), disputed_keys(review))
    clubs = document(root / "clubs.json")
    checks, facts = {}, {}
    with readonly(base / "shots.sqlite3") as db:
        for fixture, status in db.execute("select fixture,team_totals from match_checks"):
            for market in ("shots", "shots_on_target"):
                checks[fixture, market] = status
        for f, market, status in db.execute("select fixture,market,status from foul_checks"):
            checks[f, market] = status
        for f, p, n, c, mins, shots, target in db.execute(
                "select fixture,player,native_player,native_club,minutes,shots,shots_on_target from player_match"):
            facts[f, "shots", p, n, c] = mins, shots
            facts[f, "shots_on_target", p, n, c] = mins, target
        for f, m, p, n, c, mins, value in db.execute(
                "select fixture,market,player,native_player,native_club,minutes,value from foul_outcomes"):
            facts[f, m, p, n, c] = mins, value
    games = fixture_index(document(evidence)["fixtures"])
    for ref in games.values():
        if review.get("bad-sheet/" + str(ref.get("id")), {}).get("active_failure"):
            ref["error"] = "held-sheet"
    return Replay(index, clubs, games, checks, facts)


def audit(replay, rows, log=None):
    groups, markets, leagues = (defaultdict(Comparison) for _ in range(3))
    rules, rejected = Counter(), Counter()
    first = last = None
    for q in rows:
        error = reject(q)
        if error:
            rejected[error] += 1
            continue
        row = replay.compare(q)
        first = min(first or q["captured"], q["captured"])
        last = max(last or q["captured"], q["captured"])
        groups[row["fixture_check"]].add(row)
        if row["fixture_check"] == "ok":
            markets[q["market"]].add(row)
            league = q.get("league") or replay.clubs[q["home"]].get("current_league")
            leagues[league or "unknown"].add(row)
            rules[q["rule"]] += 1
        if log and (not row["after"] or row["before"] != row["after"] or row["value"] == ""):
            sample = {k: q[k] for k in ("key", "event", "name", "book", "market", "captured", "line", "direction")}
            log.write(json.dumps(dict(sample, **row), ensure_ascii=False) + "\n")
    return dict(first=first, last=last, rejected=dict(rejected), all=combine(groups.values()),
                accepted=groups["ok"].report(), checks={k: v.quotes for k, v in groups.items()},
                original_rules=dict(rules), markets={k: v.report() for k, v in markets.items()},
                leagues={k: v.report() for k, v in leagues.items()})


def run(base, archive, ladbrokes, output):
    replay = frozen(base, archive)
    meta = document(base / "report.json")
    other = document(ladbrokes / "report.json")
    if other["frozen_identity_commit"] != meta["private_archive"] or (
            other["frozen_research_sha256"] != sha(base / "fable_research.csv.gz")):
        raise ValueError("Ladbrokes cohort mismatch")
    output.mkdir(parents=True, exist_ok=True)
    report = dict(identity=meta["private_archive"], price_archive=other["price_archive_commit"])
    for source, root, book in [("paddy-power", base, "Paddy Power"), ("ladbrokes", ladbrokes, "Ladbrokes")]:
        path = root / "shots.sqlite3"
        with readonly(path) as db, gzip.open(output / (source + ".jsonl.gz"), "xt", encoding="utf8") as log:
            db.row_factory = sqlite3.Row
            rows = db.execute("select * from offers where source=? and book=?", (source, book))
            part = audit(replay, (dict(row) for row in rows), log)
            expected = db.execute("select count(*) from clean_prematch where source=? and book=?",
                                  (source, book)).fetchone()[0]
            if not part["all"]["quotes"] or part["all"]["before"]["with_result"] != expected:
                raise ValueError("Frozen baseline did not reproduce for " + book)
            report[book] = dict(part, database_sha256=sha(path))
    with (output / "report.json").open("x", encoding="utf8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("base", "archive", "ladbrokes", "output"):
        parser.add_argument(arg, type=Path)
    run(**vars(parser.parse_args()))
