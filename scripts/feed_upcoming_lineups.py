"""Read corroborating XIs through the private football connection."""
import os
from contextlib import contextmanager
from datetime import timedelta

import requests

import fair_odds_board as board
import lineup_cross_check as check
from shots_fable import alike

KICKOFF_SLACK = timedelta(minutes=5)
MAX_EVENT_READS = 48
LIST_PAGES = 3
PAGE_SIZE = 200
RETAIN = timedelta(hours=4)


def _confirmed(event, packet):
    if packet.get("event_id") != event["id"] or packet.get("lineup_status") != "confirmed" or packet.get("beta") is True:
        return None
    sides = {}
    for side in check.SIDES:
        squad = (packet.get("lineups") or {}).get(side) or {}
        players = squad.get("players") or []
        names = [player.get("name") for player in players]
        if not squad.get("team_id") or squad["team_id"] != event.get(side + "_team_id") or not check.complete_xi(names):
            return None
        sides[side] = dict(confirmed=True, type="confirmed", team_id=squad["team_id"],
                           formation=squad.get("formation"), starters=[dict(name=name) for name in names])
    return sides


def collect(fixtures, saved, get, now):
    """Retain recent verified sheets and check the exact events due this tick."""
    def identity(entry):
        return (entry["league"], entry["home_team"], entry["away_team"], board.instant(entry["time_utc"]))

    held = {identity(entry): entry for entry in saved
            if (kickoff := board.instant(entry.get("time_utc"))) and kickoff >= now - RETAIN}
    if not fixtures:
        return list(held.values())
    times = [board.instant(fixture["kickoff_utc"]) for _, fixture in fixtures]
    try:
        events = []
        for page in range(LIST_PAGES):
            listing = get("/api/v2/events/", date_from=(min(times) - KICKOFF_SLACK).isoformat(),
                          date_to=(max(times) + KICKOFF_SLACK).isoformat(),
                          limit=PAGE_SIZE, offset=page * PAGE_SIZE)
            if not isinstance(listing.get("results"), list):
                raise ValueError("Incomplete Private feed event list")
            events.extend(listing["results"])
            if not listing.get("next"):
                break
        else:
            print("::warning::Private feed event list exceeded the page cap; retained saved XIs.")
            return list(held.values())
    except (requests.RequestException, ValueError):
        print("::warning::Private feed event list unavailable; retained saved XIs.")
        return list(held.values())
    reads = 0
    for (league, fixture), kickoff in zip(fixtures, times):
        matches = [event for event in events
                   if type(event.get("id")) is int and not event.get("replaced_by")
                   and event.get("status") not in {"cancelled", "postponed"}
                   and (event_kickoff := board.instant(event.get("event_date")))
                   and abs(event_kickoff - kickoff) <= KICKOFF_SLACK
                   and all(alike(fixture[side + "_team"], event.get(side + "_team") or "") for side in check.SIDES)]
        if len(matches) != 1:
            print(f"Private feed event unresolved for {fixture['home_team']} v {fixture['away_team']} ({len(matches)} matches).")
            continue
        if reads == MAX_EVENT_READS:
            print("::warning::Private feed line-up request cap reached.")
            break
        event = matches[0]
        reads += 1
        try:
            packet = get(f"/api/v2/events/{event['id']}/lineups/")
            sides = _confirmed(event, packet)
        except (requests.RequestException, ValueError) as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            print(f"::warning::Private feed line-up read failed ({status or type(error).__name__}).")
            if status in {401, 403, 429}:
                break
            continue
        key = (league, fixture["home_team"], fixture["away_team"], kickoff)
        if sides:
            updated = dict(league=league, home_team=key[1], away_team=key[2],
                           fixture_id=fixture.get("fixture_id"), time_utc=kickoff.isoformat(), **sides)
            held[key] = updated
        elif packet.get("event_id") == event["id"] and packet.get("lineup_status") in {"predicted", "unavailable"}:
            held.pop(key, None)
    return list(held.values())


class FeedConnectionError(Exception):
    """A safe connection error for job logs."""


@contextmanager
def client():
    from hosted_match_store import checksum
    from published_team_context_job import ORIGIN_HASH
    from soccer_data_feed import PrivateStore

    key = os.environ.get("FOOTBALL_CONTEXT_KEY", "").strip()
    if not key:
        raise FeedConnectionError("Private football connection key unavailable")
    try:
        connection = PrivateStore().get("published-team-xg-v1/connection.json") or {}
        origin = (connection.get("origin") or "").rstrip("/")
    except (AttributeError, KeyError, ValueError, requests.RequestException):
        raise FeedConnectionError("Private football connection settings unavailable") from None
    if checksum(origin.encode()) != ORIGIN_HASH:
        raise FeedConnectionError("Unexpected private football connection")

    with requests.Session() as session:
        session.headers.update({"Authorization": "Token " + key, "Accept": "application/json"})

        def get(path, **params):
            response = session.get(origin + path, params=params, timeout=8, allow_redirects=False)
            if response.status_code != 200:
                raise requests.HTTPError("Private feed read refused", response=response)
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid private feed response")
            return payload

        yield get
