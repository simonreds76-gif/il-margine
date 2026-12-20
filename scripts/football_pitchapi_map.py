"""Attach reviewed log bridges and dated PitchAPI evidence to the private football map."""
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from html import unescape
import gzip
from itertools import chain
import json
import re

from football_pitchapi_fixture import propose, number, position, rotated_observation
from football_prop_names import fixture_index, utc
from football_identity_review import disputed_keys, fingerprint, open_by_kind
import football_club_fixture_spellings as fixture_spellings
from football_identity_names import ClubNames, LEAGUES, folded, read_optional, valid_text


def bridge_claims(crosswalk):
    by_pitch, by_log, names = defaultdict(set), defaultdict(set), defaultdict(set)
    disputed = set()
    for data in crosswalk.values():
        for pid, row in data["players"].items():
            old = str(row["id"])
            by_pitch[pid].add(old)
            by_log[old].add(pid)
            if valid_text(row.get("name")):
                names[pid].add(row["name"])
        for row in data["conflicts"]:
            pid = row["pitch_id"]
            disputed.add(pid)
            for old in row["old_ids"]:
                by_pitch[pid].add(old)
                by_log[old].add(pid)
    clean = {pid: old for pid, claims in by_pitch.items() for old in claims
             if len(claims) == len(by_log[old]) == 1 and pid not in disputed}
    return by_pitch, by_log, clean, names


def games(root, as_of, *, require_saved=True, finished_months=None):
    folder = root / "data/goalscorer/pitchapi"
    files = [path for path in sorted(folder.glob("*/*.json.gz"))
             if re.fullmatch(r"[0-9]{4}-[0-9]{2}\.json\.gz", path.name)
             and re.sub(r"-[0-9]{4}-[0-9]{4}$", "", path.parent.name) in LEAGUES]
    if require_saved and not files:
        raise ValueError("Missing saved PitchAPI sheets")
    for path in files:
        if finished_months is not None and path.name[:7] not in finished_months:
            continue
        scope = re.sub(r"-[0-9]{4}-[0-9]{4}$", "", path.parent.name)
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            month = json.load(handle)
        if month.get("league", scope) != scope:
            raise ValueError("Inconsistent league on saved sheets")
        for game in month["matches"].values():
            day = date.fromisoformat(game["date"]).isoformat()
            if day <= as_of:
                yield scope, day, day, game, game.get("lineups") or {}
    if finished_months is not None:
        return
    for row in read_optional(folder.parent/"pitchapi-upcoming-lineups.json").get("fixtures", []):
        day = date.fromisoformat(row["time_utc"][:10]).isoformat()
        seen = date.fromisoformat(row["fetched_at"][:10]).isoformat()
        if row["league"] in LEAGUES and seen <= as_of:
            yield row["league"], day, seen, row, row


