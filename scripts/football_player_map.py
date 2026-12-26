"""Build private player identities and club spells from dated squads and confirmed match sheets."""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
from itertools import combinations, groupby
import json
from pathlib import Path
import sys
import re
import zlib

import football_bet365_names as bet365_names
import football_identity_review as reporting
import football_portrait_decisions as portraits
import football_prop_projection as props
from football_identity_names import ClubNames
from football_identity_notice import due
from football_pitchapi_map import enrich, games as pitch_games
from football_identity_map import extend_map, read_json
from football_identity_evidence import ArchivedBodies, SheetError, packed, read_evidence, utc_day, verified_sheet


def native(value):
    return type(value) is int and value > 0


def repair_roster_collisions(people, profiles, entries, national, national_names=None):
    """Undo a roster-row collision only after the registry has separated both players."""
    by_id = {p["ids"]["feed"]: p for p in people.values() if "feed" in p["ids"]}
    entries = list(entries)
    witnesses = {(national[t], e.get("player_id"), e.get("name"), e.get("date_of_birth"))
                 for t, e in entries if t in national and e.get("team_id") == t and native(e.get("player_id"))}
    repaired = 0
    for team, entry in entries:
        wrong, actual = entry.get("id"), entry.get("player_id")
        if not (native(wrong) and native(actual) and wrong != actual and team in national
                and entry.get("team_id") == team and actual in profiles):
            continue
        old, correct = by_id.get(wrong), by_id.get(actual)
        if not old or not correct or any(p.get("merged_into") or p["status"] != "confirmed"
                                         for p in (old, correct)):
            continue
        name, dob = entry.get("name"), entry.get("date_of_birth")
        if not name or not dob or any((p.get("name"), p.get("date_of_birth")) != (name, dob)
                                      for p in (correct, profiles[actual])):
            continue
        selected = profiles[actual].get("national_team")
        if selected != national[team]:
            # Two roster IDs can represent the same national side. Require
            # matching entries on both rosters, never a name-only team merge.
            names = national_names or {}
            if (not names.get(selected) or names[selected] != names.get(national[team])
                    or (selected, actual, name, dob) not in witnesses):
                continue
        current = profiles.get(wrong, {})
        if current.get("national_team") or old.get("national_team") != national[team]:
            continue
        if old.get("clubs") and current.get("name") and current.get("date_of_birth"):
            # The old roster key belongs to a different registered club player.
            if (current["name"] == old.get("name") != name
                    and current["date_of_birth"] == old.get("date_of_birth") != dob):
                old["national_team"] = None
            continue
        if (old.get("name") != name or old.get("date_of_birth") != dob
                or old.get("clubs") or old.get("position")):
            continue
        proof = old.get("links", {}).get("pitchapi", {})
        label = proof.get("native_name")
        if not (proof.get("automatic") and proof.get("status") == "confirmed"
                and proof.get("rule") == "fixture-name-shirt" and proof.get("fixture")
                and label and label != name and label == proof.get("source_name")
                and proof.get("native_shirt") and proof["native_shirt"] == proof.get("source_shirt")):
            continue
        if current.get("name") not in (None, label):
            continue
        old.update(name=label, national_team=None, date_of_birth=None, position=proof.get("native_position"))
        repaired += 1
    return repaired


