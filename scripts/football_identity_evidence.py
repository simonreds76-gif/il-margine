"""Read bounded squad evidence and verify a fixture completely before using either side."""
from collections import defaultdict
from datetime import date, datetime, timezone
import gzip
import json
from pathlib import Path
import zlib

from football_identity_map import read_json
from hosted_match_store import load_payload


def utc_day(stamp):
    instant = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if instant.tzinfo:
        instant = instant.astimezone(timezone.utc)
    return instant.date().isoformat()


class ArchivedBodies:
    def __init__(self, archive):
        self.archive = archive

    def get(self, key):
        path = Path(key)
        return read_json(self.archive / path.parent / path.name[:2] / path.name)


class SheetError(ValueError):
    """Only fixed, public-safe descriptions may be used as messages."""


def verified_sheet(raw_pointer, fixture_key, bodies, as_of, *, starters=None, kit=None):
    try:
        pointer = json.loads(raw_pointer)
        fixture = pointer["fixture"]
        event = fixture["id"]
        day = utc_day(fixture["event_date"])
        if type(event) is not int or str(event) != fixture_key:
            raise SheetError("fixture mismatch")
        ref = pointer["lineup_stages"].get("confirmed")
        if ref is None or day > as_of:
            return None
        try:
            body = load_payload(bodies, ref)
        except FileNotFoundError:
            raise SheetError("missing match body") from None
        except ValueError as exc:
            if exc.args == ("Private match checksum mismatch",):
                raise SheetError("checksum mismatch") from None
            raise SheetError("invalid match body or reference") from None
        if type(body["event_id"]) is not int or body["event_id"] != event:
            raise SheetError("fixture mismatch")
        if ref["status"] != "confirmed" or body["lineup_status"] != "confirmed":
            raise SheetError("confirmation mismatch")
        sides = {}
        starting = {}
        for side in ("home", "away"):
            squad = body["lineups"][side]
            team = squad["team_id"]
            if type(team) is not int or team <= 0 or team != fixture[side + "_team_id"]:
                raise SheetError(f"{side} team mismatch")
            bench = squad.get("substitutes")
            roster = squad["players"] + ([] if bench is None else bench)
            people = []
            for row in roster:
                name, position = row.get("name"), row.get("position")
                if any(v is not None and not isinstance(v, str) for v in (name, position)):
                    raise SheetError("invalid player metadata")
                pid = row.get("id")
                people.append([pid if type(pid) is int and pid > 0 else None, name, position])
            if kit is not None:
                kit[side] = [[r.get("name"), r.get("position"), r.get("jersey_number")] for r in roster]
            sides[side] = [team, people]
            starting[side] = people[:len(squad["players"])]
        if sides["home"][0] == sides["away"][0]:
            raise SheetError("duplicate fixture team")
        if starters is not None:
            starters.update(starting)
        return [day, sides]
    except SheetError:
        raise
    except (gzip.BadGzipFile, EOFError, zlib.error):
        raise SheetError("invalid compressed match body") from None
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise SheetError("malformed fixture or team sheet") from None


def packed(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return gzip.compress(raw, compresslevel=6, mtime=0)


def extend(bounds, group, first, last):
    old = bounds.get(group)
    if old is None:
        bounds[group] = (first, last)
    else:
        bounds[group] = (min(first, old[0]), max(last, old[1]))
    return bounds[group] != old


def load_month(path, month):
    data = json.loads(gzip.decompress(path.read_bytes()))
    bounds = {}
    if isinstance(data, list):  # Original files contain one four-column row per sighting.
        for stamp, pid, club, source in data:
            if date.fromisoformat(stamp).strftime("%Y-%m") != month:
                raise ValueError("Observation outside journal month")
            day = int(stamp[-2:])
            extend(bounds, (source, club, pid), day, day)
        return bounds, True
    if data["version"] != 2:
        raise ValueError("Unknown monthly evidence format")
    for source, clubs in data["sources"].items():
        for club, rows in clubs.items():
            for row in rows:
                pid, first = row[:2]
                last = first if len(row) == 2 else row[2]
                if len(row) not in (2, 3) or first > last:
                    raise ValueError("Invalid monthly bounds")
                date.fromisoformat(f"{month}-{first:02d}")
                date.fromisoformat(f"{month}-{last:02d}")
                bounds[source, club, pid] = (first, last)
    return bounds, False


def pack_month(bounds):
    sources = {}
    for (source, club, pid), (first, last) in sorted(bounds.items()):
        rows = sources.setdefault(source, {}).setdefault(club, [])
        rows.append([pid, first] if first == last else [pid, first, last])
    return packed({"version": 2, "sources": sources})


def read_evidence(folder, incoming, months=None):
    by_month = defaultdict(dict)
    by_player = defaultdict(list)
    for day, pid, club, source in incoming:
        if source == "squad list":
            number = int(day[-2:])
            extend(by_month[day[:7]], (source, club, pid), number, number)
        else:
            # Match sheets are independently versioned and replayed on their actual dates.
            by_player[pid].append((day, club, source))
    changes = {}
    if months is None:
        months = set(by_month) | {p.name[:7] for p in folder.glob("????-??.json.gz")}
    for month in sorted(months):
        path = folder / (month + ".json.gz")
        bounds, dirty = load_month(path, month) if path.exists() else ({}, False)
        for group, (first, last) in by_month[month].items():
            if extend(bounds, group, first, last):
                dirty = True
        if dirty:
            changes[path] = pack_month(bounds)
        for (source, club, pid), (first, last) in bounds.items():
            by_player[pid].append((f"{month}-{first:02d}", club, source))
            if last != first:
                by_player[pid].append((f"{month}-{last:02d}", club, source))
    return by_player, changes
