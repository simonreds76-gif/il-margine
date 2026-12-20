"""Read-only retrospective price audit. Never use a post-match sheet as a decision-time signal."""
import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
import csv
import hashlib
import gzip
import json
from pathlib import Path
import re
import sqlite3

import fable_forward as fw
from fable_checks.oddsdirect_shadow_inputs import ODDSDIRECT_SOURCE, read_oddsdirect
from football_identity_review import fingerprint
from football_prop_names import exact


def fraction(n, d):
    return round(n/d, 6) if d else None


class Accounts:
    def __init__(self):
        self.prices = self.linked = self.results = 0
        self.names = set()
        self.mapped = set()
        self.settled = set()

    def add(self, key, pid, value):
        self.prices += 1
        self.names.add(key)
        if pid:
            self.linked += 1
            self.mapped.add(key)
            if value is not None:
                self.results += 1
                self.settled.add(key)

    def report(self):
        return dict(quotes=self.prices, with_id=self.linked, with_result=self.results,
                    quote_to_id=fraction(self.linked, self.prices),
                    id_to_result=fraction(self.results, self.linked),
                    player_fixtures=len(self.names), identified_player_fixtures=len(self.mapped),
                    with_result_player_fixtures=len(self.settled))


def unique_observations(raw):
    # Include the feed namespace even when two books reuse the same numeric event ID.
    feeds = defaultdict(list)
    for row in raw:
        feeds[row.get("source", fw.STATSHUB_SOURCE)].append(row)
    stats, unique = Counter(), []
    for feed, batch in feeds.items():
        rows, conflicts, late = fw.choose_observations(batch)
        stats["late"] += len(late)
        stats["conflicts"] += len(conflicts)
        collisions = sum(fw.obs_key(r) in conflicts for r in batch if r["offset_minutes"] < 0) if conflicts else 0
        late_rows = sum(r["offset_minutes"] >= 0 for r in batch)
        stats["conflict_rows"] += collisions
        stats["late_rows"] += late_rows
        stats["duplicates"] += len(batch) - len(rows) - late_rows - collisions
        for r in rows:
            if feed not in (fw.STATSHUB_SOURCE, fw.MOVIODDS_SOURCE):
                r["key"] = fw.digest([feed, r["key"]])
            unique.append(r)
    return unique, dict(stats)


def result_for(fact, team, market, check):
    if check != "agree":
        return None, "market-check-" + str(check)
    if fact.get("native_club") != team or "started" not in fact or (fact.get("minutes") or 0) <= 0:
        return None, "no-verified-player-outcome"
    value = fact.get(market)
    return (value, "joined") if value is not None else (None, "missing-player-stat")


def norm(text):
    if text.count(",") == 1:
        surname, given = text.split(",")
        if surname.strip() and given.strip():
            text = given + " " + surname
    return " ".join(re.sub(r"[^\w]+", " ", exact(text)).split())


def survivor(people, pid):
    seen = set()
    while pid in people and pid not in seen:
        seen.add(pid)
        row = people[pid]
        if not row.get("merged_into"):
            return pid if row.get("status") == "confirmed" else None
        pid = row["merged_into"]
    return None


