"""Resolve tournament display labels from saved Desk data, outside alert delivery."""
from collections import defaultdict
from datetime import timedelta
import re

import requests

from desk_davis import folded

OBJECT = "presentation/desk-tournament-labels-v1/latest.json"
PROGRAMMES = "presentation/next-singles-v1/"
TOUR_PREFIX = {"ATP": "ATP", "Challenger": "ATP Challenger", "WTA": "WTA", "WTA 125": "WTA 125"}
GENERIC = frozenset((*map(str.casefold, TOUR_PREFIX), *map(str.casefold, TOUR_PREFIX.values()), "wta 125k"))
PREFIX = re.compile(r"^(?:ATP(?:\s+Challenger)?|WTA(?:\s+125k?)?)\s+", re.I)
START_TOLERANCE = timedelta(minutes=15)


def _name(value):
    if not isinstance(value, str) or len(value) > 120:
        return ""
    label = " ".join(value.split())
    return label if label and label.casefold() not in GENERIC else ""


def _pair(home, away):
    names = tuple(sorted(folded(name) for name in (home, away) if isinstance(name, str) and name.strip()))
    return names if len(names) == 2 and names[0] != names[1] else None


def _programme_index(programmes, observed):
    from pinnradar_tennis import utc

    index = defaultdict(set)
    for packet in programmes:
        saved = utc(packet.get("observed"))
        checked = utc(packet.get("checked"))
        if not saved or saved > observed or (checked and checked > observed and saved != observed):
            continue
        days = {packet.get("day"): packet.get("tours") or {}, **(packet.get("playingDays") or {})}
        for day, tours in days.items():
            for tour, groups in tours.items():
                if tour not in {"ATP", "WTA"}:
                    continue
                for group in groups:
                    city = _name(group.get("name"))
                    if not city:
                        continue
                    for match in group.get("matches") or []:
                        start = utc(match.get("start"))
                        pair = _pair(match.get("home"), match.get("away"))
                        if start and pair and str(start.date()) == day:
                            index[tour, pair].add((start, city))
    return index


def _scheduled_city(row, start, index):
    circuit = "WTA" if row["tour"].startswith("WTA") else "ATP"
    pair = _pair(row.get("home"), row.get("away"))
    candidates = index[circuit, pair]
    exact = {city for when, city in candidates if when == start}
    close = {city for when, city in candidates
             if when.date() == start.date() and abs(when - start) <= START_TOLERANCE}
    cities = exact or close
    return next(iter(cities)) if len(cities) == 1 else ""


def project(latest, programmes, hints):
    """Join saved schedule rows on circuit, both players and the start time."""
    from pinnradar_tennis import utc

    observed = utc(latest["observed"])
    index = _programme_index(programmes, observed)
    rows = latest.get("listings", latest.get("events", {}))
    report = dict(observed=latest["observed"], current=0, missing=0, labels={})
    for event_id, row in rows.items():
        start = utc(row.get("start"))
        if not start or start <= observed or row.get("play_state") == "started":
            continue
        report["current"] += 1
        league = row.get("league") or ""
        if _name(league.split(" - ", 1)[0]):
            continue
        tour = TOUR_PREFIX.get(row.get("tour"))
        if not tour or not row.get("fixture"):
            report["missing"] += 1
            continue
        hint = hints.get(event_id) or {}
        city = _name(hint.get("city")) or _scheduled_city(row, start, index)
        name = _name(PREFIX.sub("", _name(hint.get("name")))) or city
        if name:
            report["labels"][event_id] = dict(fixture=row["fixture"], start=row["start"], league=f"{tour} {name}",
                                               **({"city": city} if city else {}))
        if not city:
            report["missing"] += 1
    return report


def _optional(store, path):
    try:
        return store.get(path)
    except (requests.RequestException, RuntimeError, ValueError):
        return None


def publish(store):
    from pinnradar_tennis import utc

    latest = store.get("latest.json")
    if not latest or not (observed := utc(latest.get("observed"))):
        print("Desk tournament labels: no saved scan.")
        return
    slot = observed.replace(minute=observed.minute // 15 * 15, second=0, microsecond=0)
    snapshot = _optional(store, slot.strftime("snapshots/%Y/%m/%d/%H%M.json")) or {}
    hints = snapshot.get("tournament_hints", {}) if snapshot.get("observed") == latest["observed"] else {}
    days = (observed.date(), observed.date() + timedelta(days=1))
    programmes = [packet for day in days if (packet := _optional(store, f"{PROGRAMMES}{day}.json"))]
    report = project(latest, programmes, hints)
    store.put(OBJECT, report, replace=True)
    total, missing = report["current"], report["missing"]
    warning = "::warning::" if total and missing * 10 > total else ""
    print(f"{warning}Desk tournament cities for scan {report['observed']}: "
          f"{missing}/{total} current rows missing a city.")


if __name__ == "__main__":
    from pinnradar_tennis import Store

    publish(Store())
