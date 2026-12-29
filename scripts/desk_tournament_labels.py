"""Resolve presentation labels from saved feed metadata and playing calendars."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import time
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


def _label_from_editions(names):
    names = sorted(set(names))
    if not names:
        return ""
    if len({folded(name) for name in names}) == 1:
        return names[0]
    cities = {folded(_city(name)): _city(name) for name in names}
    return next(iter(cities.values())) if len(cities) == 1 else ""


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
    from tennis_sharp_feed import utc

    index = defaultdict(set)

    def add(entry, *, source, circuit, name):
        start = utc(entry.get("start"))
        players = _pair(entry.get("home"), entry.get("away"))
        if not (start and players and (name := _display_name(name)) and circuit in {"ATP", "WTA"}):
            return
        key = circuit, _day(start)
        index[key].add(CalendarMatch(name, start, players, source, str(entry.get("match_id") or "")))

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
    return index


def _unique_calendar_label(matches):
    source_matches = defaultdict(set)
    for match in matches:
        source_matches[match.source].add(match.match_id or match.start)
    if any(len(rows) != 1 for rows in source_matches.values()):
        return ""
    return _label_from_editions(match.name for match in matches)


def _scheduled_tournament(row, start, calendar):
    circuit = "WTA" if row["tour"].startswith("WTA") else "ATP"
    players = _pair(row.get("home"), row.get("away"))
    if not players:
        return ""
    candidates = {m for m in calendar[circuit, _day(start)] if _same_pair(players, m.players)}
    exact = {m for m in candidates if m.start == start}
    if exact:
        return _unique_calendar_label(exact)
    full_sources = {m for m in candidates if m.source != "saved programme"}
    return _unique_calendar_label(full_sources or candidates)


def _feed_keys(row, hint, start):
    for field in ("tournament_id", "league_id"):
        if value := hint.get(field):
            yield f"{_day(start)}|{row['tour']}|{field}:{value}"


def _catalog(rows, hints, previous, observed):
    from tennis_sharp_feed import utc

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
            elif out[key] and (label := _label_from_editions((out[key]["name"], name))):
                out[key] = {"name": label, "city": out[key]["city"] or city}
            else:
                # A generic or reused ID must never transfer one event's label to another tournament.
                out[key] = None
    return out


def project(latest, programmes, hints, *, catalog=None):
    from tennis_sharp_feed import utc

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
    from tennis_sharp_feed import utc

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


def run(work, sleep=time.sleep):
    """The city names are made again at every scan, so a short storage fault is a warning, not a failed job."""
    from tennis_sharp_feed import RETRYABLE_STORAGE

    for wait in (5, 15, None):
        try:
            return work()
        except RETRYABLE_STORAGE as exc:
            if wait is None:
                print(f"::warning::Desk tournament cities not saved ({type(exc).__name__}). The next scan makes them again.")
            else:
                sleep(wait)


if __name__ == "__main__":
    from tennis_sharp_feed import Store

    run(lambda: publish(Store()))