class Index:
    """Only match on the exact verified sheet. The map is frozen before any name replay."""
    def __init__(self, people, blocked):
        self.people = people
        self.blocked = blocked
        self.native = defaultdict(set)
        self.hub = defaultdict(set)
        for pid, person in people.items():
            actual = survivor(people, pid)
            ids = person["ids"]
            if ids.get("feed") is not None:
                self.native[ids["feed"]].add(actual)
            if ids.get("statshub") is not None:
                self.hub[str(ids["statshub"])].add(actual)

    def match(self, link, sheet):
        reason = link["reason"]
        previous = link.get("player")
        if not sheet or len(sheet) != 2 or not all(sheet.values()) or reason not in {"absent-from-sheet", "verified-sheet"}:
            return None, None, reason
        src = link["source"]
        if src in (fw.MOVIODDS_SOURCE, ODDSDIRECT_SOURCE):
            src = "bet365"
        sid = str(link["source_id"]) if link.get("source_id") and src == "statshub" else None
        claims = self.hub.get(sid, set())
        day = link["kickoff"][:10]
        name = norm(link["name"] or "")
        hits = set()
        for club, roster in sheet.items():
            for native, label in roster:
                ids = self.native.get(native, set())
                pid = next(iter(ids)) if len(ids) == 1 else None
                if name == norm(label):
                    hits.add((pid, club))
                if not pid:
                    continue
                person = self.people[pid]
                if not any(s["club"] == club and s["status"] == "confirmed" and
                           s["from"] <= day <= (s.get("to") or "9999") for s in person.get("clubs", [])):
                    continue
                if name == norm(person.get("name") or ""):
                    hits.add((pid, club))
                for spelling in person.get("spellings", []):
                    if spelling.get("club") not in (None, club) or (spelling.get("first_seen") or "9999") >= day:
                        continue
                    trusted = spelling.get("status") == "confirmed"
                    scoped = (spelling.get("source") == src and spelling.get("club") == club
                              and spelling.get("status") == "probable")
                    if (trusted or scoped) and name == norm(spelling["text"]):
                        hits.add((pid, club))
        if len(hits) != 1 or not name:
            return None, None, "ambiguous-sheet-name" if hits else reason
        pid, club = hits.pop()
        if not pid or (link.get("club") and link["club"] != club):
            return None, None, "unmapped-or-wrong-side"
        if previous and (pid, club) != (previous, link.get("linked_club")):
            return None, None, "identity-conflict"
        person = self.people[pid]
        if sum(pid in self.native.get(n, ()) for roster in sheet.values() for n, _ in roster) != 1:
            return None, None, "duplicate-sheet-id"
        known = person["ids"].get(src)
        if (claims and claims != {pid}) or (sid and known is not None and str(known) != sid):
            return None, None, "source-id-conflict"
        if (person.get("links", {}).get(src, {}).get("status") == "review" or
                fingerprint(pid, "spelling", src, link["name"], club) in self.blocked or
                (sid and fingerprint(pid, "id", src, sid) in self.blocked)):
            return None, None, "disputed-link"
        if link["source"] == ODDSDIRECT_SOURCE and odds_disputed(
                dict(link, player=pid, linked_club=club), self.people, self.blocked):
            return None, None, "disputed-link"
        return pid, club, "scoped-id-sheet" if claims else "map-name-sheet"

def sheet_only(db, feed, eid, home, away):
    """A disagreement in the team's shots total invalidates results, not a confirmed XI."""
    ref = fw.resource(db, feed, eid, "lineups")
    if not ref:
        return None
    data = fw.observation(db, ref, feed, f"/api/v2/events/{eid}/lineups/")
    starters = {}
    sheet = fw.verified_roster(int(eid), home, away, data, starters=starters)
    if not sheet or any(len(starters.get(side, [])) != 11 for side in ("home", "away")):
        return None
    ids = [i for roster in sheet.values() for i, _ in roster]
    return sheet if None not in ids and len(ids) == len(set(ids)) else None