def observations(root, crosswalk, as_of):
    teams, players = defaultdict(set), defaultdict(set)
    lineup_ids = set()
    fixture_ids = defaultdict(set)
    fixture_keys = defaultdict(set)
    confirmed_club_sheets = set()
    completed_results = set()
    for scope, data in crosswalk.items():
        for tid, name in data["teams"].items():
            teams[tid].add((scope, name, "", "logs"))
    for scope, day, seen, game, lineups in games(root, as_of):
        sides = {}
        for side in ("home", "away"):
            team = game[side]
            tid = team.get("team_id") or team.get("id")
            sides[side] = tid
            if tid and valid_text(team.get("name")):
                teams[tid].add((scope, team["name"], seen, "pitchapi"))
        kickoff = utc(game.get("time_utc"))
        fixture_key = (kickoff, sides["home"], sides["away"])
        fixture_id = game.get("match_id") or game.get("id")
        fixture_ids[fixture_key].add(fixture_id)
        if fixture_id:
            fixture_keys[fixture_id].add(fixture_key)
        if fixture_id and kickoff and day <= as_of and sides["home"] and sides["away"] and all(
            (sheet := lineups.get(side) or {}).get("confirmed") is True
            and sheet.get("starters")
            and sheet.get("team_id", sides[side]) == sides[side]
            and valid_text(game[side].get("name"))
            for side in ("home", "away")
        ):
            confirmed_club_sheets.add((fixture_id, fixture_key, game["home"]["name"], game["away"]["name"]))
            result = fixture_spellings.completed_result(game, sides)
            if result is not None:
                completed_results.add((fixture_id, scope, fixture_key, result))
        for side, tid in sides.items():
            sheet = lineups.get(side) or {}
            listed = (sheet.get("starters") or []) + (sheet.get("subs") or [])
            # A listing on either side keeps a review in scope. Matching still requires confirmation.
            lineup_ids.update(row["id"] for row in listed if isinstance(row, dict) and row.get("id"))
            if not tid or sheet.get("confirmed") is not True:
                continue
            shirts = Counter(number(r.get("no")) for r in listed)
            other = lineups.get("away" if side == "home" else "home") or {}
            opposite = {r.get("id") for r in (other.get("starters") or []) + (other.get("subs") or [])}
            own_ids = Counter(r.get("id") for r in listed)
            for row in listed:
                if row.get("id") and valid_text(row.get("name")):
                    players[row["id"]].add((tid, sides["home"], sides["away"], day, seen,
                                            row["name"], row.get("date_of_birth") or "", True, kickoff,
                                            number(row.get("no")) if shirts[number(row.get("no"))] == 1 else None,
                                            position(row.get("pos")), row["id"] in opposite or own_ids[row["id"]] != 1))
        for row in game.get("players", []):
            if (row.get("team") in sides.values() and row.get("id") and valid_text(row.get("name"))
                    and float((row.get("s") or {}).get("minutes_played") or 0) > 0):
                players[row["id"]].add((row["team"], sides["home"], sides["away"], day, seen,
                                        row["name"], row.get("date_of_birth") or "", False, kickoff, None, None, False))
    duplicates = {key for key, ids in fixture_ids.items() if len(ids) > 1}
    confirmed_club_sheets = {
        (key, home, away) for ref, key, home, away in confirmed_club_sheets
        if key not in duplicates and len(fixture_keys[ref]) == 1
    }
    completed_results = {(scope, *key, result) for ref, scope, key, result in completed_results
                         if key not in duplicates and len(fixture_keys[ref]) == 1}
    return teams, players, lineup_ids, duplicates, confirmed_club_sheets, completed_results


def club_fixture_proofs(confirmed_sheets, catalog, teams):
    """Check the entire ordered club pair at the exact kickoff."""
    fixtures = defaultdict(set)
    names = defaultdict(set)
    for (kickoff, home, away), home_name, away_name in confirmed_sheets:
        if home == away or home not in teams or away not in teams:
            continue
        home_club, away_club = teams[home][0], teams[away][0]
        if home_club == away_club:
            continue
        fixture = catalog.get((kickoff, home_club, away_club), {})
        sheet = fixture.get("sheet") or {}
        if not fixture.get("id") or fixture.get("error") or not (sheet.get(home_club) and sheet.get(away_club)):
            continue
        for team, name in ((home, home_name), (away, away_name)):
            fixtures[team].add(fixture["id"])
            names[team].add(name)
    return {team: (sorted(refs), names[team]) for team, refs in fixtures.items() if len(refs) >= 2}