def retire_reviewed_callups(archive, people, clubs, profiles, review, as_of):
    from football_squad_registry import worldcup_registrations

    registry = archive / "registry"
    state = read_json(registry / "state.json")
    _, decisions, conflicts = worldcup_registrations(registry, state, people, clubs)
    active = set()
    if conflicts:
        by_feed = {p["ids"]["feed"]: p for p in people.values() if "feed" in p["ids"]}
        for (pid, team), slots in conflicts.items():
            key = f"worldcup-slot-conflict/{team}/{pid}"
            active.add(key)
            approved = {d["evidence"]["id"] for d in decisions if d["evidence"]["player_id"] == pid
                        and d["evidence"]["team_id"] == team}
            pending = [{k: s.get(k) for k in ("id", "jersey_number", "position", "club", "date_of_birth")}
                       for s in slots if s.get("id") not in approved]
            hold(review, key, "worldcup-slot-conflict", team_id=team, player_id=pid)
            review[key]["slots"] = sorted(pending, key=lambda s: str(s["id"]))
            # Discard only a leftover roster-only assignment, never independent team evidence.
            old = by_feed.get(pid)
            if (old and not old.get("clubs") and not old.get("position") and not old.get("merged_into")
                    and not profiles.get(pid, {}).get("national_team")
                    and clubs.get(old.get("national_team"), {}).get("ids", {}).get("feed") == team
                    and any(old.get("name") == s.get("name") and old.get("date_of_birth") == s.get("date_of_birth")
                            for s in slots)):
                old["national_team"] = None
    for key, item in review.items():
        if item.get("kind") == "worldcup-slot-conflict" and key not in active:
            resolve(item, as_of)
    for row in decisions:
        target, old = people[row["player_id"]], people[row["previous_player"]]
        # Never clear a current sighting, an independent club identity or a different team.
        if (profiles.get(target["ids"]["feed"], {}).get("national_team") == row["team"]
                and target.get("national_team") == row["team"]
                and old.get("national_team") == row["previous_team"]
                and not profiles.get(old["ids"]["feed"], {}).get("national_team")
                and not old.get("clubs") and not old.get("position")):
            old["national_team"] = None


def hold(review, key, kind, **fields):
    item = review.setdefault(key, {"kind": kind, "status": "review", **fields})
    if item.get("status") == "resolved" and item.get("resolution") == "source-corrected":
        item["status"] = "review"


def resolve(item, day, resolution="source-corrected"):
    if item.get("status") != "resolved":
        item.update(status="resolved", resolved_at=day, resolution=resolution)


def open_count(review):
    return sum(reporting.is_open(item) for item in review.values())


def sheets(archive, cache, review, as_of, legacy):
    folder = archive / "match-evidence-v1/fixtures"
    if cache and not folder.is_dir():
        raise ValueError("Missing shared fixtures directory")
    paths = {p.parent.name: p for p in folder.glob("*/current.json")}
    bodies = ArchivedBodies(archive)
    # Include missing prior pointers so a broken backup cannot silently remove a club spell.
    for ordinal, key in enumerate(sorted(paths.keys() | cache.keys()), 1):
        path = paths.get(key)
        private_key = f"bad-sheet/{key}"
        raw = path.read_bytes() if path is not None else b""
        try:
            if path is None:
                raise SheetError("missing fixture pointer")
            sheet = verified_sheet(raw, key, bodies, as_of)
        except SheetError as exc:
            item = review.setdefault(private_key, {"kind": "bad-sheet", "fixture": int(key) if key.isdecimal() else key})
            ref = item.get("reference")
            if not isinstance(ref, str) or not re.fullmatch(r"FS-[a-f0-9]{16}", ref):
                fingerprint = hashlib.sha256(key.encode() + b"\0" + raw).hexdigest()[:16]
                item["reference"] = "FS-" + fingerprint
            if not item.get("active_failure"):
                item["status"] = "review"
            item.update(active_failure=True, reason=str(exc))
            print(f"Fixture {item['reference']} (private fixture index {ordinal}): {exc}", file=sys.stderr)
            if legacy:
                raise ValueError("Unverified fixture during checkpoint migration") from None
            yield key, cache.get(key), False
            continue
        if private_key in review:
            item = review[private_key]
            item["active_failure"] = False
            resolve(item, as_of)
        if sheet is None:
            cache.pop(key, None)
            continue
        cache[key] = sheet
        yield key, sheet, True


