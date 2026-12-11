"""Replay price-free match and spelling evidence from the private PC capture."""
import gzip
import json
from collections import Counter, defaultdict
from functools import lru_cache
from football_identity_evidence import ArchivedBodies, SheetError, load_month, verified_sheet
from football_prop_inputs import paddy_rows, remap
from football_prop_coverage import starter_report

from football_prop_names import FIXTURE_CONFIRMATIONS, apply_names, exact, source_key, utc

PROJECTION = "identity/prop-name-evidence.json.gz"
COVERAGE = "identity/prop-starter-coverage.json.gz"


def load_projection(archive):
    data = json.loads(gzip.decompress((archive / PROJECTION).read_bytes()))
    if data.get("version") != 1 or not isinstance(data.get("names"), list) or not isinstance(data.get("fixtures"), list):
        raise ValueError("Invalid private spelling evidence")
    return data


def archive_fixtures(archive, saved, by_native, cache, review, *, with_kit=False):
    fixtures = {r["id"]: r for r in saved}
    for key in fixtures:
        if review.get("bad-sheet/" + key, {}).get("active_failure"):
            fixtures[key] = dict(fixtures[key], error="held-sheet")
    for path in (archive/"match-evidence-v1/fixtures").glob("*/current.json"):
        key = path.parent.name
        held = review.get("bad-sheet/" + key, {}).get("active_failure")
        try:
            raw = path.read_bytes()
            pointer = json.loads(raw)
            f = pointer["fixture"]
            if str(f["id"]) != key:
                raise ValueError
            sides = [by_native.get(f[side+"_team_id"]) for side in ("home", "away")]
            kickoff = utc(f["event_date"])
            if None in sides or not kickoff or sides[0] == sides[1]:
                raise ValueError
        except (TypeError, ValueError, KeyError, AttributeError):
            if key in fixtures:
                fixtures[key] = dict(fixtures[key], error="held-sheet")
            continue
        old = fixtures.get(key, {})
        unchanged = (old.get("kickoff"), old.get("home"), old.get("away")) == (kickoff, *sides)
        row = {"id":key, "kickoff":kickoff, "home":sides[0], "away":sides[1],
               "sheet":old.get("sheet") if unchanged else None}
        if unchanged and old.get("outcome_check"):
            row["outcome_check"] = old["outcome_check"]
        sheet = cache.get(key)
        starters = {}
        kit = {} if with_kit else None
        if not held and (pointer.get("lineup_stages") or {}).get("confirmed"):
            try:
                sheet = verified_sheet(raw, key, ArchivedBodies(archive), kickoff[:10], starters=starters, kit=kit)
            except SheetError:
                held = True
        if held:
            row["error"] = "held-sheet"
        elif sheet is not None:
            date, data = sheet
            if date != kickoff[:10] or any(data[side][0] != f[side+"_team_id"] for side in ("home","away")):
                row["error"] = "held-sheet"
            else:
                row["sheet"] = {cid: [[p[0], p[1]] for p in data[side][1]]
                                for side, cid in zip(("home","away"), sides)}
        if starters and not row.get("error"):
            row["starters"] = {cid:starters[side] for side,cid in zip(("home","away"),sides)}
        elif unchanged and old.get("sheet") == row["sheet"] and not row.get("error"):
            row["starters"] = old.get("starters")
        if with_kit and row.get("sheet") and not row.get("error"):
            if kit:
                row["kit"] = {cid: kit[side] for side, cid in zip(("home", "away"), sides)}
            elif unchanged and old.get("sheet") == row["sheet"] and old.get("kit"):
                row["kit"] = old["kit"]
        fixtures[key] = row
        if unchanged and old.get("native_sheet_ids") and not row.get("error"):
            row["native_sheet_ids"] = old["native_sheet_ids"]
    for fixture in fixtures.values():
        restore_sheet_ids(fixture)
    return list(fixtures.values())