def fixtures(args, db, raw, people, clubs, review):
    native = {v["ids"]["feed"]: k for k, v in clubs.items() if v["ids"].get("feed")}
    by_player = {v["ids"]["feed"]: k for k, v in people.items() if v["ids"].get("feed")
                 and v["status"] == "confirmed" and not v.get("merged_into")}
    club_names = fw.ClubNames(clubs, fw.document(args.archive/"identity/leagues.json"), args.golden,
                              fw.document(args.archive/"registry/state.json")["teams"], fw.disputed_keys(review))
    scheduled = defaultdict(set)
    games = []
    for eid, league, when, h, a in db.execute(
        "select match_id, competition, when_utc, home_id, away_id from fixture "
        "where provider=? and when_utc>=? and when_utc<?", (args.feed, args.first, args.last+"T24")
    ):
        scope, kickoff = fw.COMPETITIONS.get(league), fw.utc(when)
        if not scope or not kickoff or not h or not a:
            continue
        home, away = native.get(int(h)), native.get(int(a))
        if home and away and home != away:
            games.append((eid, scope, kickoff, int(h), int(a), home, away))
            scheduled[scope, kickoff].add((home, away))
    resolve = fw.fixture_club_lookup(club_names, clubs, scheduled)
    names, keys, requested = {}, {}, set()
    for q in raw:
        home, away, club = resolve(q["scope"], q["kickoff"], q["home_text"], q["away_text"], q.get("club_text"))
        n = dict(source=q.get("source", fw.STATSHUB_SOURCE), event=q["source_event"], source_id=q["source_player"],
                 name=q["name"], kickoff=q["kickoff"], home=home, away=away, club=club)
        key = fw.source_key(n)
        keys[q["key"]] = key
        names.setdefault(key, n)
        requested.add((q["scope"], q["kickoff"], home, away))
    staged, outcomes, checks, extra = [], {}, {}, {}
    work = sqlite3.connect(":memory:")
    fw.setup(work)
    for eid, scope, kickoff, h, a, home, away in games:
        if (scope, kickoff, home, away) not in requested:
            continue
        if review.get("bad-sheet/"+eid, {}).get("active_failure"):
            data, why = None, "held-sheet"
        else:
            try:
                data, why = fw.native_result(db, work, args.feed, eid, h, a, by_player)
                if why == "shot-team-totals-differ":
                    team = sheet_only(db, args.feed, eid, h, a)
                    if team:
                        extra[eid] = {home: team["home"], away: team["away"]}
            except (AttributeError, TypeError, KeyError, ValueError):
                data, why = None, "invalid-native-evidence"
        checks[eid] = why
        fixture = dict(id=eid, kickoff=kickoff, home=home, away=away, sheet=None)
        if data:
            sheet, facts, verdict = data
            fixture["sheet"] = {home: sheet["home"], away: sheet["away"]}
            outcomes[eid] = facts, verdict
        else:
            fixture["error"] = why
        staged.append(fixture)
    work.close()
    return names, keys, staged, outcomes, checks, extra


def quarantine(names, proposals):
    """Do not allow the same vendor ID to resolve to different players across fixtures."""
    owners = defaultdict(set)
    for k, (pid, _, _) in proposals.items():
        n = names[k]
        if pid and n.get("source_id"):
            owners[n["source"], n["source_id"]].add(pid)
    for k, n in names.items():
        if len(owners.get((n["source"], n.get("source_id")), ())) > 1:
            proposals[k] = (None, None, "source-id-collision")


def odds_disputed(link, people, blocked):
    pid, club, name = link["player"], link["linked_club"], link["name"]
    for source in ("bet365", ODDSDIRECT_SOURCE):
        if (fingerprint(pid, "spelling", source, name, club) in blocked or
                people[pid].get("links", {}).get(source, {}).get("status") == "review"):
            return True
    return False