def clear_other_nationals(archive, people, profiles, national):
    """Undo call-ups once read from the plain squad list of a side that is not at the World Cup.

    Only when that list is the player's one source. The player and ID stay."""
    finalists = read_json(archive / "registry/state.json").get("worldcup", {}).get("ids")
    if not finalists:
        return
    others = {key: team for team, key in national.items() if team not in finalists}
    master = read_json(archive / "registry/players.json")
    for row in people.values():
        pid, team = row["ids"].get("feed"), others.get(row.get("national_team"))
        if (team is not None and master.get(str(pid), {}).get("team_id") == team
                and not profiles.get(pid, {}).get("national_team")):
            row["national_team"] = None


def collect(archive, clubs, review, as_of, cache, legacy):
    registry = archive / "registry"
    master = read_json(registry / "players.json")
    state = read_json(registry / "state.json")
    stamps = state["squads"]
    finalists = set(state.get("worldcup", {}).get("ids", []))
    by_team = {row["ids"]["feed"]: row for row in clubs.values() if "feed" in row["ids"]}
    profiles, events = {}, set()
    national_seen = {}

    def observe(pid, team, day, source):
        club = by_team.get(team)
        if club is None:
            hold(review, f"unknown-club/{team}", "unknown-club", team_id=team)
        elif club["national"]:
            if day > national_seen.get(pid, ("", None))[0]:
                national_seen[pid] = (day, club["id"])
            elif national_seen[pid][0] == day and national_seen[pid][1] != club["id"]:
                national_seen[pid] = (day, None)
                hold(review, f"national-conflict/{pid}/{day}", "national-conflict", player_id=pid, date=day)
        else:
            events.add((day, pid, club["id"], source))

    for key, row in master.items():
        pid = int(key)
        if not native(pid) or str(pid) != key:
            raise ValueError("Invalid registry player ID")
        profiles[pid] = {k: row.get(k) for k in ("name", "date_of_birth", "position")}
        team = row.get("national_team_id")
        if team is not None:
            if team in by_team:
                profiles[pid]["national_team"] = by_team[team]["id"]
            else:
                hold(review, f"unknown-club/{team}", "unknown-club", team_id=team)

    # teams.json and the player master keep a single team. The dated squad files retain both
    # sightings when two squads claim the same person.
    squad_dir = registry / "squads"
    if not squad_dir.is_dir() and any(p.get("team_id") for p in master.values()):
        raise ValueError("Missing squad evidence")
    for path in sorted(squad_dir.glob("*.json")):
        team = int(path.stem)
        # A generic squad listing is not evidence of a World Cup call-up.
        if team in finalists or (finalists and by_team.get(team, {}).get("national")):
            continue
        day = utc_day(stamps[path.stem])
        if day > as_of:
            continue
        for row in read_json(path):
            pid = row.get("id")
            if native(pid):
                profiles.setdefault(pid, {"name": row.get("name")})
                observe(pid, team, day, "squad list")

    checked, missing = set(), set()
    fixtures = held = 0
    for key, sheet, verified in sheets(archive, cache, review, as_of, legacy):
        fixtures += int(verified)
        held += int(not verified)
        if sheet is None:
            continue
        day, sides = sheet
        event = int(key)
        if verified:
            checked.add(event)
        for side in ("home", "away"):
            team, people = sides[side]
            for index, (pid, name, position) in enumerate(people):
                if pid is None:
                    review_key = f"missing-player-id/{event}/{side}/{index}"
                    missing.add(review_key)
                    hold(review, review_key, "missing-player-id",
                         fixture=event, side=side, name=name, date=day)
                    continue
                profile = profiles.setdefault(pid, {})
                for field, value in (("name", name), ("position", position)):
                    if not profile.get(field):
                        profile[field] = value
                observe(pid, team, day, "line-up")
    for review_key, item in review.items():
        if item.get("kind") == "unknown-club" and item.get("team_id") in by_team:
            resolve(item, as_of)
        if item.get("kind") == "missing-player-id" and item.get("fixture") in checked and review_key not in missing:
            resolve(item, as_of)
    for pid, (_, club) in national_seen.items():
        profiles[pid].setdefault("national_team", club)
    return profiles, events, fixtures, held


