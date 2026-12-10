"""Build the private identity review report and freeze one automatic-link draw per London week."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import random
from zoneinfo import ZoneInfo

ACTIVE = {"confirmed", "probable"}
NATIVE = {"feed", "registry"}


def is_open(item):
    return item.get("status") not in {"resolved", "out-of-scope"}


def open_by_kind(review):
    return dict(sorted(Counter(item["kind"] for item in review.values() if is_open(item)).items()))


def fingerprint(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def automatic(entry):
    return (entry.get("automatic") is True and entry.get("status") in ACTIVE
            and entry.get("rule") not in (None, "admin", "manual"))


def link_entries(row):
    for source, metadata in row.get("links", {}).items():
        value = row.get("ids", {}).get(source)
        if source not in NATIVE and value is not None and automatic(metadata):
            yield "id", source, fingerprint(row["id"], "id", source, str(value)), metadata
    for s in row.get("spellings", []):
        source = s["source"]
        parent = row.get("links", {}).get(source)
        if (source not in NATIVE and automatic(s) and s.get("text")
                and (parent is None or parent.get("status") in ACTIVE)):
            yield "spelling", source, fingerprint(row["id"], "spelling", source, s["text"], s.get("club")), s


def club_context(kind, row, evidence):
    last = evidence.get("last_seen")
    if kind == "club":
        return row["id"], "linked-club", last
    if evidence.get("club"):
        return evidence["club"], "source-club", last
    spells = [s for s in row.get("clubs", []) if s.get("status") == "confirmed"]
    matching = {s["club"] for s in spells if last and s["from"] <= last and (s.get("to") is None or s["to"] >= last)}
    if len(matching) == 1:
        return next(iter(matching)), "spell-on-source-date", last
    latest = max((s["last_seen"] for s in spells if s.get("last_seen")), default=None)
    recent = {s["club"] for s in spells if latest and s.get("last_seen") == latest}
    if len(recent) == 1:
        return next(iter(recent)), "latest-confirmed-spell", latest
    return None, None, None


def sample_population(people, clubs):
    links = {}
    for kind, records in (("player", people), ("club", clubs)):
        for key, row in records.items():
            if row.get("status") not in ACTIVE or row.get("merged_into"):
                continue
            for link_kind, source, token, metadata in link_entries(row):
                evidence = metadata
                if link_kind == "id":
                    names = [s for s in row.get("spellings", []) if s.get("source") == source
                             and s.get("status") in ACTIVE and s.get("text")]
                    evidence = max(names, key=lambda s: (s.get("last_seen") or "", s["text"]), default={})
                last = evidence.get("last_seen")
                club, context, club_day = club_context(kind, row, evidence)
                links[token] = {"key": token, "entity": kind, "link_kind": link_kind, "source": source,
                                "spelling": evidence.get("text"), "name": row.get("name"), "id": key,
                                "club": clubs.get(club, {}).get("name"), "club_id": club,
                                "club_context": context, "club_as_of": club_day,
                                "first_seen": evidence.get("first_seen"), "last_seen": last,
                                "status": metadata["status"], "rule": metadata["rule"]}
    return links


def week_draw(archive, people, clubs, now):
    week = now.astimezone(ZoneInfo("Europe/London")).strftime("%G-W%V")
    path = archive / "identity/spot-checks" / (week + ".json")
    if path.exists():
        saved = json.loads(path.read_bytes())
        if saved["week"] != week or len(saved["links"]) != min(10, saved["eligible"]):
            raise ValueError("Invalid saved weekly draw")
        return path, saved
    # Content-address the actual map being sampled, including this run's uncommitted changes.
    revision = hashlib.sha256()
    for records in (people, clubs):
        for key in sorted(records):
            revision.update(bytes.fromhex(fingerprint(key, records[key])))
    version = revision.hexdigest()
    pool = sample_population(people, clubs)
    drawn = random.Random(fingerprint(week, version)).sample(sorted(pool), min(10, len(pool)))
    return path, {"week": week, "map_revision": version, "eligible": len(pool), "links": [pool[k] for k in drawn]}


def disputed_keys(review):
    return {r["link"]["key"] for r in review.values() if r.get("kind") == "spot-check"}


def record_dispute(draw, number, review):
    if not 1 <= number <= len(draw["links"]):
        raise ValueError("Invalid weekly draw row")
    link = draw["links"][number - 1]
    key = "spot-check/" + link["key"]
    review.setdefault(key, {"kind":"spot-check", "status":"review", "week":draw["week"],
                            "map_revision":draw["map_revision"], "link":dict(link)})


def apply_disputes(people, clubs, review):
    for item in review.values():
        if item.get("kind") != "spot-check":
            continue
        link = item["link"]
        records = people if link["entity"] == "player" else clubs
        row = records.get(link["id"])
        if not row:
            continue
        for kind, source, key, entry in list(link_entries(row)):
            if key != link["key"]:
                continue
            # Replace fields instead of mutating objects in the writer's before-image.
            if kind == "spelling":
                row["spellings"] = [dict(s, status="review") if s is entry or
                                    (s.get("source") == source and s.get("text") == entry["text"]
                                     and s.get("club") == entry.get("club") and automatic(s)) else s
                                    for s in row["spellings"]]
            else:
                sources = {source}
                other = "logs" if source == "pitchapi" else "pitchapi" if source == "logs" else None
                sibling = row.get("links", {}).get(other, {})
                if automatic(sibling) and sibling.get("rule") == "id-bridge":
                    sources.add(other)
                row["links"] = {s: dict(v, status="review") if s in sources and automatic(v) else v
                                for s, v in row["links"].items()}
                row["spellings"] = [dict(s, status="review") if s.get("source") in sources and automatic(s) else s
                                    for s in row.get("spellings", [])]


def kickoff(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, OverflowError):
        return None


def fixture_times(archive, golden, people, clubs, games, now, club_index=None):
    times = defaultdict(set)
    def add(namespace, ref, value):
        if ref is not None and value and value >= now:
            times[namespace, str(ref)].add(value.isoformat())

    # Resolve current boards from their own sides. An anonymous price row cannot establish a club.
    from football_identity_names import folded
    from oddsdirect_capture import COMPETITIONS
    club_text = defaultdict(set)
    for cid, row in clubs.items():
        for name in [row.get("name")] + [s["text"] for s in row.get("spellings", [])
                                         if s.get("source") == "bet365" and s.get("status") in ACTIVE]:
            if name:
                club_text[folded(name)].add(cid)
    for ref, game in games.items():
        when = kickoff(game.get("kickoff"))
        add("bet365", ref, when)
        if not when or when < now:
            continue
        scope = COMPETITIONS.get(game.get("competition"), "")
        for side in ("home", "away"):
            name = game.get(side)
            if not name:
                continue
            add("club-text", folded(name), when)
            add("club-text:" + scope, folded(name), when)
            choices = club_index.find(scope, name) if club_index else club_text[folded(name)]
            if len(choices) == 1:
                cid, = choices
                add("club", cid, when)
                for spelling, sides in game.get("players", {}).items():
                    if side in sides and not {"home", "away"}.issubset(sides):
                        add("bet365-name:" + cid, folded(spelling), when)
    # A malformed name or fixture may still carry a trustworthy, timezone-aware kickoff.
    snapshot = archive / "prices/oddsdirect-bet365/state/scorers.json"
    if snapshot.exists():
        raw = json.loads(snapshot.read_bytes())
        if raw.get("source") == "oddsdirect_bet365" and raw.get("bookmaker") == "Bet365":
            for row in raw["fixtures"]:
                if isinstance(row, dict):
                    add("bet365-current", row.get("fixture_id"), kickoff(row.get("kickoff")))
    for path in (archive/"match-evidence-v1/fixtures").glob("*/current.json"):
        try:
            game = json.loads(path.read_bytes())["fixture"]
            if str(game["id"]) != path.parent.name:
                continue
            when = kickoff(game["event_date"])
            add("fixture", game["id"], when)
            for side in ("home_team_id","away_team_id"):
                add("native-club", game.get(side), when)
        except (ValueError, TypeError, KeyError, AttributeError):
            # A malformed pointer has its own review item. Never infer its kickoff.
            continue
    path = golden/"data/goalscorer/pitchapi-upcoming-lineups.json"
    if path.is_file():
        for game in json.loads(path.read_bytes())["fixtures"]:
            when = kickoff(game.get("time_utc"))
            for side in ("home", "away"):
                sheet = game.get(side) or {}
                add("pitch-club", sheet.get("team_id"), when)
                for player in sheet.get("starters", []) + sheet.get("subs", []):
                    add("pitch-player", player.get("id"), when)
    # A player appearing on an upcoming board can bring an existing private review into scope.
    for key, player in people.items():
        pid = player["ids"].get("pitchapi")
        if pid and player.get("links", {}).get("pitchapi", {}).get("status") in ACTIVE:
            when = times.get(("pitch-player", str(pid)), ())
            if when:
                times["player", key].update(when)
                times["native-player", str(player["ids"].get("feed"))].update(when)
        for spelling in player.get("spellings", []):
            if spelling.get("source") == "bet365" and spelling.get("status") in ACTIVE and spelling.get("club"):
                times["player", key].update(times.get(("bet365-name:" + spelling["club"], folded(spelling["text"])), ()))
    for cid, club in clubs.items():
        tid = club["ids"].get("pitchapi")
        if tid and club.get("links", {}).get("pitchapi", {}).get("status") in ACTIVE:
            times["club", cid].update(times.get(("pitch-club", str(tid)), ()))
        native = club["ids"].get("feed")
        if native is not None:
            times["club", cid].update(times.get(("native-club", str(native)), ()))
    return times


def prepare(archive, golden, people, clubs, review, games, now, club_index=None):
    from football_identity_names import folded
    times = fixture_times(archive, golden, people, clubs, games, now, club_index)
    open_items = {k: r for k, r in review.items() if is_open(r)}
    scheduled = {}
    for key, row in open_items.items():
        kind = row["kind"]
        refs = []
        if kind.startswith("bet365-"):
            refs.extend(("bet365", ref) for ref in row.get("fixtures", []))
            refs.append(("bet365", row.get("fixture")))
            if kind == "bet365-fixture":
                refs.append(("bet365-current", row.get("fixture")))
        elif kind in {"bad-sheet", "missing-player-id"}:
            refs.append(("fixture", row.get("fixture")))
        elif kind == "unknown-club":
            refs.append(("native-club", row.get("team_id")))
        elif kind in {"pitchapi-player","pitchapi-log-bridge","pitchapi-club"}:
            refs.append(("pitch-club" if kind == "pitchapi-club" else "pitch-player", key.partition("/")[2]))
        elif kind == "pitchapi-old-log-collision":
            refs.extend(("pitch-player", pid) for pid in row.get("claimants", []))
        elif kind == "club-spelling":
            scope = row.get("league")
            namespace = "club-text:" + scope if scope else "club-text"
            refs.append((namespace, folded(row.get("text"))))
        if row.get("player"):
            refs.append(("player", row["player"]))
        if row.get("player_id"):
            refs.append(("native-player", row["player_id"]))
        if kind == "spot-check":
            link = row["link"]
            refs.append((link["entity"], link["id"]))
            if link["source"] == "bet365" and link.get("spelling") and link.get("club_id"):
                namespace = "club-text" if link["entity"] == "club" else "bet365-name:" + link["club_id"]
                refs.append((namespace, folded(link["spelling"])))
            if link["link_kind"] == "id" and link["source"] == "pitchapi":
                namespace = "pitch-club" if link["entity"] == "club" else "pitch-player"
                refs.extend((ns, pid) for ns, pid in times if ns == namespace
                            and fingerprint(link["id"], "id", "pitchapi", pid) == link["key"])
        starts = set().union(*(times.get((ns, str(ref)), ()) for ns, ref in refs if ref is not None))
        if row.get("managed_by") in {"prop-names", "prop-starters"}:
            starts.update(t.isoformat() for value in row["fixtures"].values() if (t := kickoff(value)) and t >= now)
        if starts:
            scheduled[fingerprint(key)] = sorted(starts)
    path, draw = week_draw(archive, people, clubs, now)
    report = {"as_of": now.date().isoformat(), "open_items": len(open_items),
              "open_by_kind": dict(sorted(Counter(row["kind"] for row in open_items.values()).items())),
              "scheduled": scheduled}
    return report, path, draw
