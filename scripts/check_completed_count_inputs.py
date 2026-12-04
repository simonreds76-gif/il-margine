"""Refresh the existing Team Shots completed-fixture receipt before the morning scan."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import requests

import football_shots_completed as reports
from football_shots_inputs import atomic_json, identity, key


# Bound to report-provider IDs and leagues. The model archive uses these names.
CLUB_NAMES = {("epl", "306", "Hull City"): "Hull",
              ("la-liga", "87", "Racing Santander"): "Santander"}


def model_names(fixture):
    named = dict(fixture)
    for side in ("home", "away"):
        name = fixture[side + "_team"]
        named[side + "_team"] = CLUB_NAMES.get((fixture["league"], str(fixture[side + "_id"]), name), name)
    return named


def refresh(folder, now, get):
    check_path = folder / "count-input-completed-check.json"
    extra_path = folder / "count-input-supplement.json"
    previous = json.loads(check_path.read_text(encoding="utf8")) if check_path.exists() else {}
    extra = json.loads(extra_path.read_text(encoding="utf8")) if extra_path.exists() else {}
    with (folder / "team-match-base.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    known = {identity(row) for row in rows}
    known.update(identity(record["rows"][0]) for record in extra.values())
    home_scores = {}
    for row in rows + [record_row for record in extra.values() for record_row in record["rows"]]:
        if row["venue"] == "home":
            home_scores.setdefault(identity(row), set()).add((str(row["goals_for"]), str(row["goals_against"])))
    teams = {(row["league"], key(row["team"])) for row in rows}
    checked = reports.check(get, now, previous)
    missing = []
    for league, block in checked["leagues"].items():
        if block["status"] != "VERIFIED":
            continue
        normalised = {}
        for raw in block["completed"]:
            fixture = model_names(raw)
            fixture_key = identity(fixture)
            if fixture != raw and fixture_key in known and home_scores.get(fixture_key) != {
                    (str(fixture["home_goals"]), str(fixture["away_goals"]))}:
                block.update(status="UNVERIFIED", reason="Final score disagrees at the archived club identity")
                break
            if fixture_key in normalised and normalised[fixture_key] != fixture:
                block.update(status="UNVERIFIED", reason="Conflicting completed fixture identities")
                break
            normalised[fixture_key] = fixture
        else:
            block["completed"] = list(normalised.values())
            missing.extend(f for k, f in normalised.items() if k not in known)
    missing.sort(key=lambda f: (f["date"], f["league"], f["event_id"]))
    recovered = 0
    for fixture in missing[:30]:
        league = fixture["league"]
        url = reports.BASE + reports.SLUGS[league] + "/summary"
        try:
            response = get(url, {"event": fixture["event_id"]})
            payload = response.json()
            competition, = payload["header"]["competitions"]
            if not (str(competition["id"]) == str(payload["header"]["id"]) == str(fixture["event_id"])
                    and payload["header"]["league"]["slug"] == reports.SLUGS[league]):
                raise ValueError("Different match returned by completed report")
            # recovery_rows checks IDs, kickoff, scores and display names against
            # the summary. Project only the two verified display aliases to the model.
            for participant in competition["competitors"]:
                club = participant["team"]
                name = club["displayName"]
                club["displayName"] = CLUB_NAMES.get((league, str(club["id"]), name), name)
            result = reports.recovery_rows(payload, fixture, now, known_teams=teams)
        except (ValueError, KeyError, TypeError, requests.RequestException, RuntimeError) as exc:
            print(f"Pending {league} {fixture['event_id']}: {type(exc).__name__}")
            continue
        if result:
            extra["|".join(identity(fixture))] = dict(rows=result, observed_at=now.isoformat(),
                                                      espn_event_id=fixture["event_id"], source_url=response.url)
            recovered += 1
    if recovered:
        atomic_json(extra_path, extra)
    checked["results_awaiting_recovery"] = len(missing) - recovered
    atomic_json(check_path, checked)
    verified = sum(block["status"] == "VERIFIED" for block in checked["leagues"].values())
    print(f"Completed-fixture calendars {verified}/{len(reports.SLUGS)} verified; "
          f"{recovered}/{len(missing)} missing results recovered.")
    return checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-due", action="store_true")
    opts = parser.parse_args()
    folder = Path("data/football-form")
    now = datetime.now(timezone.utc)
    receipt = folder / "count-input-completed-check.json"
    if opts.if_due and receipt.exists():
        last = json.loads(receipt.read_text(encoding="utf8"))
        blocks = last.get("leagues", {})
        healthy = (set(blocks) == set(reports.SLUGS) and not last.get("results_awaiting_recovery")
                   and all(b.get("status") == "VERIFIED" for b in blocks.values()))
        if last.get("observed_at") and timedelta(0) <= now - datetime.fromisoformat(last["observed_at"]) < timedelta(hours=24 if healthy else 3):
            print("Completed-fixture check already current.")
            return
    calls = 0
    with requests.Session() as session:
        def get(url, params=None):
            nonlocal calls
            if calls >= 75 or not url.startswith(reports.BASE):
                raise RuntimeError("Completed-match request outside the allowed host or budget")
            calls += 1
            response = session.get(url, params=params, timeout=(5, 15), allow_redirects=False)
            response.raise_for_status()
            return response

        refresh(folder, now, get)
    print(f"Completed-fixture HTTP reads: {calls}")


if __name__ == "__main__":
    main()