def club_conflict(review, player, a, b, first, last):
    a, b = sorted((a, b))
    key = f"club-conflict/{player}/{a}/{b}"
    hold(review, key, "club-conflict", player=player, clubs=[a, b], first_seen=first, last_seen=last)
    item = review[key]
    item["first_seen"] = min(first, item["first_seen"])
    item["last_seen"] = max(last, item["last_seen"])
    return item


def mark_overlaps(player, sightings, review, disputed):
    # A rival club inside a monthly range may be close to a discarded interior sighting.
    # Flag the uncertainty without adding an invented observation to either spell.
    if len({club for _, club, _ in sightings}) < 2:
        return
    for _, month in groupby(sorted(sightings), key=lambda row: row[0][:7]):
        rows = list(month)
        bounds = defaultdict(list)
        for stamp, club, source in rows:
            if source == "squad list":
                bounds[club].append(stamp)
        for club, dates in bounds.items():
            first, last = dates[0], dates[-1]
            for stamp, other, _ in rows:
                if other != club and first < stamp < last:
                    club_conflict(review, player, club, other, first, last)["overlapping_range"] = True
                    disputed[club].update((first, last))
                    disputed[other].add(stamp)


def fold_spells(player, sightings, review, initial=None):
    prior, seen, lineup = initial or ([], {}, None)
    spells = [row.copy() for row in prior]
    recent = {c: date.fromisoformat(d) for c, d in seen.items()}
    disputed_dates = defaultdict(set)
    mark_overlaps(player, sightings, review, disputed_dates)
    last_lineup = (lineup[0], date.fromisoformat(lineup[1])) if lineup else None
    for stamp, group in groupby(sorted(sightings), key=lambda r: r[0]):
        day = date.fromisoformat(stamp)
        active = {club: seen for club, seen in recent.items() if day - seen <= timedelta(days=14)}
        rows = list(group)
        clubs = {club for _, club, _ in rows}
        lineups = {club for _, club, source in rows if source == "line-up"}
        for a, b in combinations(sorted(active.keys() | clubs), 2):
            if a not in clubs and b not in clubs:
                continue
            first = min(active.get(a, day), active.get(b, day)).isoformat()
            club_conflict(review, player, a, b, first, stamp)
            for member in (a, b):
                observed = day if member in clubs else active[member]
                disputed_dates[member].add(observed.isoformat())
        recent = active | dict.fromkeys(clubs, day)
        choices = lineups or clubs
        if len(choices) != 1:
            continue
        club = next(iter(choices))
        if lineups:
            last_lineup = (club, day)
        elif last_lineup and club != last_lineup[0] and day - last_lineup[1] <= timedelta(days=14):
            continue
        if not spells or spells[-1]["club"] != club:
            if spells:
                spells[-1]["to"] = (day - timedelta(days=1)).isoformat()
            spells.append({"club": club, "from": stamp, "to": None, "how": "line-up" if lineups else "squad list"})
        spells[-1]["last_seen"] = stamp
    for spell in spells:
        disputed = any(spell["from"] <= d <= spell["last_seen"] for d in disputed_dates[spell["club"]])
        if disputed:
            spell["status"] = "review"
        else:
            spell.setdefault("status", "confirmed")
    last = [last_lineup[0], last_lineup[1].isoformat()] if last_lineup else None
    return [spells, {c: d.isoformat() for c, d in recent.items()}, last]


def keep_prior_spells(player, previous, current, review):
    """Keep an earlier published spell as a closed, disputed record if late evidence supersedes it."""
    for old in previous:
        if any(s["club"] == old["club"] and s["from"] <= old["last_seen"] and
               old["from"] <= s["last_seen"] for s in current):
            continue
        current.append(dict(old, to=old["to"] or old["last_seen"], status="review"))
        hold(review, f"superseded-spell/{player}/{old['from']}/{old['club']}", "superseded-spell",
             player=player, club=old["club"], first_seen=old["from"], last_seen=old["last_seen"])
    return sorted(current, key=lambda s: (s["from"], s["club"]))