def compare(args, db, observed, cutoff):
    people, clubs, review = [fw.document(args.archive/"identity"/(k+".json")) for k in ("players","clubs","review")]
    names, keys, games, outcomes, checks, extra = fixtures(args, db, observed, people, clubs, review)
    # apply_names rebuilds automatic claims in memory. Never use those to corroborate themselves.
    frozen = Index(fw.document(args.archive/"identity/players.json"), fw.disputed_keys(review))
    direct_sources = {fw.MOVIODDS_SOURCE, ODDSDIRECT_SOURCE}
    direct_names = [n for n in names.values() if n["source"] in direct_sources]
    decisions = fw.resolve_moviodds_names(people, direct_names, games)
    for link in decisions.values():
        if link["source"] == ODDSDIRECT_SOURCE and link["player"] and odds_disputed(link, people, frozen.blocked):
            link.update(player=None, linked_club=None, reason="disputed-spelling", status="review")
    hub = [n for n in names.values() if n["source"] == fw.STATSHUB_SOURCE]
    decisions.update((fw.source_key(n), n) for n in fw.apply_names(
        people, review, hub, games, cutoff[:10], fw.squad_observations(args.archive)))
    sheets = {f["id"]: f["sheet"] for f in games}
    observed_at = {}
    for eid in sheets:
        ref = fw.resource(db, args.feed, eid, "lineups") if sheets[eid] or eid in extra else None
        if ref:
            observed_at[eid] = db.execute("select ended from observation where id=?", (ref,)).fetchone()[0]
    proposals = {}
    for k, c in decisions.items():
        eid = c.get("fixture")
        if not eid:
            proposals[k] = (None, None, "no-exact-fixture")
        elif eid in extra:
            proposals[k] = frozen.match(dict(c, reason="absent-from-sheet"), extra[eid])
        else:
            proposals[k] = frozen.match(c, sheets[eid])

    quarantine(names, proposals)

    def evaluate(eid, market, pid, club, rule):
        if not pid:
            return None, rule
        if eid not in outcomes:
            return None, checks[eid]
        facts, verdict = outcomes[eid]
        native = people[pid]["ids"]["feed"]
        team = clubs[club]["ids"]["feed"]
        return result_for(facts.get(native, {}), team, market, verdict[market])

    for q in observed:
        if q["kind"] != "price":
            continue
        k = keys[q["key"]]
        c = decisions[k]
        eid = c.get("fixture")
        primary = eid in outcomes and fw.supports_primary(c["status"], c["reason"])
        before = c["player"] if primary else None
        old, old_reason = evaluate(eid, q["market"], before, c.get("linked_club"), c["reason"])
        pid, team, rule = proposals[k]
        value, reason = evaluate(eid, q["market"], pid, team, rule)
        source = c["source"]
        yield dict(key=q["key"], source=source, book=fw.canonical_book(q["book"]), scope=q["scope"],
                   source_event=c["event"], fixture=eid, kickoff=c["kickoff"], captured_at=q["captured_at"],
                   price_ts=q.get("price_ts"), offset_minutes=q["offset_minutes"], capture="archive-update" if source == ODDSDIRECT_SOURCE else fw.label(q),
                   sheet_observed_at=observed_at.get(eid), identity_status="probable" if pid else None,
                   market=q["market"], line=q["line"], side=q["side"],
                   price=q["decimal_odds"], name=c["name"], stated_club=c["club"], source_player=c["source_id"],
                   before=before, old_value=old, old_reason=old_reason, after=pid, value=value,
                   club=team, rule=rule, reason=reason, fixture_check=checks.get(eid))