class Links:
    """Recalculate only this writer's links. Preserve independent links and manual decisions."""
    def __init__(self, rows):
        self.rows = rows
        self.owner = defaultdict(set)
        self.prior = {}
        self.previous = {}
        for key, row in rows.items():
            links = dict(row.get("links", {}))
            ids = row["ids"].copy()
            for source in ("pitchapi", "logs"):
                link = links.get(source, {})
                if link.get("managed_by") == "pitchapi" and link.get("automatic"):
                    if source in ids:
                        self.previous[source, str(ids[source])] = key, link
                    ids.pop(source, None)
                    del links[source]
                elif source in ids:
                    self.owner[source, str(ids[source])].add(key)
            row["ids"] = ids
            if "links" in row:
                row["links"] = links
            keep = []
            for item in row.get("spellings", []):
                if item.get("managed_by") == "pitchapi" and item.get("automatic"):
                    self.prior[key, item["source"], unescape(item["text"])] = item
                else:
                    keep.append(item)
            row["spellings"] = keep
        self.names = {}

    def attach(self, key, source, value, status, rule):
        row = self.rows[key]
        if source not in row["ids"]:
            row["ids"][source] = value
            row.setdefault("links", {})[source] = {"status": status, "rule": rule, "automatic": True,
                                                  "managed_by": "pitchapi"}
        return row.get("links", {}).get(source, {}).get("status")

    def spelling(self, key, source, text, day, status, rule, undated=False):
        """Dated evidence moves first_seen/last_seen. Undated table text keeps the dates it first had."""
        text = unescape(text)
        if not valid_text(text):
            return
        item_key = (key, source, text)
        if item_key not in self.names:
            old = self.prior.get(item_key, {})
            first, last = min(day, old.get("first_seen", day)), day
            if undated and old:
                first, last = old.get("first_seen", day), old.get("last_seen", day)
            self.names[item_key] = dict(text=text, source=source, first_seen=first,
                                        last_seen=last, status=status, rule=rule, automatic=True, managed_by="pitchapi")
        item = self.names[item_key]
        if not undated:
            item["first_seen"] = min(day, item["first_seen"])
            item["last_seen"] = max(day, item["last_seen"])

    def finish(self):
        for (key, _, _), item in sorted(self.names.items()):
            self.rows[key]["spellings"].append(item)


def select_links(proposals, links, source, pending, blocked=()):
    """Enforce uniqueness in both directions before mutating any ID."""
    reverse = defaultdict(set)
    for value, (choices, _, _) in proposals.items():
        for key in choices:
            reverse[key].add(value)
    selected = {}
    for value, (choices, status, rule) in sorted(proposals.items()):
        if len(choices) == 1:
            key, = choices
            occupied = links.rows[key]["ids"].get(source)
            existing = links.owner[source, value]
            if not existing and blocked and fingerprint(key, "id", source, str(value)) in blocked:
                continue
            if ((occupied is None or str(occupied) == value) and (not existing or existing == {key})
                    and (reverse[key] == {value} or (existing == {key} and occupied is not None))
                    and status in {"confirmed", "probable"}):
                selected[value] = key, links.attach(key, source, value, status, rule)
                continue
        pending(value, choices)
    return selected


def independent(links, source, value):
    owners = links.owner[source, value]
    status = None
    if len(owners) == 1:
        key, = owners
        status = links.rows[key].get("links", {}).get(source, {}).get("status")
    return owners, status, "source-id"


class PlayerIndex:
    def __init__(self, people):
        self.people = people
        self.feed = {r["ids"]["feed"]: k for k,r in people.items() if "feed" in r["ids"]}
        self.by_name = defaultdict(list)
        for key, row in people.items():
            if row.get("status") != "confirmed":
                continue
            names = {folded(row.get("name"))} | {folded(s["text"]) for s in row["spellings"]
                                                  if s.get("status") == "confirmed"}
            for spell in row.get("clubs", ()):
                if spell.get("status") == "confirmed":
                    for name in names - {""}:
                        self.by_name[spell["club"], name].append((key, spell["from"], spell["to"]))

    def compatible(self, key, dob):
        row = self.people[key]
        birth = row.get("date_of_birth")
        return row.get("status") == "confirmed" and not row.get("merged_into") and not (dob and birth and birth != dob)

    def dated(self, club, day, names, dob=None):
        return {k for name in names for k, start, end in self.by_name.get((club, name), ())
                if start <= day and (end is None or day <= end) and self.compatible(k, dob)}