def map_bytes(rows):
    # Compact, one record per line so a changed player has a readable Git diff.
    lines = (json.dumps(k) + ":" + json.dumps(rows[k], ensure_ascii=False, separators=(",", ":"), sort_keys=True)
             for k in sorted(rows))
    return ("{\n" + ",\n".join(lines) + "\n}\n").encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def daily_evidence(folder, events, cutoff, by_feed, review):
    """Resume at the month boundary. Changed historical facts invalidate the saved state."""
    files = {p.name[:7]: p for p in folder.glob("????-??.json.gz")}
    months = set(files) | {day[:7] for day, _, _, how in events if how == "squad list"}
    closed = {month for month in months if month < cutoff}
    path = folder.parent / "club-replay.json.gz"
    saved = json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}
    if saved.get("files", {}).keys() - files.keys():
        raise ValueError("Missing historical club journal")
    if not closed:
        sightings, changes = read_evidence(folder, events)
        return sightings, {}, changes

    history = {e for e in events if e[0][:7] < cutoff}
    # A squad that refreshes this month drops out of this set. Its older facts remain in the
    # journal. A newly seen backdated squad or a corrected historical sheet triggers a rebuild.
    squads = defaultdict(list)
    lineups = []
    for day, pid, club, source in history:
        if source == "squad list":
            squads[day, club].append(pid)
        else:
            lineups.append((day, pid, club, source))
    roster_hashes = {digest(json.dumps([day, club, sorted(pids)]).encode())
                     for (day, club), pids in squads.items()}
    sheet_hash = digest(json.dumps(sorted(lineups)).encode())
    # Hash the compressed bytes so a restored or edited old journal cannot go unnoticed.
    hashes = {month: digest(files[month].read_bytes()) for month in closed if month in files}
    sightings, changes = read_evidence(folder, events - history, months - closed)
    if (saved.get("month") == cutoff and saved["files"] == hashes and saved["sheets"] == sheet_hash
            and roster_hashes.issubset(saved["squads"])):
        return sightings, saved["states"], changes

    earlier, migrated = read_evidence(folder, history, closed)
    states = {by_feed[pid]: fold_spells(by_feed[pid], rows, review) for pid, rows in earlier.items()}
    changes.update(migrated)
    for target, body in migrated.items():
        hashes[target.name[:7]] = digest(body)
    changes[path] = packed({"month": cutoff, "files": hashes, "sheets": sheet_hash,
                            "squads": sorted(roster_hashes), "states": states})
    return sightings, states, changes