def report(rows, output):
    groups = defaultdict(lambda: (Accounts(), Accounts()))
    changes, reasons, examples = Counter(), Counter(), {}
    seen = set()
    fixtures_seen = {}
    accepted = Accounts(), Accounts()
    canonical = set(), set()
    bet365 = []
    with gzip.open(output/"quotes.csv.gz", "xt", newline="", encoding="utf-8") as handle:
        writer = None
        for r in rows:
            if r["key"] in seen:
                raise ValueError("Duplicate quote key")
            seen.add(r["key"])
            if writer is None:
                writer = csv.DictWriter(handle, fieldnames=list(r))
                writer.writeheader()
            writer.writerow(r)
            src = r["source"]
            player = r["source_player"] or (exact(r["name"]), r["stated_club"])
            key = src, r["source_event"], r["kickoff"], player
            for dims in [(), (src,), (src, r["book"]), (src, r["book"], r["scope"], r["market"])]:
                old, new = groups[dims]
                old.add(key, r["before"], r["old_value"])
                new.add(key, r["after"], r["value"])
            if r["fixture_check"] == "ok":
                accepted[0].add(key, r["before"], r["old_value"])
                accepted[1].add(key, r["after"], r["value"])
            for i, (pid, result) in enumerate(((r["before"], r["old_value"]), (r["after"], r["value"]))):
                if result is not None:
                    if not pid or not r["fixture"] or r["fixture_check"] != "ok":
                        raise ValueError("Unverified result")
                    canonical[i].add((r["fixture"], pid))
            if r["after"] and r["book"] == "Bet365" and src in (fw.STATSHUB_SOURCE, fw.MOVIODDS_SOURCE):
                bet365.append(dict(r, kind="price", player_identity_id=r["after"]))
            if r["fixture"]:
                fixtures_seen[r["fixture"]] = r["fixture_check"]
            reasons[src, r["old_reason"], r["reason"]] += 1
            if r["before"] != r["after"]:
                change = "added" if not r["before"] else "held" if not r["after"] else "reassigned"
                if change == "added" and r["fixture_check"] != "ok":
                    change = "id_only_excluded"
                changes[change] += 1
                examples.setdefault((change, *key), {k:r[k] for k in (
                    "source", "fixture", "name", "before", "after", "rule", "reason")})
            elif r["old_value"] != r["value"]:
                raise ValueError("Unexplained result change for an unchanged player")
    if not seen:
        raise ValueError("No eligible prices")
    before, after = canonical
    return dict(
        accepted_fixtures=dict(before=accepted[0].report(), after=accepted[1].report()),
        canonical_result_players=dict(before=len(before), after=len(after),
                                      added=len(after-before), lost=len(before-after)),
        bet365_agreement=fw.bet365_agreement(bet365),
        mode="retrospective only, no decision-time use", fixtures=dict(Counter(fixtures_seen.values())),
        changed_quotes=dict(changes), changed_player_fixtures=list(examples.values()),
        coverage=[dict(group=list(k), before=a.report(), after=b.report()) for k,(a,b) in sorted(groups.items())],
        reasons=[dict(source=s, before=b, after=a, quotes=n) for (s,b,a),n in sorted(reasons.items())])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "golden", "warehouse", "out"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--props", type=Path)
    parser.add_argument("--value", type=Path)
    parser.add_argument("--oddsdirect-only", action="store_true")
    for name in ("first", "last"):
        parser.add_argument("--"+name, type=date.fromisoformat, required=True)
    parser.add_argument("--feed", default="bsd")
    args = parser.parse_args()
    if args.first > args.last:
        parser.error("Start date is after end date")
    cutoff = (args.last + timedelta(days=1)).isoformat()+"T00:00:00Z"
    args.first, args.last = args.first.isoformat(), args.last.isoformat()
    if args.out.exists():
        parser.error("Choose a new audit directory")
    revision = (args.archive/"revision.txt").read_text(encoding="ascii").strip()
    adapter_rejections = {}
    if args.oddsdirect_only:
        raw, files, adapter_rejections = read_oddsdirect(args, cutoff)
    else:
        if args.props is None or args.value is None:
            parser.error("--props and --value are required for the forward inputs")
        raw, inputs, errors, _ = fw.read_inputs(args, cutoff)
        if errors:
            raise ValueError(f"Invalid input files: {len(errors)}")
        files = len(inputs)
    observed, rejected = unique_observations(raw)
    # Include Theo observations in the existing source-ID conflict checks, never in the price denominator.
    prices, price_rejections = unique_observations(r for r in raw if r["kind"] == "price")
    del prices
    checksum = hashlib.sha256()
    for row in observed:
        checksum.update(bytes.fromhex(fw.digest(row)))
    del raw
    args.out.mkdir(parents=True, exist_ok=False)
    with sqlite3.connect(args.warehouse.resolve().as_uri()+"?mode=ro", uri=True) as db:
        db.execute("begin")
        audit = report(compare(args, db, observed, cutoff), args.out)
    audit.update(archive=revision, first=args.first, last=args.last, observed_sha256=checksum.hexdigest(),
                 all_rejections=rejected, price_rejections=price_rejections, inputs=files)
    if args.oddsdirect_only:
        audit.pop("bet365_agreement")
        audit["adapter_rejections"] = adapter_rejections
    (args.out/"report.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print(json.dumps(audit["coverage"][0]))


if __name__ == "__main__":
    main()
