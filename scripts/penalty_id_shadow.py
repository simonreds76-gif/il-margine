"""Shadow of the weekly penalty review on club and player IDs (read-only).

Pairs every saved review penalty with the saved PitchAPI match by identity-map club IDs, date, side, minute and
result, then compares the taker by player ID: the review's name resolved at its club on the day, against PitchAPI's
player ID. It only reports what an ID-based review would change; it never writes, publishes or alerts."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import gzip
import json
import os
from pathlib import Path
import sys

from penalty_weekly import LEAGUES, PITCH_OUTCOMES, UK, normalized, same_taker

LEAGUE_NAMES = {"epl": "Premier League", "la-liga": "La Liga", "serie-a": "Serie A", "bundesliga": "Bundesliga",
                "ligue-1": "Ligue 1"}


def review_items(league, row):
    """One item per saved review penalty."""
    out = []
    for item in row.get("event_evidence") or []:
        home, away = item["match"].split(" vs ")
        out.append(dict(league=league, date=item.get("event_date") or row["date"], home=home, away=away,
                        team=item["team"], taker=item["taker"], minute=int(item["minute"]),
                        added=int((item.get("on_pitch_proof") or {}).get("added_time") or 0),
                        result="scored" if item["event_result"] == "scored" else "missed"))
    return out


def ledger_items(fixtures):
    """One item per penalty the hot capture observed, for every fixture it verified (the season record)."""
    out = []
    for f in fixtures.values():
        if f.get("state") != "verified":
            continue
        for side, taker, minute, added, result in f.get("observed_penalties") or []:
            out.append(dict(league=f["league"], date=f["date"], home=f["match"]["home"]["name"],
                            away=f["match"]["away"]["name"], team=f["match"][side]["name"], taker=taker,
                            minute=int(minute), added=int(added or 0),
                            result="scored" if result == "scored" else "missed"))
    return out


def _id(found):
    return found["id"] if found else None


def compare(items, saved, lookup, league_ids, counts=None):
    """{counts, rows}: what an ID-based review finds, penalty by penalty. `counts`: older fixtures the ledger
    keeps only a penalty count for; PitchAPI's penalties there are checked against that count."""
    rows = []

    def club(name, league):
        return _id(lookup(dict(kind="clubs", name=name, league=league_ids.get(league), mode="live")))

    def pitch_club(team_id):
        return _id(lookup(dict(kind="clubs", source_id=team_id, source="pitchapi", mode="live")))

    matches = {}
    for league, saved_list in saved.items():
        for m in saved_list or []:
            if m.get("status") != "finished":
                continue
            day = datetime.fromisoformat(m["time_utc"].replace("Z", "+00:00")).astimezone(UK).date().isoformat()
            home, away = pitch_club(m["home"]["id"]), pitch_club(m["away"]["id"])
            if home and away:
                matches[league, day, home, away] = m

    review = defaultdict(list)
    for item in items:
        home, away, team = (club(item[k], item["league"]) for k in ("home", "away", "team"))
        missing = [item[k] for k, v in (("home", home), ("away", away), ("team", team)) if not v]
        side = "home" if team == home else "away" if team == away else None
        if missing or side is None:
            reason = ("club not in map: " + ", ".join(dict.fromkeys(missing)) if missing
                      else "review club is neither side: " + item["team"])
            rows.append(dict(item, category="unresolved_fixture", reason=reason))
            continue
        review[item["league"], item["date"], home, away].append(dict(item, side=side, club_id=team))

    for key in sorted(set(review) | {k for k, m in matches.items() if _penalties(m)}):
        league, day, home, away = key
        match = matches.get(key)
        if match is None:
            rows.extend(dict(i, category="no_saved_match", reason="no saved PitchAPI match for these clubs on "
                             + day) for i in review[key])
            continue
        names = {p["id"]: p.get("name", "") for p in match.get("players") or []}
        sides = {match["home"]["id"]: "home", match["away"]["id"]: "away"}
        clubs = {"home": home, "away": away}
        shots = [dict(side=sides.get(s.get("team")), minute=s.get("min"), added=s.get("add") or 0,
                      result="scored" if PITCH_OUTCOMES.get(s.get("ev")) == "scored" else "missed",
                      player=s.get("p"), name=names.get(s.get("p"), "")) for s in _penalties(match)]
        left = list(review[key])
        for shot in list(shots):
            same = [i for i in left if (i["side"], i["minute"], i["added"], i["result"])
                    == (shot["side"], shot["minute"], shot["added"], shot["result"])]
            if len(same) == 1:
                left.remove(same[0]); shots.remove(shot)
                rows.append(_taker(same[0], shot, clubs, lookup))
        for item in list(left):
            other = [s for s in shots if (s["minute"], s["added"], s["result"]) == (item["minute"], item["added"], item["result"])]
            if len(other) == 1:
                left.remove(item); shots.remove(other[0])
                rows.append(dict(item, category="wrong_club", reason=f"PitchAPI has this penalty for the {other[0]['side']} side",
                                 pitchapi_name=other[0]["name"]))
        rows.extend(dict(i, category="only_in_review", reason="not in the saved PitchAPI match") for i in left)
        rows.extend(dict(league=league, date=day, side=s["side"], minute=s["minute"], added=s["added"], result=s["result"],
                         pitchapi_name=s["name"], category="only_in_pitchapi", reason="not in the saved review", key=key)
                    for s in shots)
    counted = {}
    for f in counts or []:
        home, away = club(f["home"], f["league"]), club(f["away"], f["league"])
        if home and away:
            counted[f["league"], f["date"], home, away] = f["count"]
    pitch_total = Counter(k for k, m in matches.items() for _ in _penalties(m))
    for row in rows:
        if row["category"] == "only_in_pitchapi" and row.get("key") in counted:
            have, want = pitch_total[row["key"]], counted[row["key"]]
            row["category"] = "count_only_agree" if have == want else "count_only_differs"
            row["reason"] = "" if have == want else f"ledger counted {want}, PitchAPI has {have}"
    for row in rows:
        row.pop("key", None)
    return dict(counts=dict(Counter(r["category"] for r in rows)), rows=rows)


