"""Resolve presentation labels from saved feed metadata and playing calendars."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

import requests

from desk_davis import folded

OBJECT = "presentation/desk-tournament-labels-v1/latest.json"
PROGRAMMES = "presentation/next-singles-v1/"
PUBLIC_CALENDAR = "presentation/desk-public-calendar-v1/latest.json"
TOUR_PREFIX = {"ATP": "ATP", "Challenger": "ATP Challenger", "WTA": "WTA", "WTA 125": "WTA 125"}
GENERIC = frozenset((*map(str.casefold, TOUR_PREFIX), *map(str.casefold, TOUR_PREFIX.values()), "wta 125k"))
PREFIX = re.compile(r"^(?:ATP(?:\s+Challenger)?|WTA(?:\s+125k?)?)\s+", re.I)
UK = ZoneInfo("Europe/London")


def _name(value):
    if not isinstance(value, str) or len(value) > 120:
        return ""
    label = " ".join(value.split())
    return label if label and label.casefold() not in GENERIC else ""


def _display_name(value):
    return _name(PREFIX.sub("", _name(value).split(" - ", 1)[0]))


def _city(name):
    # The numeric suffix distinguishes editions played in the same host city.
    return re.sub(r"\s+\d+$", "", name)


def _day(start):
    return start.astimezone(UK).date()


def _pair(home, away):
    names = tuple(sorted(folded(name) for name in (home, away) if isinstance(name, str) and name.strip()))
    return names if len(names) == 2 and names[0] != names[1] else None


def _same_player(left, right):
    left, right = left.split(), right.split()
    if sorted(left) == sorted(right):
        return True
    # Some calendars add or reorder given names. Both names still have
    # to share two full tokens, and the match must be unique within its source.
    a, b = {part for part in left if len(part) > 1}, {part for part in right if len(part) > 1}
    return len(a & b) >= 2 and (a <= b or b <= a)


def _same_pair(left, right):
    return left == right or any(all(_same_player(a, b) for a, b in zip(left, pair))
                                for pair in (right, right[::-1]))


@dataclass(frozen=True)
class CalendarMatch:
    name: str
    start: datetime
    players: tuple[str, str]
    source: str
    match_id: str


def _programme_index(programmes, observed):
    from pinnradar_tennis import utc

    index = defaultdict(set)
    public_editions = defaultdict(set)

    def add(entry, *, source, circuit, name):
        start = utc(entry.get("start"))
        players = _pair(entry.get("home"), entry.get("away"))
        if not (start and players and (name := _display_name(name)) and circuit in {"ATP", "WTA"}):
            return
        key = circuit, _day(start)
        index[key].add(CalendarMatch(name, start, players, source, str(entry.get("match_id") or "")))
        if source == "public":
            public_editions[*key, folded(_city(name))].add(name)

    for packet in programmes:
        saved = utc(packet.get("observed"))
        checked = utc(packet.get("checked"))
        if not saved or saved > observed or (checked and checked > observed and saved != observed):
            continue
        for row in packet.get("calendarEvidence") or []:
            add(row, source=row["source"], circuit=row["circuit"], name=row["name"])
        days = {packet.get("day"): packet.get("tours") or {}, **(packet.get("playingDays") or {})}
        for tours in days.values():
            for tour, groups in tours.items():
                for group in groups:
                    for match in group.get("matches") or []:
                        add(match, source="saved programme", circuit=tour, name=group.get("name"))
    aliases = {}
    for day_key, candidates in index.items():
        for row in candidates:
            key = *day_key, folded(row.name)
            if row.source != "desk" or len(public_editions[key]) != 1:
                continue
            edition = next(iter(public_editions[key]))
            if any(m.source == "public" and m.name == edition and m.start == row.start
                   and _same_pair(m.players, row.players) for m in candidates):
                aliases[key] = edition
    return index, aliases, public_editions


def _scheduled_tournament(row, start, calendar):
    index, editions, public_editions = calendar
    circuit = "WTA" if row["tour"].startswith("WTA") else "ATP"
    key = circuit, _day(start)
    players = _pair(row.get("home"), row.get("away"))
    if not players:
        return ""
    candidates = {m for m in index[key] if _same_pair(players, m.players)}
    if not candidates:
        return ""

    def edition(name):
        return editions.get((*key, folded(name)), name)

    exact = {edition(m.name) for m in candidates if m.start == start}
    if exact:
        return next(iter(exact)) if len(exact) == 1 else ""

    source_matches = defaultdict(set)
    full_sources = candidates - {m for m in candidates if m.source == "saved programme"}
    for m in full_sources or candidates:
        name = edition(m.name)
        source_matches[m.source].add((folded(name), m.match_id or m.start))
    # One match per source. A changed start in another source can still
    # corroborate the edition, while an ambiguous draw or edition is held.
    names = {edition(m.name) for m in full_sources or candidates}
    if len(names) != 1 or any(len(rows) != 1 for rows in source_matches.values()):
        return ""
    name = next(iter(names))
    # A calendar may collapse two contemporaneous editions to a city.
    # With no exact start or edition-specific pair, that city is ambiguous.
    if ("public" not in source_matches and
            len(public_editions[*key, folded(name)]) > 1):
        return ""
    return name


def _feed_keys(row, hint, start):
    for field in ("tournament_id", "league_id"):
        if value := hint.get(field):
            yield f"{_day(start)}|{row['tour']}|{field}:{value}"


def _catalog(rows, hints, previous, observed):
    from pinnradar_tennis import utc

    oldest = str(_day(observed) - timedelta(days=7))
    out = {key: value for key, value in previous.items() if key.split("|", 1)[0] >= oldest}
    for event_id, row in rows.items():
        start = utc(row.get("start"))
        hint = hints.get(event_id) or {}
        original = _display_name(row.get("league"))
        name = _display_name(hint.get("name")) or original
        if not start or not name or row.get("tour") not in TOUR_PREFIX:
            continue
        city = _name(hint.get("city")) or (_city(original) if original else "")
        for key in _feed_keys(row, hint, start):
            if key not in out:
                out[key] = {"name": name, "city": city}
            elif out[key] and folded(out[key]["name"]) == folded(name):
                out[key] = {"name": name, "city": out[key]["city"] or city}
            else:
                # A generic or reused ID must never transfer one event's label to another tournament.
                out[key] = None
    return out


def project(latest, programmes, hints, *, catalog=None):
    from pinnradar_tennis import utc

    observed = utc(latest["observed"])
    calendar = _programme_index(programmes, observed)
    rows = latest.get("listings", latest.get("events", {}))
    saved_ids = _catalog(rows, hints, catalog or {}, observed)
    report = dict(observed=latest["observed"], current=0, missing=0, labels={})
    if saved_ids:
        report["league_catalog"] = saved_ids
    for event_id, row in rows.items():
        start = utc(row.get("start"))
        if not start or start <= observed or row.get("play_state") == "started":
            continue
        report["current"] += 1
        league = row.get("league") or ""
        if _display_name(league):
            continue
        tour = TOUR_PREFIX.get(row.get("tour"))
        if not tour or not row.get("fixture"):
            report["missing"] += 1
            continue
        hint = hints.get(event_id) or {}
        by_id = next((saved_ids[key] for key in _feed_keys(row, hint, start) if saved_ids.get(key)), {})
        name = by_id.get("name") or _display_name(hint.get("name"))
        city = _name(hint.get("city")) or by_id.get("city")
        if not name or not city:
            match = _scheduled_tournament(row, start, calendar)
            name = name or match or city
            city = city or _city(match)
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
    public = _optional(store, PUBLIC_CALENDAR)
    if public:
        programmes.append(public)
    prior = _optional(store, OBJECT) or {}
    prior_observed = utc(prior.get("observed"))
    catalog = prior.get("league_catalog") if prior_observed and prior_observed <= observed else None
    report = project(latest, programmes, hints, catalog=catalog)
    store.put(OBJECT, report, replace=True)
    total, missing = report["current"], report["missing"]
    warning = "::warning::" if total and missing * 10 > total else ""
    print(f"{warning}Desk tournament cities for scan {report['observed']}: "
          f"{missing}/{total} current rows missing a city.")


if __name__ == "__main__":
    from pinnradar_tennis import Store

    publish(Store())
