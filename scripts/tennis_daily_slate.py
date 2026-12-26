"""Current-run evidence for the daily ATP and Challenger pricing gate."""
import csv
import math
import os
import re
from datetime import date, timedelta, timezone
from pathlib import Path

from tennis_qualifying_coverage import event_key, is_upcoming_quote
from tennis_refresh_freshness import atomic, load, now, sha, timestamp
from tennis_tournament_category import resolve_category

# OnCourt's stand-ins for a place in the draw that is not decided yet.
OPEN_PLACES = {"", "0", "3699", "3700"}


def record_scrape(rows, snapshot=None):
    """Only the daily orchestrator requests this short-lived receipt."""
    path = os.environ.get("TENNIS_DAILY_RECEIPT")
    if path:
        atomic(Path(path), dict(run_id=os.environ["TENNIS_RUNTIME_RUN_ID"],
                                checked_at=now().isoformat(), rows=rows,
                                outcome="captured" if rows else "no_fixtures",
                                snapshot_sha256=sha(snapshot) if rows else None))


def verified_rows(folder, exports, name, required):
    path = folder / name
    if sha(path) != exports[name]["sha256"]:
        raise ValueError("changed native export")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("invalid native header")
        yield from reader


def scheduled_singles(folder, run_id, clock):
    """The open singles in this run's own export.

    fixtures: matches with a play date of today or tomorrow.
    waiting:  matches in a current draw with no play date or an open place yet.
    later:    any other open match, such as a draw for next week or a match in play.
    team:     team events (United Cup and similar), which the live models do not price.
    """
    receipt = load(folder / "extraction-status.json")
    if (not run_id or receipt.get("run_id") != run_id or receipt.get("state") != "VERIFIED"
            or not 0 <= (clock - timestamp(receipt["completed_at"])).total_seconds() <= 7200):
        raise ValueError("unverified schedule")
    exports = receipt["exports"]
    tours = {row["id"]: row for row in verified_rows(
        folder, exports, "tours_atp.csv", {"id", "date", "rank", "name"})}
    players = {row["id"]: row["name"].strip() for row in verified_rows(
        folder, exports, "players_atp.csv", {"id", "name"})}
    if not tours or not players:
        raise ValueError("missing native identities")
    today = clock.date()
    fields = {"tour_id", "date", "player1_id", "player2_id", "round_id", "result", "complete", "live"}
    fixtures, waiting, later, team = {}, 0, 0, 0
    for row in verified_rows(folder, exports, "today_atp.csv", fields):
        if row["result"].strip():
            continue
        tour = tours[row["tour_id"]]
        rank = int(tour["rank"])
        if rank not in (1, 2, 3, 4):
            continue
        ids = (row["player1_id"].strip(), row["player2_id"].strip())
        undecided = any(pid in OPEN_PLACES for pid in ids)
        names = [] if undecided else [players[pid] for pid in ids]
        if any("/" in name or "&" in name for name in names):
            continue
        category = resolve_category(tour["name"], tour["date"], rank, row["round_id"])
        if category["category_reason"] == "unsupported_competition_format":
            team += 1
            continue
        if any(row[k].strip().lower() in ("1", "true") for k in ("live", "complete")):
            later += 1
            continue
        if row["date"]:
            day = date.fromisoformat(row["date"][:10])
            if not today <= day <= today + timedelta(days=1):
                later += 1
                continue
        else:
            # Draws for distant editions can be present weeks before play.
            start = date.fromisoformat(tour["date"][:10])
            if start > today + timedelta(days=4) or start < today - timedelta(days=14):
                later += 1
                continue
        if undecided or not row["date"]:
            waiting += 1
            continue
        pair = tuple(sorted(map(int, ids)))
        if not all(names) or pair[0] <= 0 or pair[0] == pair[1]:
            raise ValueError("uncertain scheduled singles")
        key = (int(row["tour_id"]), int(row["round_id"]), *pair)
        fixtures[key] = ("Challenger" if rank == 1 else "ATP", tour["name"], day)
    return {"fixtures": fixtures, "waiting": waiting, "later": later, "team": team}


def missing_prices(fixtures, markets, resolve, clock):
    """Use unambiguous player IDs, both sides of a future quote and the same event."""
    from tennis_paper_quote_identity import tournament
    pending = set(fixtures)
    for row in markets:
        if not is_upcoming_quote(row, clock):
            continue
        try:
            odds = [float(row[k]) for k in ("odds1", "odds2")]
        except (KeyError, TypeError, ValueError):
            continue
        if not all(math.isfinite(v) and v > 1 for v in odds):
            continue
        pair = [resolve(row[k])[0] for k in ("player1_name", "player2_name")]
        if not all(pair):
            continue
        pair = tuple(sorted(pair))
        league = row["league_name"]
        kickoff = timestamp(row["kickoff_iso"]).astimezone(timezone.utc).date()
        qualifying = re.search(r"\b(?:qualif\w*|q[123])\b", league, re.I)
        matches = []
        for key, (level, name, day) in fixtures.items():
            if level != row["league"] or pair != key[2:]:
                continue
            # Native dates are local. Allow a UTC midnight crossing only.
            if abs((kickoff - day).days) > 1 or (qualifying and key[1] not in (1, 2, 3)):
                continue
            city = tournament(name.split(" - ")[-1])
            event = event_key(name) if level == "ATP" else None
            same_event = event and event == event_key(league)
            if same_event or (city and city <= tournament(league)):
                matches.append(key)
        if len(matches) == 1:
            pending.discard(matches[0])
    return sorted(pending)


def daily_inputs(root, path, clock, run_id):
    receipt = load(path)
    checked = timestamp(receipt["checked_at"])
    if (receipt["run_id"] != run_id or not run_id or checked.date() != clock.date()
            or not 0 <= (clock - checked).total_seconds() <= 7200):
        raise ValueError("wrong or stale scrape")
    rows = receipt["rows"]
    if type(rows) is not int or rows < 0 or receipt["outcome"] != ("captured" if rows else "no_fixtures"):
        raise ValueError("inconsistent scrape outcome")
    snapshot = root / "data" / f"pinnacle-odds-{clock.date()}.csv" if rows else None
    if receipt["snapshot_sha256"] != (sha(snapshot) if snapshot else None):
        raise ValueError("wrong price file")
    return receipt, snapshot, scheduled_singles(root / "data/oncourt", run_id, clock)