def _penalties(match):
    return [s for s in match.get("shots") or [] if s.get("sit") == "Penalty" and not s.get("own")]


def _taker(item, shot, clubs, lookup):
    by_name = _id(lookup(dict(kind="players", name=item["taker"], club=clubs[item["side"]], date=item["date"], mode="live")))
    by_id = _id(lookup(dict(kind="players", source_id=shot["player"], source="pitchapi", mode="live"))) if shot["player"] else None
    row = dict(item, pitchapi_name=shot["name"], review_id=by_name, pitchapi_id=by_id)
    names_agree = normalized(item["taker"]) == normalized(shot["name"])
    if not by_name or not by_id:
        reasons = [r for r, ok in (("review taker not in map", by_name), ("PitchAPI player not in map", by_id)) if not ok]
        return dict(row, category="unresolved", reason="; ".join(reasons))
    if by_name != by_id:
        return dict(row, category="ids_differ_names_agree" if names_agree else "changed_taker",
                    reason="review and PitchAPI resolve to different players")
    return dict(row, taker_id=by_id, category="ids_agree" if names_agree else "ids_agree_names_differ", reason="")


def summary(report):
    order = ["ids_agree", "ids_agree_names_differ", "changed_taker", "ids_differ_names_agree", "wrong_club",
             "unresolved", "unresolved_fixture", "no_saved_match", "only_in_review", "only_in_pitchapi",
             "count_only_differs", "count_only_agree"]
    lines = ["### Penalty review shadow on IDs (read-only)", ""]
    lines += [f"- {k}: {report['counts'].get(k, 0)}" for k in order]
    for k in order[2:-1]:
        rows = [r for r in report["rows"] if r["category"] == k]
        if rows:
            lines += ["", f"**{k}**"]
            lines += [f"- {r['league']} {r['date']} {r.get('home', '')} v {r.get('away', '')} {r.get('side', '')} "
                      f"{r['minute']}{'+' + str(r['added']) if r.get('added') else ''} {r['result']}: "
                      f"review '{r.get('taker', '')}', PitchAPI '{r.get('pitchapi_name', '')}'. {r['reason']}" for r in rows[:60]]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days-back", type=int, default=None, help="default: from the capture ledger's first day")
    parser.add_argument("--out", default="tmp/penalty-id-shadow.json")
    args = parser.parse_args()
    root = Path.cwd()
    sys.path.append(str(root / "scripts"))              # the golden checkout: identity map reader
    from identity_map import IdentityMap
    from penalty_weekly import saved_matches
    identity = IdentityMap.load(root / "data/identity/map.json.gz")
    league_ids = {}
    for key, row in identity.data["leagues"].items():
        for league, name in LEAGUE_NAMES.items():
            if row.get("name") == name:
                league_ids[league] = key
    folder = root / "data/goalscorer"
    ledger = json.loads((folder / "penalty-hot-capture-state.json").read_bytes())["fixtures"]
    since = (min(f["date"] for f in ledger.values()) if args.days_back is None
             else (datetime.now(UK).date() - timedelta(days=args.days_back)).isoformat())
    # The season record is the capture ledger; the saved review queue holds only the last few days and adds
    # anything the ledger does not have yet.
    items = [i for i in ledger_items(ledger) if i["date"] >= since]
    seen = {(i["league"], i["date"], normalized(i["team"]), i["minute"], i["added"], i["result"]) for i in items}
    for league in LEAGUES:
        path = folder / ((league + "-" if league != "serie-a" else "") + "penalty-duty-live-review.json")
        for row in json.loads(path.read_text(encoding="utf-8-sig"))["rows"]:
            items.extend(i for i in review_items(league, row) if i["date"] >= since and
                         (i["league"], i["date"], normalized(i["team"]), i["minute"], i["added"], i["result"]) not in seen)
    saved = {league: [m for m in matches if (m.get("time_utc") or "")[:10] >= since]
             for league, matches in saved_matches(folder / "pitchapi").items()}
    counts = [dict(league=f["league"], date=f["date"], home=f["match"]["home"]["name"], away=f["match"]["away"]["name"],
                   count=int(f.get("penalty_count") or 0)) for f in ledger.values()
              if f.get("state") == "verified" and "observed_penalties" not in f and f["date"] >= since]
    report = compare(items, saved, identity.lookup, league_ids, counts)
    report.update(since=since, review_penalties=len(items))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    text = summary(report)
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(text, file=out)


if __name__ == "__main__":
    main()