def enrich(root, people, clubs, leagues, review, native_fixtures, as_of, listings=None):
    crosswalk = json.loads((root/"data/goalscorer/pitchapi/crosswalk.json").read_bytes())
    by_pitch, by_log, clean, log_names = bridge_claims(crosswalk)
    # A rotating or edited export cannot adjudicate a previously discovered shared ID. Only a manual
    # decision can, and only once the export itself no longer shows two claimants.
    for ref, item in review.items():
        if item.get("kind") == "pitchapi-old-log-collision" and item.get("resolution") != "manual":
            old = ref.split("/", 1)[1]
            by_log[old].update(item["claimants"])
    blocked_logs = {old for old, claimants in by_log.items() if len(claimants) > 1}
    clean = {pid: old for pid, old in clean.items() if old not in blocked_logs}
    team_rows, appearances, lineup_ids, duplicate_games, club_sheets, results = observations(root, crosswalk, as_of)
    active = set()

    def hold(kind, value, **fields):
        key = kind + "/" + value
        active.add(key)
        item = review.setdefault(key, {"status": "review"})
        if item.get("resolution") == "source-corrected" or (kind == "pitchapi-old-log-collision"
                                                             and item.get("status") != "review"):
            item.pop("resolution", None)
            item.pop("resolved_at", None)
            item["status"] = "review"
        item.update(kind=kind, managed_by="pitchapi", **fields)

    for old, claimants in by_log.items():
        if len(claimants) > 1:
            hold("pitchapi-old-log-collision", old, claimants=sorted(claimants))
    for pid, old_ids in by_pitch.items():
        if pid not in clean and not any(len(by_log[old]) > 1 for old in old_ids):
            hold("pitchapi-log-bridge", pid, candidates=sorted(old_ids))

    blocked = disputed_keys(review)
    club_links = Links(clubs)
    club_names = ClubNames(clubs, leagues, root, listings, blocked)
    for scope, source, alias, target, candidates in club_names.pending:
        ref = sha256(json.dumps([scope, source, alias, target]).encode()).hexdigest()[:24]
        hold("club-spelling", ref, source=source, text=alias, target=target, league=scope,
             candidates=sorted(candidates))
    proposals = {}
    for tid, rows in team_rows.items():
        if club_links.owner["pitchapi", tid]:
            proposals[tid] = independent(club_links, "pitchapi", tid)
        else:
            candidates = set().union(*(club_names.find(scope, name) for scope, name, _, _ in rows if scope in LEAGUES))
            proposals[tid] = candidates, "probable", "club-key-country-league"
    teams = select_links(proposals, club_links, "pitchapi",
                         lambda tid, c: hold("pitchapi-club", tid, candidates=sorted(c)), blocked)
    catalog = fixture_index(native_fixtures)
    club_proofs = club_fixture_proofs(club_sheets, catalog, teams)
    confirmed_clubs = 0
    for tid, (cid, status) in teams.items():
        link = clubs[cid]["links"]["pitchapi"]
        proof = club_proofs.get(tid)
        verified_names = set()
        if proof and link.get("automatic") and link.get("managed_by") == "pitchapi":
            fixtures, verified_names = proof
            link.update(status="confirmed", rule="verified-club-fixtures", fixtures=fixtures)
            confirmed_clubs += 1
        for _, name, seen, src in sorted(team_rows[tid]):
            if valid_text(name):
                confirmed = src == "pitchapi" and name in verified_names
                club_links.spelling(cid, src, name, seen or as_of, "confirmed" if confirmed else status,
                                    "verified-club-fixtures" if confirmed else "club-key-country-league",
                                    undated=not seen)
    for cid, pairs in club_names.spellings.items():
        for name, src in pairs:
            club_links.spelling(cid, src, name, as_of, "probable", "spelling-table", undated=True)
    confirmed_teams = {cid for cid, _ in teams.values()
                       if clubs[cid].get("status") == "confirmed" and not clubs[cid].get("merged_into")
                       and clubs[cid]["links"]["pitchapi"]["status"] == "confirmed"
                       and fingerprint(cid, "id", "pitchapi", str(clubs[cid]["ids"]["pitchapi"])) not in blocked}
    recorded_names = (
        (cid, name) for cid, row in clubs.items()
        for name in (row.get("name"), row.get("short_name"),
                     *(s["text"] for s in row["spellings"] if s.get("status") == "confirmed"))
    )
    pitchapi_names = ((cid, name) for tid, (cid, _) in teams.items()
                      for _, name, _, source in team_rows[tid] if source == "pitchapi")
    linked_results = ((scope, kickoff, teams[home][0], teams[away][0], result)
                      for scope, kickoff, home, away, result in results if home in teams and away in teams)
    corners_rows, corners_names = fixture_spellings.corners_rows(
        root, linked_results, catalog, confirmed_teams, club_names.find,
    )
    spelling_proofs = fixture_spellings.proofs(
        fixture_spellings.saved_rows(root) | corners_rows, catalog, confirmed_teams, club_names.find,
        known_names=chain(recorded_names, pitchapi_names, corners_names),
    )
    fixture_days = {fixture["id"]: kickoff[:10] for (kickoff, _, _), fixture in catalog.items()
                    if kickoff and fixture.get("id")}
    for (cid, name), fixtures in sorted(spelling_proofs.items()):
        source = fixture_spellings.SOURCE
        if fingerprint(cid, "spelling", source, name, None) in blocked:
            continue
        days = [fixture_days[ref] for ref in fixtures]
        for day in (min(days), max(days)):
            club_links.spelling(cid, source, name, day, "confirmed", fixture_spellings.RULE)
        club_links.names[cid, source, name]["fixtures"] = list(fixtures)
    club_links.finish()

    person_links = Links(people)
    # Keep a pre-existing independent decision for audit, but block its use while the ID is disputed.
    # held_status remembers the decision so it returns once the dispute is settled.
    def held(entry):
        return dict(entry, status="review", held_status=entry.get("held_status", entry.get("status")))

    def released(entry):
        entry = dict(entry, status=entry["held_status"])
        del entry["held_status"]
        return entry

    for (source, old), keys in person_links.owner.items():
        if source != "logs":
            continue
        for key in keys:
            row = people[key]
            if old in blocked_logs:
                row.setdefault("links", {})["logs"] = held(row.get("links", {}).get("logs", {}))
                row["spellings"] = [held(s) if s.get("source") == "logs" else s for s in row["spellings"]]
            elif "held_status" in row.get("links", {}).get("logs", {}):
                row["links"]["logs"] = released(row["links"]["logs"])
                row["spellings"] = [released(s) if "held_status" in s else s for s in row["spellings"]]
    index = PlayerIndex(people)
    player_alias = read_optional(root/"data/goalscorer/fotmob-player-aliases.json").get("fotmob_aliases", {})
    player_alias = {a:n for a,n in player_alias.items() if valid_text(a) and valid_text(n)}
    team_ids = {tid: cid for tid, (cid, _) in teams.items()}
    proofs, reasons = {}, {}
    proposals = {}
    # Upcoming snapshots rotate. A missing observation alone does not revoke an established ID.
    # Recheck current evidence and reserve a rotated claim if a different ID challenges its target.
    retained = {pid: (key, link) for (src, pid), (key, link) in person_links.previous.items()
                if src == "pitchapi" and pid not in appearances}
    for ref, item in review.items():
        if item.get("kind") == "pitchapi-player" and item.get("rotated_claim") and item.get("status") != "resolved":
            pid = ref.split("/", 1)[1]
            if pid not in appearances:
                retained[pid] = item["rotated_claim"], item.get("evidence") or {"status": "review", "rule": "source-id"}
    for pid in by_pitch.keys() | appearances.keys() | retained.keys():
        old = clean.get(pid)
        if person_links.owner["pitchapi", pid]:
            proposals[pid] = independent(person_links, "pitchapi", pid)
        elif old and person_links.owner["logs", old]:
            owners, status, _ = independent(person_links, "logs", old)
            proposals[pid] = owners, status, "id-bridge"
        elif pid in retained and "source_home" not in retained[pid][1]:
            key, link = retained[pid]
            proposals[pid] = {key}, link["status"], link["rule"]
        else:
            rows = appearances.get(pid, ())
            if pid in retained:
                rows = [rotated_observation(retained[pid][1])]
            proposal, proof, reason = propose(rows, catalog, team_ids, index, duplicate_games,
                                              player_alias, log_names[pid] if old else ())
            if pid in retained:
                key, prior = retained[pid]
                if not proof or proof["fixture"] != prior["fixture"] or (proposal[0] and proposal[0] != {key}):
                    proposal, proof, reason = ({key}, "review", "rotated-claim"), prior, "rotated-claim"
            proposals[pid] = proposal
            if proof:
                proofs[pid] = proof
            if reason:
                reasons[pid] = reason

    def hold_player(pid, choices):
        key = "pitchapi-player/" + pid
        previous = review.get(key, {}).get("candidates", [])
        hold("pitchapi-player", pid, candidates=sorted(choices))
        item = review[key]
        if pid in proofs:
            item["evidence"] = proofs[pid]
        else:
            item.pop("evidence", None)
        if pid in reasons:
            item["reason"] = reasons[pid]
        else:
            item.pop("reason", None)
        if choices:
            item.pop("previous_candidates", None)
        elif previous:
            # Keep the reason for review without offering a stale candidate to the matcher.
            item["previous_candidates"] = previous
        if pid in retained:
            if pid in proofs:
                item["seen_in_covered_lineup"] = True
            item["rotated_claim"] = retained[pid][0]
        else:
            item.pop("rotated_claim", None)
    selected = select_links(proposals, person_links, "pitchapi", hold_player, blocked)
    for item_key, spelling in person_links.prior.items():
        key, source, text = item_key
        pid = people[key]["ids"].get("pitchapi")
        if source == "pitchapi" and pid in selected and ("pitchapi", pid) in person_links.previous:
            previous_key, _ = person_links.previous["pitchapi", pid]
            if previous_key == key:
                prior_status = selected[pid][1]
                if pid in proofs and folded(text) != folded(proofs[pid]["source_name"]):
                    prior_status = "probable"
                person_links.names[item_key] = dict(spelling, status=prior_status)
    for pid, (key, status) in selected.items():
        rule = proposals[pid][2]
        if pid in proofs:
            people[key]["links"]["pitchapi"].update(proofs[pid])
        for obs in appearances.get(pid, ()):
            spelling_status = status
            if pid in proofs and folded(obs[5]) != folded(proofs[pid]["source_name"]):
                spelling_status = "probable"
            person_links.spelling(key, "pitchapi", obs[5], obs[4], spelling_status, rule)
        old = clean.get(pid)
        if old:
            other = person_links.owner["logs", old] - {key}
            existing = people[key]["ids"].get("logs")
            if other or (existing is not None and str(existing) != old):
                hold("pitchapi-log-bridge", pid, candidates=sorted(other | {key}))
            else:
                log_status = person_links.attach(key, "logs", old, status, "id-bridge")
                if log_status in {"confirmed", "probable"}:
                    for name in log_names[pid]:
                        person_links.spelling(key, "logs", name, as_of, log_status, "id-bridge", undated=True)
        known = {folded(people[key].get("name"))} | {folded(obs[5]) for obs in appearances.get(pid, ())}
        for alias, target in player_alias.items():
            if folded(target) in known:
                person_links.spelling(key, "player-names", alias, as_of, "probable", "spelling-table",
                                      undated=True)
    person_links.finish()
    if any(str(row["ids"].get("logs")) in blocked_logs and
           row.get("links", {}).get("logs", {}).get("status") != "review" for row in people.values()):
        raise ValueError("A disputed log ID escaped review")
    for key, item in review.items():
        if item.get("managed_by") != "pitchapi" or item.get("status") == "resolved":
            continue
        if item["kind"] == "pitchapi-player":
            pid = key.partition("/")[2]
            if key in active or pid not in proposals:
                # Rotating a fixture out of the snapshot cannot undo an earlier listing.
                if pid in lineup_ids:
                    item["seen_in_covered_lineup"] = True
                in_scope = (item.get("candidates") or item.get("previous_candidates")
                            or item.get("seen_in_covered_lineup"))
                item["status"] = "review" if in_scope else "out-of-scope"
                continue
        if key not in active:
            item.update(status="resolved", resolution="source-corrected", resolved_at=as_of)
    return {"pitchapi_players_linked": len(selected), "pitchapi_clubs_linked": len(teams),
            "pitchapi_clubs_confirmed_by_fixture": confirmed_clubs,
            "club_spellings_confirmed_by_fixture": sum(
                source == fixture_spellings.SOURCE for _, source, _ in club_links.names),
            "crosswalk_players": len(by_pitch), "crosswalk_players_linked": len(by_pitch.keys() & selected.keys()),
            "review_by_kind": open_by_kind(review)}