def build(archive, as_of, dry_run=False, pitchapi_root=None, *, bet365=False, report_at=None):
    if report_at is not None and not bet365:
        raise ValueError("Reporting requires the combined private writer")
    if bet365 and pitchapi_root is None:
        raise ValueError("Missing golden spelling tables")
    identity = archive / "identity"
    path, review_path = identity / "players.json", identity / "review.json"
    evidence = identity / "club-observations"
    if evidence.is_dir() and not path.exists():
        raise ValueError("Cannot reseed players with existing club observations")
    people = read_json(path) if path.exists() else {}
    review = read_json(review_path) if review_path.exists() else {}
    before = {key: row.copy() for key, row in people.items()}
    cache_path = identity / "verified-lineups.json.gz"
    saved_cache = json.loads(gzip.decompress(cache_path.read_bytes())) if cache_path.exists() else {}
    cache = saved_cache.copy()
    clubs = read_json(identity / "clubs.json")
    profiles, events, fixtures, held = collect(archive, clubs, review, as_of, cache,
                                               bool(people) and not cache_path.exists())
    decisions, player_links, fixture_decisions = portraits.load(identity / "decisions.jsonl", clubs)
    fixture_spellings = [r for r in fixture_decisions if r["scope"] == "fixture-spelling"]
    starters = [r for r in fixture_decisions if r["scope"] == "fixture-starter" and r["date"] <= as_of]
    if starters and pitchapi_root is not None:
        months = {r["date"][:7] for r in starters}
        saved_games = pitch_games(pitchapi_root, as_of, finished_months=months)
        matches = (game for _, _, _, game, _ in saved_games)
        observations = portraits.reviewed_starters(starters, people, clubs, matches, as_of)
        events.update(observations)
        print(f"Reviewed starter observations: {len(observations)} from {len(starters)} decisions")
    if decisions and (archive / props.PROJECTION).exists():
        saved = props.load_projection(archive)["fixtures"]
        teams = {r["ids"]["feed"]: k for k, r in clubs.items() if "feed" in r["ids"]}
        games = props.archive_fixtures(archive, saved, teams, cache, review, with_kit=True)
        portraits.verified_registrations(decisions, games, profiles, events, as_of)
    entries = ((int(path.stem), entry) for path in sorted((archive / "registry/worldcup").glob("*.json"))
               for entry in read_json(path))
    national = {c["ids"]["feed"]: k for k, c in clubs.items() if c.get("national") and "feed" in c["ids"]}
    repaired = repair_roster_collisions(people, profiles, entries, national,
                                        {key: clubs[key].get("name") for key in national.values()})
    by_feed, added = extend_map(people, profiles, "IMP", 6)
    clear_other_nationals(archive, people, profiles, national)
    sightings, states, changes = daily_evidence(evidence, events, as_of[:7], by_feed, review)
    if sightings.keys() - by_feed.keys() or states.keys() - people.keys():
        raise ValueError("Historical club evidence has an unknown player")
    for pid in by_feed:
        row = people[by_feed[pid]]
        spells, _, _ = fold_spells(row["id"], sightings.get(pid, []), review, states.get(row["id"]))
        row["clubs"] = keep_prior_spells(row["id"], row.get("clubs", []), spells, review)
    extra = {"roster_collisions_repaired": repaired}
    fixtures_seen = {}
    if pitchapi_root is not None:
        listings = read_json(archive / "registry/state.json").get("teams", {})
        leagues = read_json(identity / "leagues.json")
        saved = []
        if (archive / props.PROJECTION).exists():
            projection = props.load_projection(archive)
            saved = projection["fixtures"] + projection.get("pitchapi_fixtures", [])
        club_ids = {r["ids"]["feed"]: k for k, r in clubs.items() if "feed" in r["ids"]}
        native_fixtures = props.archive_fixtures(archive, saved, club_ids, cache, review, with_kit=True)
        extra = enrich(pitchapi_root, people, clubs, leagues, review, native_fixtures, as_of, listings)
        if bet365:
            problems = []
            journal, fixtures_seen = bet365_names.observe(archive, as_of, problems)
            extra.update(bet365_names.add_spellings(pitchapi_root, fixtures_seen, people, clubs, leagues,
                                                    listings, review, as_of, problems))
            extra["review_by_kind"] = reporting.open_by_kind(review)
            if not dry_run:
                changes[journal] = packed(fixtures_seen)
        if bet365 and (archive / props.PROJECTION).exists():
            index = ClubNames(clubs, leagues, pitchapi_root, listings, reporting.disputed_keys(review))
            counts, coverage = props.replay(archive, people, clubs, review, cache, as_of, index, events)
            extra.update(counts)
            if not dry_run:
                changes[archive / props.COVERAGE] = packed(coverage)
            extra["review_by_kind"] = reporting.open_by_kind(review)
        reporting.apply_disputes(people, clubs, review)
    choices = portraits.apply(decisions, people, by_feed)
    portraits.apply_player_links(player_links, people, review, as_of)
    portraits.apply_fixture_spellings(fixture_spellings, people, clubs, as_of)
    retire_reviewed_callups(archive, people, clubs, profiles, review, as_of)
    if not dry_run and (pitchapi_root is not None or fixture_spellings):
        changes[identity / "clubs.json"] = (json.dumps(clubs, ensure_ascii=False, sort_keys=True, indent=2)
                                            + "\n").encode("utf-8")
    if player_links:
        extra["review_by_kind"] = reporting.open_by_kind(review)
    if choices:
        extra["portrait_decisions"] = portraits.counts(choices)
        if not dry_run:
            changes[identity / "portrait-decisions.json"] = map_bytes(choices)
    for key, row in people.items():
        row.setdefault("clubs", [])
        for field in ("national_team", "name", "date_of_birth", "position"):
            row.setdefault(field, None)
        row.setdefault("created", as_of)
        if row != before.get(key):
            row["updated"] = as_of
    if report_at is not None:
        club_index = ClubNames(clubs, leagues, pitchapi_root, listings, reporting.disputed_keys(review))
        report, sample_path, draw = reporting.prepare(archive, pitchapi_root, people, clubs, review,
                                                      fixtures_seen, report_at, club_index)
        extra.update(upcoming_review_items=len(due(report, report_at)), weekly_eligible=draw["eligible"],
                     weekly_sample=len(draw["links"]))
        if not dry_run:
            changes[identity / "review-report.json"] = map_bytes(report)
            if not sample_path.exists():
                changes[sample_path] = map_bytes(draw)
    if not dry_run:
        if not cache_path.exists() or cache != saved_cache:
            changes[cache_path] = packed(cache)
        changes[path] = map_bytes(people)
        changes[review_path] = map_bytes(review)
        for target, data in changes.items():
            if target.is_file() and target.read_bytes() == data:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            replace_file(target, data)
    return {"players": len(people), "new_players": added, "confirmed_lineups": fixtures,
            "club_spells": sum(len(p["clubs"]) for p in people.values()), "review_items": open_count(review),
            "held_fixtures": held, **extra}


