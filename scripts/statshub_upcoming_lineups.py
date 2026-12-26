"""Collect StatsHub confirmation only for fixtures that still need a second vote."""
from datetime import timedelta, timezone

import lineup_cross_check as check
from shots_fable import alike

BEFORE_KICKOFF = timedelta(minutes=75)
AFTER_KICKOFF = timedelta(minutes=15)
RETAIN = timedelta(days=7)
LEAGUES = {
    "epl": "premier-league.0z9xjh1", "serie-a": "serie-a.17atem7", "la-liga": "laliga.1ddpw68",
    "bundesliga": "bundesliga.19a8rva", "ligue-1": "ligue-1.13zyav8",
}


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def in_window(fixture, now):
    kickoff = check._kickoff(fixture.get("kickoff_utc"))
    return kickoff is not None and -AFTER_KICKOFF <= kickoff - now <= BEFORE_KICKOFF


def _native_key(value):
    return value.rsplit(".", 1)[-1] if isinstance(value, str) and "." in value else None


def _match(league, fixture, response, identities):
    def same_club(left, right):
        if identities:
            owners = [identities.lookup_public({"kind": "clubs", "name": name}) for name in (left, right)]
            if all(owners):
                return owners[0]["id"] == owners[1]["id"]
        return alike(left, right)

    kickoff = check._kickoff(fixture["kickoff_utc"]).timestamp()
    found = [event for event in response.get("fixtures", [])
             if _native_key(event.get("id")) and event.get("competitionId") == LEAGUES.get(league)
             and event.get("gender") == "M" and event.get("status") in {"upcoming", "scheduled", "live", "finished"}
             and type(event.get("kickoffTimestamp")) in (int, float)
             and abs(event["kickoffTimestamp"] - kickoff) <= 300
             and all(_native_key(event.get(side + "TeamId"))
                     and same_club(fixture[side + "_team"], event.get(side + "TeamName") or "")
                     for side in check.SIDES)]
    if len(found) != 1:
        return None
    return {key: found[0][key] for key in ("id", "homeTeamId", "awayTeamId")}


def _read_sheet(league, fixture, event, response, now):
    packet = response.get("lineups") or {}
    if packet.get("available") is not True or _native_key(packet.get("matchId")) != _native_key(event["id"]):
        return None, "unavailable"
    out = {}
    for side in check.SIDES:
        team = packet.get(side) or {}
        if _native_key(team.get("teamId")) != _native_key(event[side + "TeamId"]):
            return None, "unavailable"
        status = team.get("status")
        if team.get("confirmed") is False or status in {"predicted", "expected", "provisional"}:
            return None, "predicted"
        if team.get("confirmed") is not True and status != "confirmed":
            return None, "unavailable"
        players = team.get("players") or []
        if not all(isinstance(player, dict) and _native_key(player.get("id")) for player in players):
            return None, "incomplete"
        if not check.complete_xi([player.get("name") for player in players]) or len({p["id"] for p in players}) != 11:
            return None, "incomplete"
        starters = [dict(id=p["id"], name=p["name"], role_group="GK" if p.get("position") == "GK" else "")
                    for p in players]
        out[side] = dict(team_id=event[side + "TeamId"], confirmed=True, type="confirmed", starters=starters)
    return dict(league=league, fixture_id=fixture["fixture_id"], home_team=fixture["home_team"],
                away_team=fixture["away_team"], time_utc=fixture["kickoff_utc"],
                fetched_at=stamp(now), **out), "confirmed"


def _observe(entry, source, sheet, now):
    captured = check._kickoff(sheet.get("fetched_at"))
    entry["first_confirmed"].setdefault(source, stamp(min(now, captured)) if captured else stamp(now))


def _log(fixture, entry, pitch, feed, hub_state, now):
    states = dict(zip(check.SHEET_SOURCES, (
        "predicted" if pitch else "unavailable", "unavailable", hub_state)))
    for source, sheet in check.confirmed_sources(pitch, feed).items():
        _observe(entry, source, sheet, now)
        states[source] = "confirmed"
    if hub_state == "confirmed":
        states["StatsHub"] = "confirmed"
    notes = ", ".join(f"{source} {state} (first confirmed {entry['first_confirmed'].get(source, 'unseen')})"
                      for source, state in states.items())
    print(f"Line-up confirmations for {fixture['home_team']} v {fixture['away_team']} "
          f"({fixture['kickoff_utc']}): {notes}")


