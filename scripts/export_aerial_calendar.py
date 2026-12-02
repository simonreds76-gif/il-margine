"""Join the existing private calendar to archived Air Control team identities."""
from collections import defaultdict
from datetime import timedelta
import gzip
import json
from pathlib import Path

from football_feed_consumers import game_id, team
from soccer_data_feed import Feed, LEAGUES, dt, opaque


def calendar(archive, feed):
    index = defaultdict(list)
    for row in archive["fixtures"]:
        index[str(row["league_id"]),row["season"],team(row["home"]),team(row["away"])].append(row)
    fixtures, stamps = [], []
    now = feed.clock()
    for league, (_, lid, label) in LEAGUES.items():
        matches, stamp = feed.calendar(league)
        stamps.append(dt(stamp))
        for match in matches:
            kickoff = dt(match["utc_date"])
            if match["status"] not in {"scheduled","timed"} or not now < kickoff <= now + timedelta(days=8):
                continue
            home, away = [match[side+"_team"] for side in ("home","away")]
            year = kickoff.year if kickoff.month >= 7 else kickoff.year-1
            season = f"{year}/{year+1}"
            prior = index[str(lid),season,team(home["name"]),team(away["name"])]
            # A missing or ambiguous join gets an independent ID and no archived player history.
            old = prior[0] if len(prior) == 1 else {}
            fixtures.append(dict(id=old.get("id") or game_id(league,match), league_id=str(lid),league=label,
                season=season,date=kickoff.isoformat(),disposition="not_completed",match_url="",
                home_id=old.get("home_id") or "t-"+opaque(league,home["id"]),
                away_id=old.get("away_id") or "t-"+opaque(league,away["id"]),
                home=old.get("home") or home["name"],away=old.get("away") or away["name"]))
    if len({f["id"] for f in fixtures}) != len(fixtures):
        raise ValueError("Ambiguous saved fixture")
    return {"observed_at":min(stamps).isoformat(),"fixtures":fixtures}


if __name__ == "__main__":
    archive = json.loads(gzip.decompress(Path("data/aerial/calendar.json.gz").read_bytes()))
    packet = calendar(archive,Feed(cache_only=True))
    Path(".football-feed/air-calendar.json").write_text(json.dumps(packet),encoding="utf-8")
    print("Air Control saved calendar:", len(packet["fixtures"]), "upcoming fixtures; oldest calendar", packet["observed_at"])
