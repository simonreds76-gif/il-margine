"""Join the OddsPapi football backfill to our identity map by id only, never by name.

A provider team id is linked to a PitchAPI team id when, across the season, the provider's fixtures for
that team and our PitchAPI matches kick off at the same minutes with that team on the same side, and no
other team comes close. The PitchAPI team id then gives our identity id (IMC) through identity/clubs.json.
A provider fixture is linked when both teams are linked and exactly one of our matches has that home and
away pair within 36 hours. Anything else is held and listed with the reason.
"""
import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

LEAGUES = {"premier-league": "epl", "serie-a": "serie-a", "laliga": "la-liga", "bundesliga": "bundesliga", "ligue-1": "ligue-1"}
SAME_MINUTE = timedelta(minutes=10)
RESCHEDULE = timedelta(hours=36)
MIN_GAMES = 5
SHARE = 0.8         # the linked team must be beside the provider team in at least 80% of its listed games
RUNNER_UP = 0.5     # and no other team in more than half as many


def when(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def link_participants(odds, ours):
    by_league = defaultdict(list)
    for m in ours:
        by_league[m["league"]].append(m)
    votes, seen = defaultdict(Counter), Counter()
    for f in odds:
        league = LEAGUES.get(f.get("group"))
        if not league:
            continue
        ko = when(f["startTime"])
        near = [m for m in by_league[league] if abs(when(m["kickoff"]) - ko) <= SAME_MINUTE]
        for pid, side in ((str(f["participant1Id"]), "home"), (str(f["participant2Id"]), "away")):
            seen[pid] += 1
            for tid in {m[side] for m in near}:
                votes[pid][tid] += 1
    links = {}
    for pid, n in seen.items():
        ranked = votes[pid].most_common(2)
        best, top = ranked[0] if ranked else (None, 0)
        second = ranked[1][1] if len(ranked) > 1 else 0
        ok = n >= MIN_GAMES and top >= SHARE * n and second <= RUNNER_UP * top
        links[pid] = {"ours": best if ok else None, "games": n, "votes": top, "runner_up": second,
                      "status": "linked" if ok else "held"}
    claimed = Counter(l["ours"] for l in links.values() if l["status"] == "linked")
    for l in links.values():
        if l["status"] == "linked" and claimed[l["ours"]] > 1:
            l.update(status="held", ours=None)
    return links


def link_fixtures(odds, ours, links, clubs):
    pairs = defaultdict(list)
    for m in ours:
        pairs[(m["home"], m["away"])].append(m)
    rows = []
    for f in odds:
        a, b = links.get(str(f["participant1Id"])) or {}, links.get(str(f["participant2Id"])) or {}
        row = {"fixtureId": f["fixtureId"], "league": f.get("group"), "kickoff": f["startTime"],
               "participant1Id": f["participant1Id"], "participant2Id": f["participant2Id"],
               "home_pitchapi": a.get("ours"), "away_pitchapi": b.get("ours"),
               "home_imc": clubs.get(a.get("ours")), "away_imc": clubs.get(b.get("ours")), "pitchapi_match": None}
        if a.get("status") != "linked" or b.get("status") != "linked":
            row["status"] = "held: team not linked"
        else:
            ko = when(f["startTime"])
            hits = [m for m in pairs[(a["ours"], b["ours"])] if abs(when(m["kickoff"]) - ko) <= RESCHEDULE]
            if len(hits) == 1:
                row.update(status="linked", pitchapi_match=hits[0]["id"])
            elif not hits:
                row["status"] = "teams linked, no match in our data"
            else:
                row["status"] = "held: more than one match in the window"
        rows.append(row)
    return rows


def load_pitchapi(folder):
    out = []
    for league in set(LEAGUES.values()):
        for season in (folder / f"{league}-2025-2026", folder / league):
            for path in sorted(season.glob("*.json.gz")):
                doc = json.loads(gzip.decompress(path.read_bytes()))
                for m in doc["matches"].values():
                    if m.get("status") == "finished" and m.get("time_utc"):
                        out.append({"id": m["id"], "league": league, "kickoff": when(m["time_utc"]),
                                    "home": m["home"]["id"], "away": m["away"]["id"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", required=True, help="prices/oddspapi-backfill in the archive checkout")
    ap.add_argument("--pitchapi", required=True, help="data/goalscorer/pitchapi from the golden branch")
    ap.add_argument("--clubs", required=True, help="identity/clubs.json in the archive checkout")
    args = ap.parse_args()
    root = Path(args.backfill)
    with (root / "fixtures" / "football.csv").open(encoding="utf-8") as fh:
        odds = list(csv.DictReader(fh))
    ours = load_pitchapi(Path(args.pitchapi))
    clubs = {(r.get("ids") or {}).get("pitchapi"): cid for cid, r in json.loads(Path(args.clubs).read_text()).items()
             if (r.get("ids") or {}).get("pitchapi")}
    links = link_participants(odds, ours)
    rows = link_fixtures(odds, ours, links, clubs)
    out = root / "map"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "football-teams.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["participantId", "pitchapi_team", "imc", "games", "votes", "runner_up", "status"])
        for pid, l in sorted(links.items(), key=lambda x: x[0]):
            w.writerow([pid, l["ours"] or "", clubs.get(l["ours"], "") if l["ours"] else "", l["games"], l["votes"], l["runner_up"], l["status"]])
    cols = list(rows[0]) if rows else []
    with (out / "football-fixtures.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({"teams": Counter(l["status"] for l in links.values()),
                      "fixtures": Counter(r["status"] for r in rows),
                      "teams_without_imc": sum(1 for l in links.values() if l["status"] == "linked" and l["ours"] not in clubs)}))


if __name__ == "__main__":
    main()
