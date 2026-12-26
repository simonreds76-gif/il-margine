"""Run the scoped Fair Odds Lab refresh against the saved upcoming fixture slate."""
import argparse
import json
import os
import runpy
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

WINDOW = timedelta(minutes=75)
ROOT = Path(__file__).resolve().parents[1]
LINEUP_LEAGUE_IDS = {"serie-a": 55, "epl": 47, "la-liga": 87, "bundesliga": 54, "ligue-1": 53}
SCOPE_ENV = "GOALSCORER_PREMATCH_FIXTURES"


def fixtures_in_window(fixtures, now):
    from fair_odds_board import instant

    return [(league, fixture) for league, fixture in fixtures
            if (kickoff := instant(fixture.get("kickoff_utc"))) and timedelta(0) <= kickoff - now <= WINDOW]


def scope_ids():
    value = os.getenv(SCOPE_ENV)
    return set(json.loads(value)) if value is not None else None


def due_fixtures(now):
    from goalscorer_v3_board import lineup_fixtures
    from statshub_upcoming_lineups import AFTER_KICKOFF, in_window

    cutoff = now - AFTER_KICKOFF - timedelta(seconds=1)
    return [(league, row) for league, row in lineup_fixtures(ROOT, cutoff)
            if row.get("fixture_id") and in_window(row, now)]


def pitch_refresh(pitch, due, prematch):
    """PitchAPI's sheets for every due fixture, started ones included (its confirmed sheet can come after kick-off);
    pricing keeps the upcoming-only scope."""
    os.environ[SCOPE_ENV] = json.dumps(sorted(f["fixture_id"] for _, f in due))
    try:
        pitch.main()
    finally:
        os.environ[SCOPE_ENV] = json.dumps(sorted(f["fixture_id"] for _, f in prematch))


def refresh(fixtures):
    import feed_upcoming_lineups as feed
    import fair_odds_board as board
    import goalscorer_v3_board as model
    import lineup_cross_check as check
    import pitchapi_upcoming_lineups as pitch
    import statshub_upcoming_lineups as hub

    now = datetime.now(timezone.utc)
    fixtures = [(league, f) for league, f in fixtures if hub.in_window(f, now)]
    if not fixtures:
        return False
    ids = {f["fixture_id"] for _, f in fixtures}
    os.environ[SCOPE_ENV] = json.dumps(sorted(ids))
    matchdays = sorted({(league, board.instant(f["kickoff_utc"]).strftime("%Y%m%d")) for league, f in fixtures_in_window(fixtures, now)})
    preferred_log = runpy.run_path(str(ROOT / "scripts/run-goalscorer-pipeline.py"))["preferred_player_log"]
    for league, matchday in matchdays:
        prefix = "" if league == "serie-a" else league + "-"
        result = subprocess.run([sys.executable, str(ROOT / "scripts/fotmob-fetch-lineups.py"),
                                 "--league-id", str(LINEUP_LEAGUE_IDS[league]), "--date", matchday,
                                 "--player-log", str(preferred_log(league)),
                                 "--out", f"data/goalscorer/{prefix}confirmed-lineups.json"], cwd=ROOT)
        if result.returncode:
            print(f"::warning::Board line-up refresh failed for {league} ({result.returncode}); "
                  "continuing with the saved XI and external sources.")

    # Re-read after the primary refresh. Recent matches stay in both caches so
    # confirmation does not disappear from the board as soon as a match starts.
    now = datetime.now(timezone.utc)
    retained = model.lineup_fixtures(ROOT, now - timedelta(hours=4))
    due = [(league, f) for league, f in retained if f.get("fixture_id") in ids and hub.in_window(f, now)]
    if not due:
        print("Fair Odds Lab: the fixture window closed before the board rebuild.")
        return False
    prematch = fixtures_in_window(due, now)
    os.environ[SCOPE_ENV] = json.dumps(sorted(f["fixture_id"] for _, f in prematch))

    path = ROOT / check.FEED_SHEETS_FILE
    previous = board.read_json(path).get("fixtures", [])
    saved = previous
    if prematch:
        try:
            with feed.client() as get:
                saved = feed.collect(prematch, previous, get, now)
        except feed.FeedConnectionError as error:
            print(f"::warning::{error}; retained saved XIs.")
        if saved != previous:
            path.write_text(json.dumps({"fixtures": saved}, ensure_ascii=False, separators=(",", ":")) + "\n",
                            encoding="utf-8")
    pitch_refresh(pitch, due, prematch)

    path = ROOT / check.STATSHUB_SHEETS_FILE
    previous = board.read_json(path)
    stats_hub = hub.collect(
        due, previous, check.sheets_by_fixture(board.read_json(ROOT / board.SHEETS_FILE)),
        check.sheets_by_fixture({"fixtures": saved}), check.load_identities(ROOT),
        hub.existing_reader(), now, clock=lambda: datetime.now(timezone.utc))
    if stats_hub != previous:
        path.write_text(json.dumps(stats_hub, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    # The pricing subprocess stays scoped to upcoming matches. The board can also
    # correct an XI from the final StatsHub poll after kickoff.
    if prematch:
        subprocess.run([sys.executable, str(ROOT / "scripts/goalscorer_v3_board.py")], check=True, cwd=ROOT)
    board.write_board()
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only report whether the saved slate has a fixture due")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    due = due_fixtures(now)
    print(f"Fair Odds Lab: {len(due)} fixtures inside the T−75 to kickoff+15 line-up window.")
    completed = bool(due) if args.check else bool(due and refresh(due))
    if os.environ.get("GITHUB_OUTPUT"):
        field = "due" if args.check else "rebuilt"
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print(f"{field}={str(completed).lower()}", file=output)


if __name__ == "__main__":
    main()