def replace_file(path, data):
    pending = path.with_suffix(".tmp")
    pending.write_bytes(data)
    pending.replace(path)


def resolve_review(archive, key, day, dry_run):
    path = archive / "identity/review.json"
    review = read_json(path)
    if key not in review:
        raise ValueError("Unknown review item")
    if review[key].get("status") != "resolved":
        resolve(review[key], day, "manual")
        if not dry_run:
            replace_file(path, map_bytes(review))
    return {"review_items": open_count(review)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--pitchapi-root", type=Path, help="golden checkout containing the saved sheets and spellings")
    parser.add_argument("--review-report", action="store_true", help="build the private review report and weekly draw")
    parser.add_argument("--hold-sample", nargs=2, metavar=("ISO_WEEK", "ROW"),
                        help="hold the automatic link identified by its one-based row in a saved private draw")
    parser.add_argument("--bet365-scorers", action="store_true", help="include the saved private scorer spellings")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resolve-review", metavar="PRIVATE_KEY", help="resolve one item in the private review file")
    args = parser.parse_args()
    try:
        now = datetime.now(timezone.utc)
        day = now.date().isoformat()
        if args.hold_sample:
            week, number = args.hold_sample
            if not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", week):
                raise ValueError("Invalid weekly sample")
            folder = args.archive / "identity"
            draw = read_json(folder / "spot-checks" / (week + ".json"))
            if draw["week"] != week:
                raise ValueError("Invalid weekly sample")
            review = read_json(folder / "review.json")
            reporting.record_dispute(draw, int(number), review)
            players, clubs = (read_json(folder / name) for name in ("players.json", "clubs.json"))
            reporting.apply_disputes(players, clubs, review)
            if not args.dry_run:
                replace_file(folder / "review.json", map_bytes(review))
                replace_file(folder / "players.json", map_bytes(players))
                replace_file(folder / "clubs.json", (json.dumps(clubs, sort_keys=True, indent=2, ensure_ascii=False)
                                                      + "\n").encode())
            report = {"review_items": open_count(review)}
        elif args.resolve_review is None:
            report = build(args.archive, day, args.dry_run, args.pitchapi_root, bet365=args.bet365_scorers,
                           report_at=now if args.review_report else None)
        else:
            report = resolve_review(args.archive, args.resolve_review, day, args.dry_run)
    except (KeyError, OSError, ValueError, TypeError, AttributeError, EOFError, zlib.error):
        parser.exit(1, "Could not build player identities. Check the private registry, maps and match evidence.\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