def collect(fixtures, state, pitch, feed, identities, read, now, *, clock=None):
    """Poll once per fixture per ten-minute slot. Keep the observed confirmations and UTC call totals."""
    if clock is None:
        clock = lambda: now
    cutoff = stamp(now - RETAIN)
    saved = {row["fixture_id"]: row for row in state.get("fixtures", [])
             if (kickoff := check._kickoff(row.get("time_utc"))) and kickoff > now - RETAIN}
    observations = {key: value for key, value in state.get("observations", {}).items()
                    if value.get("kickoff", "") >= cutoff}
    calls = {day: dict(counts) for day, counts in state.get("calls", {}).items() if day >= cutoff[:10]}
    initial = dict(calls.get(now.astimezone(timezone.utc).date().isoformat(), {}))
    failed = False
    slot = int(now.timestamp()) // 600
    seen = set()

    def request(name, args):
        day = clock().astimezone(timezone.utc).date().isoformat()
        counts = calls.setdefault(day, {})
        counts[name] = counts.get(name, 0) + 1
        return read(name, args)

    for league, fixture in fixtures:
        key = fixture["fixture_id"]
        if key in seen or not in_window(fixture, now):
            continue
        seen.add(key)
        kickoff = stamp(check._kickoff(fixture["kickoff_utc"]))
        entry = dict(observations.get(key) or {})
        if entry.get("kickoff") != kickoff:
            entry = {"kickoff": kickoff, "first_confirmed": {}}
            saved.pop(key, None)
        else:
            entry["first_confirmed"] = dict(entry["first_confirmed"])
        observations[key] = entry
        pitch_sheet = check.sheet_for(pitch, league, fixture)
        feed_sheet = check.sheet_for(feed, league, fixture)
        hub_sheet = saved.get(key)

        def agreed():
            return check.consensus(fixture, pitch_sheet, feed_sheet, hub_sheet, identities=identities)[0] == check.AGREED

        if read is not None and not failed and not entry.get("stopped") and not agreed():
            try:
                if not entry.get("match") and entry.get("search_slot") != slot and in_window(fixture, clock()):
                    entry["search_slot"] = slot
                    result = request("search", {"query": f"{fixture['home_team']} v {fixture['away_team']}"})
                    if event := _match(league, fixture, result, identities):
                        entry["match"] = event
                if entry.get("match") and entry.get("lineups_slot") != slot and in_window(fixture, clock()):
                    entry["lineups_slot"] = slot
                    result = request("getLineups", {"matchId": entry["match"]["id"]})
                    hub_sheet, entry["statshub_status"] = _read_sheet(
                        league, fixture, entry["match"], result, clock())
                    if hub_sheet:
                        saved[key] = hub_sheet
                    else:
                        saved.pop(key, None)
            except Exception as error:  # The connector's failure cannot block the other line-up sources.
                status = getattr(error, "status_code", None)
                failure = status if type(status) is int else type(error).__name__
                print(f"::warning::StatsHub line-up refresh stopped this tick ({failure}).")
                failed = True
        observed_at = clock()
        if hub_sheet:
            _observe(entry, "StatsHub", hub_sheet, observed_at)
        if agreed():
            entry["stopped"] = True
        _log(fixture, entry, pitch_sheet, feed_sheet, entry.get("statshub_status", "unseen"), observed_at)

    day = now.astimezone(timezone.utc).date().isoformat()
    counts = calls.get(day, {})
    for tool in ("search", "getLineups"):
        total = counts.get(tool, 0)
        print(f"StatsHub {tool} requests for {day} UTC: {total} today, {total - initial.get(tool, 0)} this run.")
    return dict(fixtures=list(saved.values()), observations=observations, calls=calls)


def existing_reader():
    """Use the checkout of the existing hosted OAuth client, with lazy login."""
    import os

    if not os.getenv("STATSHUB_DAILY_AUTH"):
        print("::warning::StatsHub connection unavailable for this run.")
        return None
    provider = None

    def read(name, arguments):
        nonlocal provider
        if provider is None:
            from statshub_daily_io import Provider, Store
            provider = Provider(Store())
        return provider.read(name, arguments)

    return read
