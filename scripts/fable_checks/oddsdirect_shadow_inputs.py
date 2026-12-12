"""Read saved OddsDirect Bet365 ladders for the private forward shadow."""
from collections import Counter
from datetime import datetime

from fable_forward_inputs import document, price_record
from football_prop_names import utc
from football_shots_extract import decimal
from oddsdirect_capture import COMPETITIONS

ODDSDIRECT_SOURCE = "oddsdirect_bet365"
MARKETS = {
    "player_shots": ("player shots", "shots"),
    "player_shots_on_target": ("player shots on target", "shots_on_target"),
    "player_fouls_cards": ("player fouls committed", "fouls_committed"),
    "player_fouled": ("player to be fouled", "fouls_won"),
    "player_tackles": ("player tackles", "tackles"),
}


def odds_observations(capture, scope, rejected):
    fixture = capture["fixture"]
    event = fixture["fixture_id"]
    kickoff = utc(fixture["kickoff"])
    captured = utc(capture["captured_at"])
    if (capture["source"] != ODDSDIRECT_SOURCE or COMPETITIONS.get(fixture["competition"]) != scope
            or not kickoff or not captured or not str(event or "").isdigit()
            or not isinstance(capture["rows"], list)
            or any(not isinstance(fixture[k], str) or not fixture[k].strip() for k in ("home", "away"))):
        raise ValueError("Invalid OddsDirect capture")
    base = dict(source=ODDSDIRECT_SOURCE, source_event=str(event), source_player=None, scope=scope,
                home_text=fixture["home"], away_text=fixture["away"], kickoff=kickoff, captured_at=captured,
                offset_minutes=(datetime.fromisoformat(captured)-datetime.fromisoformat(kickoff)).total_seconds()/60,
                capture_kind="oddsdirect", capture_status="saved", scheduled_offset_minutes=None)
    for row in capture["rows"]:
        if not isinstance(row, dict):
            rejected["invalid-row"] += 1
            continue
        market = MARKETS.get(row.get("market_key"))
        if not market:
            continue
        if str(row.get("fixture_id")) != str(event):
            rejected["fixture-mismatch"] += 1
            continue
        label, category = market
        if row.get("period") != "ft" or str(row.get("market", "")).strip().casefold() != label:
            rejected["other-contract"] += 1
            continue
        if row.get("suspended") is not False:
            rejected["suspended-or-unknown"] += 1
            continue
        player = row.get("player")
        name = player.get("name") if isinstance(player, dict) else None
        team = row.get("team")
        threshold = decimal(row.get("line"))
        if (not isinstance(name, str) or not name.strip() or row.get("name") != name
                or team not in ("home", "away", "", None)
                or threshold is None or threshold < 1 or not threshold.is_integer()):
            rejected["unsupported-ladder"] += 1
            continue
        q = price_record(dict(base, name=name, club_text=fixture.get(team) if team else None,
                              market=category, line=threshold-0.5), "Bet365", "over", row.get("odds"))
        if q:
            yield q
        else:
            rejected["invalid-price"] += 1


def read_oddsdirect(args, cutoff):
    path = args.archive/"prices/oddsdirect-bet365/captures"
    rejected = Counter()
    observations = []
    files = 0
    for f in sorted(path.glob("*/*/*/*.json.gz")):
        scope, day, event, _ = f.relative_to(path).parts
        if not args.first <= day <= args.last:
            continue
        capture = document(f)
        fixture = capture["fixture"]
        kickoff = utc(fixture["kickoff"])
        captured = utc(capture["captured_at"])
        if not kickoff or not captured or kickoff[:10] != day or str(fixture["fixture_id"]) != event:
            raise ValueError("OddsDirect capture does not match archive path")
        if datetime.fromisoformat(captured) >= datetime.fromisoformat(cutoff):
            rejected["reads-after-cutoff"] += 1
            continue
        files += 1
        observations.extend(odds_observations(capture, scope, rejected))
    return observations, files, dict(rejected)