def restore_sheet_ids(fixture):
    """Fill only uniquely named, ID-less rows on the same ordered fixture."""
    proof = fixture.get("native_sheet_ids")
    sheet = fixture.get("sheet")
    if not proof or not sheet or fixture.get("error"):
        return
    occurrences = Counter(exact(label) for side in sheet.values() for _, label in side)
    present = {native for side in sheet.values() for native,_ in side if native is not None}
    claims = Counter(native for side in proof.values() for native,_ in side)
    labels = Counter(exact(label) for side in proof.values() for _,label in side)
    replacements = {(club,exact(label)):native for club,side in proof.items() for native,label in side
                    if type(native) is int and native>0 and occurrences[exact(label)]==labels[exact(label)]==1
                    and native not in present and claims[native]==1}
    for field in ("sheet","starters"):
        if fixture.get(field):
            fixture[field] = {club:[[replacements.get((club,exact(r[1]))) if r[0] is None else r[0],*r[1:]]
                                    for r in side] for club,side in fixture[field].items()}


def retain_paddy_evidence(row, previous):
    # The caller has already matched the complete source key, including kickoff and ordered clubs.
    if row["source"] != "paddy-power":
        return row
    proof = {key: previous[key] for key in ("shirt", "position") if key in previous and key not in row}
    return dict(row, **proof) if proof else row


def current_names(archive, saved, club, boards=None):
    names = {}
    for row in saved:
        row = remap(row, club)
        names[source_key(row)] = row
    current_boards = []
    refresh = {}
    for row, _ in paddy_rows(archive, club, prices=False, boards=current_boards):
        key = source_key(row)
        if key in refresh and "priced_markets" not in row:
            continue
        refresh[key] = row
    if boards is not None:
        boards.extend(current_boards)
    live = {b["event"] for b in current_boards}
    for key, row in names.items():
        if row["source"] == "paddy-power" and row["event"] in live:
            names[key] = dict(row, priced_markets=[])
    for key, row in refresh.items():
        names[key] = retain_paddy_evidence(row, names.get(key, {}))
    return list(names.values())


def squad_observations(archive, incoming=()):
    dates = defaultdict(set)
    for path in (archive/"identity/club-observations").glob("????-??.json.gz"):
        month = path.name[:7]
        bounds, _ = load_month(path, month)
        for (source, club, pid), days in bounds.items():
            if source == "squad list":
                dates[pid,club].update(f"{month}-{d:02d}" for d in days)
    for date,pid,club,source in incoming:
        if source == "squad list":
            dates[pid,club].add(date)
    return dates


def replay(archive, people, clubs, review, cache, day, club_index, incoming):
    data = load_projection(archive)
    by_native = {row["ids"]["feed"]:cid for cid,row in clubs.items() if "feed" in row["ids"]}
    fixtures = archive_fixtures(archive, data["fixtures"], by_native, cache, review, with_kit=True)
    @lru_cache(None)
    def club(scope, name):
        hits = club_index.find(scope, name) if name else set()
        return next(iter(hits)) if len(hits) == 1 else None
    boards = [remap(row,club) for row in data.get("paddy_boards", [])]
    current = []
    names = current_names(archive, data["names"], club, current)
    updated = {b["event"] for b in current}
    boards = [b for b in boards if b["event"] not in updated] + current
    results = apply_names(people, review, names, fixtures, day, squad_observations(archive,incoming))
    coverage = starter_report(people, review, results, fixtures, boards, day)
    totals = Counter((r["source"], r["status"]) for r in results)
    counts = {source.replace("-","_")+"_"+status: n for (source,status),n in sorted(totals.items())}
    for source,n in coverage["absent_names_by_source"].items():
        counts[source.replace("-","_")+"_absent"] = n
    counts.update({"paddy_" + k:v for k,v in coverage["totals"].items()})
    counts["paddy_repeated_near_rows"] = sum(r["reason"]=="repeated-near-match" for r in results)
    rules = Counter(r["reason"] for r in results if r["source"] == "paddy-power" and r["player"])
    for rule in FIXTURE_CONFIRMATIONS | {"fixture-compatible-name"}:
        counts["paddy_" + rule.replace("-", "_") + "_rows"] = rules[rule]
    return counts, coverage
