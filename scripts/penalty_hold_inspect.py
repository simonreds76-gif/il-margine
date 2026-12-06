"""Show why one finished fixture's penalties are held, from the saved copies only (no feed request).

Prints shapes, not payloads: for each penalty shot its minute and result, and for the timeline the
penalty-like events with their minute, added time and period, and whether team and player match the shot.
"""
import argparse
import os
from collections import Counter

from soccer_data_feed import Feed, dt, norm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--league", required=True)
    parser.add_argument("--date", required=True, help="match date, YYYY-MM-DD (UTC)")
    parser.add_argument("--club", required=True, help="part of either club's name")
    args = parser.parse_args()
    feed = Feed(cache_only=True)
    rows, saved_at = feed.calendar(args.league)
    hits = [f for f in rows if dt(f["utc_date"]).date().isoformat() == args.date
            and any(norm(args.club) in norm(f[s]["name"]) for s in ("home_team", "away_team"))]
    print(f"calendar saved at {saved_at}; fixtures matching: {len(hits)}")
    if len(hits) != 1:
        return 1
    f = hits[0]
    print(f"status={f.get('status')} score={(f.get('score') or {}).get('home')}-{(f.get('score') or {}).get('away')}")
    base = "matches/" + f["id"]
    packet = feed.read(base + "/shotmap")["body"]
    shots = packet.get("data") or []
    print(f"shot map: {len(shots)} shots, final={packet.get('meta', {}).get('is_final')}")
    penalties = [s for s in shots if s.get("is_penalty") or s.get("situation") == "penalty"]
    for i, s in enumerate(penalties, 1):
        side = "home" if s.get("team_id") == f["home_team"]["id"] else "away"
        print(f"  penalty shot {i}: side={side} minute={s.get('minute')!r} result={s.get('result')!r} situation={s.get('situation')!r} "
              f"is_penalty={s.get('is_penalty')!r} has_id={bool(s.get('id'))} extra keys={sorted(k for k in s if 'time' in k or 'period' in k or 'added' in k)}")
    timeline = feed.read(base + "/timeline")["body"]["data"]
    events = timeline.get("events") or []
    print(f"timeline: {len(events)} events; types: {dict(Counter(e.get('type') for e in events))}")
    for e in events:
        kind = str(e.get("type") or "")
        late = type(e.get("minute")) is int and e["minute"] >= 88
        if "penal" not in kind and not (late and "goal" in kind):
            continue
        matches = [i for i, s in enumerate(penalties, 1) if (e.get("team") or {}).get("id") == s.get("team_id")
                   and (e.get("player") or {}).get("id") == s.get("player_id")]
        print(f"  event type={kind!r} minute={e.get('minute')!r} extra_time={e.get('extra_time')!r} period={e.get('period')!r} "
              f"same team and player as penalty shot(s) {matches} keys={sorted(e)}")
    if os.environ.get("FOOTBALL_HOSTED_MATCH_EVIDENCE") == "1":
        from hosted_match_consumers import matched_final, scope, session
        try:
            reader = session(feed)
            found = reader.penalties(matched_final(reader, scope(f), f), f)
            print("archive reading:", [(("home" if p["team_id"] == f["home_team"]["id"] else "away"), p["label"], p["outcome"]) for p in found])
        except Exception as error:  # shape report only
            print(f"archive reading unavailable: {type(error).__name__}: {str(error)[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
