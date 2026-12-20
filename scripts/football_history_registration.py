"""One-time, offline registration from the reviewed private Wave 1 snapshot.

Run on an isolated private archive branch. Print counts only. Neither mode
commits, pushes, refreshes the feed, or starts a scheduled writer.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path

from football_identity_map import extend_map
from football_identity_names import folded, valid_text
from football_player_map import map_bytes, replace_file

# Pin the exact compressed review, including the rejected cohort.
BATCH_SHA256 = "5d88dc1322961c4a62d09a9157aa0f6b19bd63693ce47b0c9ab55da0a7462147"
BATCH_SIZE = 506
INPUTS = ("identity/players.json", "registry/players.json", "identity/decisions.jsonl",
          "identity/review.json")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def reviewed(path, day):
    raw = path.read_bytes()
    require(sha(raw) == BATCH_SHA256, "Unreviewed history snapshot")
    doc = json.loads(gzip.decompress(raw))
    batch, held = doc["proposals_by_native"], doc["held_by_native"]
    require(doc["retrospective_only"] is True and len(batch) == doc["proposed"] == BATCH_SIZE
            and len(held) == doc["held"] and not batch.keys() & held.keys()
            and sum(p["starts"] for p in batch.values()) == doc["starter_slots"],
            "Inconsistent history snapshot")
    names, pitch = set(), set()
    for key, row in batch.items():
        require(str(int(key)) == key and int(key) > 0 and row["starts"] > 0
                and valid_text(row["name"]) and row["fixture"] and row["team"]
                and (row.get("available_from") or day)[:10] <= day, "Invalid proposal")
        name = folded(row["name"])
        sources = {p["id"] for p in row["overlaps"]}
        require(name and name not in names and len(sources) <= 1 and not pitch & sources
                and all(not p.get("conflict") for p in row["overlaps"]), "Ambiguous proposal")
        names.add(name)
        pitch.update(sources)
    return batch


def additions(people, registry, decisions, review, batch):
    by_native, by_name, by_pitch = {}, defaultdict(set), defaultdict(set)
    for pid, person in people.items():
        ids = person["ids"]
        if ids.get("feed") is not None:
            require(ids["feed"] not in by_native, "Duplicate native claim")
            by_native[ids["feed"]] = pid
        if ids.get("pitchapi"):
            by_pitch[ids["pitchapi"]].add(pid)
        for label in [person.get("name")] + [s["text"] for s in person["spellings"]]:
            if label:
                by_name[folded(label)].add(pid)

    # A registration never wins over a fresh roster, a decision or a disputed link.
    for native, profile in registry.items():
        if profile.get("name"):
            by_name[folded(profile["name"])].add(by_native.get(int(native)))
    for item in decisions:
        if item["scope"] == "fixture-spelling":
            continue
        for label in [item.get("name"), *item.get("spellings", [])]:
            if label:
                by_name[folded(label)].add(item.get("player_id"))
        if item.get("source") == "pitchapi":
            by_pitch[item["source_id"]].add(item.get("player_id"))
    for item in review.values():
        if item.get("kind") == "spot-check" and item["link"].get("entity") == "player":
            entry = item["link"]
            for label in (entry.get("spelling"), entry.get("name")):
                if label:
                    by_name[folded(label)].add(None)

    new = {}
    for key, item in batch.items():
        native, name = int(key), folded(item["name"])
        pid = by_native.get(native)
        allowed = {pid} if pid else set()
        require(by_name[name] <= allowed, "Name already claimed or held")
        require(all(by_pitch[m["id"]] <= allowed for m in item["overlaps"]),
                "Secondary source already claimed or held")
        if key in registry:
            require(pid and folded(registry[key].get("name") or "") == name,
                    "Registry changed, refresh the player map first")
        if pid:
            person = people[pid]
            require(person["status"] == "confirmed" and not person.get("merged_into")
                    and folded(person["name"]) == name, "Native identity changed")
            secondary = person["ids"].get("pitchapi")
            require(not secondary or all(m["id"] == secondary for m in item["overlaps"]),
                    "Secondary source mismatch")
            continue
        # The anchor team is evidence for a past fixture only. It cannot
        # establish a current roster, a club spell, or another provider's ID.
        new[native] = dict(name=item["name"], clubs=[], national_team=None,
                           position=None, date_of_birth=None,
                           history_registration=dict(batch=BATCH_SHA256, fixture=item["fixture"],
                                                     team=item["team"], starts=item["starts"]))
    return new


def register(archive, review_file, day, apply=None):
    batch = reviewed(review_file, day)
    raw = {name: (archive / name).read_bytes() for name in INPUTS}
    people = json.loads(raw["identity/players.json"])
    require(people, "Refusing an empty map")
    decisions = [json.loads(line) for line in raw["identity/decisions.jsonl"].splitlines()]
    new = additions(people, json.loads(raw["registry/players.json"]), decisions,
                    json.loads(raw["identity/review.json"]), batch)
    before = len(people)
    for fields in new.values():
        fields.update(created=day, updated=day)
    by_native, count = extend_map(people, new, "IMP", 6)
    require(count == len(new) == len(people) - before
            and len({by_native[int(key)] for key in batch}) == BATCH_SIZE, "Allocation mismatch")
    result = map_bytes(people) if count else raw[INPUTS[0]]
    plan = sha(json.dumps([day, BATCH_SHA256, [sha(raw[n]) for n in INPUTS], sha(result)]).encode())
    if apply is not None:
        require(plan == apply, "Stale preview, repeat the dry run")
        require(all((archive / n).read_bytes() == raw[n] for n in INPUTS), "Archive advanced")
        if count:
            replace_file(archive / INPUTS[0], result)
    return dict(before=before, after=len(people), new=count, existing=BATCH_SIZE-count,
                plan=plan, written=count if apply is not None else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--apply-plan", help="Exact plan digest from a preview of this checkout")
    args = parser.parse_args()
    try:
        result = register(args.archive, args.review, datetime.now(timezone.utc).date().isoformat(),
                          args.apply_plan)
    except ValueError as exc:
        parser.exit(1, f"Registration refused: {exc}\n")
    print(json.dumps(result, sort_keys=True))
