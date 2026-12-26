"""Read corroborating XIs through the private football connection."""
import json
import os
from contextlib import contextmanager, suppress
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

import fair_odds_board as board
from fotmob_saved_formations import formation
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
                           fixture_id=fixture.get("fixture_id"), time_utc=kickoff.isoformat(),
                           fetched_at=now.isoformat(timespec="seconds").replace("+00:00", "Z"), **sides)
            prior = held.get(key) or {}
            if all(updated[side] == prior.get(side) for side in check.SIDES) and prior.get("fetched_at"):
                updated["fetched_at"] = prior["fetched_at"]
            held[key] = updated
        elif packet.get("event_id") == event["id"] and packet.get("lineup_status") in {"predicted", "unavailable"}:
            held.pop(key, None)
    return list(held.values())


def archived_formations(reader, league, fixture, kickoff, now, identity=None):
    """Read display-only shapes, including an official sheet archived after kickoff."""
    from hosted_match_consumers import BAD

    shapes = board.saved_feed_formations(fixture)
    try:
        doc = reader.find(league, kickoff, fixture["home_team"], fixture["away_team"])
        packet = reader.payload(doc, "lineups", stage="confirmed", before=now)
        entry = _confirmed(doc["fixture"], packet)
    except BAD:
        return shapes
    if entry:
        sources = {"board": check._board_players(fixture), "private feed": check._sheet_players(entry)}
        ids = check._source_identities(identity, fixture, None, sources)
        for side in check.SIDES:
            if check._unmatched(sources["board"][side], sources["private feed"][side],
                                ids["board"][side], ids["private feed"][side]):
                shapes.pop(side, None)
            elif shape := formation(entry[side].get("formation")):
                shapes[side] = shape
    return shapes


def save_archived_formations(path, league, feed):
    """Save verified archive shapes separately from player ordering and XI evidence."""
    from hosted_match_consumers import BAD, session

    payload = board.read_json(path)
    now = feed.clock()
    scope = os.getenv("GOALSCORER_PREMATCH_FIXTURES")
    fixture_ids = set(json.loads(scope)) if scope is not None else None
    due = [(fixture, kickoff) for fixture in payload.get("fixtures", [])
           if fixture.get("fixture_id") and fixture.get("lineup_type") == "standard"
           and (fixture_ids is None or fixture["fixture_id"] in fixture_ids)
           and (kickoff := board.instant(fixture.get("kickoff_utc")))
           and now - RETAIN <= kickoff <= now + timedelta(minutes=75)
           and all(check.complete_xi(fixture.get(side + "_players") or []) for side in check.SIDES)]
    if not due:
        return
    try:
        reader = session(feed)
    except BAD:
        print("::warning::Private formation archive unavailable.")
        return
    if reader is None:
        return

    identity = check.load_identities(board.ROOT)
    changed = False
    for fixture, kickoff in due:
        shapes = archived_formations(reader, league, fixture, kickoff, now, identity)
        if shapes:
            saved = dict(fixture_id=fixture["fixture_id"], kickoff_utc=fixture["kickoff_utc"],
                         lineup_fingerprint=board.fingerprint(fixture), **shapes)
            if saved != fixture.get("feed_formations"):
                fixture["feed_formations"] = saved
                changed = True
        elif "feed_formations" in fixture:
            fixture.pop("feed_formations")
            changed = True

    if changed:
        temp = None
        try:
            with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
                temp = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            temp.replace(path)
        except OSError:
            print("::warning::Private formation metadata could not be saved.")
        finally:
            if temp is not None:
                with suppress(OSError):
                    temp.unlink(missing_ok=True)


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
