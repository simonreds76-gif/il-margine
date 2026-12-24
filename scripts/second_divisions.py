"""Serie B, Segunda, 2. Bundesliga and Ligue 2 for Club returns: results and odds since 2012/13.

One source (season files, one per league) holds both the result and the odds recorded before the match.
Finished seasons sit in one fixed file per league; only the running season is written again, so a weekly
update is small. A published result or odd never changes: a different one stops the job for a person to look at.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONFIG = Path(__file__).resolve().parent / "config/second-divisions.json"
URL = "https://football-data.co.uk/mmz4281/{season}/{code}.csv"
MANIFEST = "src/data/second-divisions.json"
FOLDER = "public/football-atlas/leagues"
FIRST = 2012
# The source's Pinnacle odds stopped moving on 23 July 2025. Numbers are the site's own odds types.
PINNACLE_UNTIL = "2025-07-23"
ODDS = [("PSC", 1), ("PS", 6), ("B365C", 4), ("B365", 5)]
SETTLE_DAYS = 2     # a match is taken once it is two days old


def season_start(day):
    return day.year if day.month >= 7 else day.year - 1


def label(start):
    return f"{start}-{start + 1}"


def download(start, code, opener=urllib.request.urlopen):
    url = URL.format(season=f"{start % 100:02d}{(start + 1) % 100:02d}", code=code)
    for attempt in range(3):
        try:
            with opener(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as reply:
                return reply.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None     # the new season's file is not there yet
            if attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(5 * (attempt + 1))


def odds_of(row, date):
    for prefix, kind in ODDS:
        if prefix.startswith("PS") and date >= PINNACLE_UNTIL:
            continue
        try:
            values = [float(row[prefix + side]) for side in "HDA"]
        except (KeyError, TypeError, ValueError):
            continue
        if all(math.isfinite(v) and 1 < v <= 1000 for v in values) and .98 <= sum(1 / v for v in values) <= 1.30:
            return [*values, kind]
    return [None, None, None, None]


def parse(content, league, start, before, config):
    """[[date, home, away, goals, goals, odds x3, odds type]], oldest first. Unknown clubs and impossible rows stop the job."""
    setup = config["leagues"][league]
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252")
    rows, seen = [], set()
    skipped = {rule["club"] for rule in config.get("notPlayed", {}).get(league, []) if rule["season"] == label(start)}
    for row in csv.DictReader(io.StringIO(text)):
        if not row.get("HomeTeam") and not row.get("AwayTeam"):
            continue
        if row["Div"] != setup["code"]:
            raise ValueError(f"{league}: wrong division {row['Div']}")
        date = datetime.strptime(row["Date"], "%d/%m/%Y" if len(row["Date"]) == 10 else "%d/%m/%y").date()
        if season_start(date) != start and not (start == 2019 and date.isoformat() <= "2020-08-31"):
            raise ValueError(f"{league}: {date} is not in {label(start)}")
        if date.isoformat() > before:
            continue
        unknown = [row[k] for k in ("HomeTeam", "AwayTeam") if row[k] not in setup["clubs"]]
        if unknown:
            raise ValueError(f"{league}: no site name for {unknown[0]}. Add it to second-divisions.json")
        home, away = setup["clubs"][row["HomeTeam"]], setup["clubs"][row["AwayTeam"]]
        if not (row.get("FTHG") or "").strip():
            print(f"{league}: {date} {home} v {away} has no result, left out")
            continue
        hg, ag = int(row["FTHG"]), int(row["FTAG"])
        if row["FTR"] != ("H" if hg > ag else "A" if ag > hg else "D"):
            raise ValueError(f"{league}: {date} {home} v {away} result and score disagree")
        for fix in config.get("corrections", {}).get(league, []):
            if (fix["date"], fix["home"], fix["away"]) == (date.isoformat(), home, away):
                hg, ag = fix["score"]
        if home == away or (home, away) in seen:
            raise ValueError(f"{league}: {date} {home} v {away} is listed twice")
        seen.add((home, away))
        odds = odds_of(row, date.isoformat())
        if odds[0] is None and skipped & {home, away}:
            continue
        rows.append([date.isoformat(), home, away, hg, ag, *odds])
    return sorted(rows, key=lambda r: (r[0], r[1]))


def keep_published(old, new, league):
    """Published matches stay as they are; the new file may only add matches, and odds where there were none."""
    fresh = {(r[1], r[2]): r for r in new}
    for row in old:
        found = fresh.get((row[1], row[2]))
        if found is None:
            raise ValueError(f"{league}: {row[0]} {row[1]} v {row[2]} has gone from the source")
        if found[3:5] != row[3:5]:
            raise ValueError(f"{league}: {row[0]} {row[1]} v {row[2]} changed from {row[3]}-{row[4]} to {found[3]}-{found[4]}")
        fresh[row[1], row[2]] = row if row[5] is not None else [*row[:5], *found[5:]]
    return sorted(fresh.values(), key=lambda r: (r[0], r[1]))


def pack(seasons, crests):
    teams = sorted({name for rows in seasons.values() for row in rows for name in row[1:3]})
    place = {name: i for i, name in enumerate(teams)}
    return {"teams": teams, "crests": {t: crests[t] for t in teams if t in crests},
            "seasons": {s: [[r[0], place[r[1]], place[r[2]], *r[3:]] for r in rows] for s, rows in sorted(seasons.items())}}


def unpack(payload):
    names = payload["teams"]
    return {s: [[r[0], names[r[1]], names[r[2]], *r[3:]] for r in rows] for s, rows in payload["seasons"].items()}


def write(root, name, payload):
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    path = Path(root) / FOLDER / f"{name}-{hashlib.sha256(raw).hexdigest()[:12]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return "/" + path.relative_to(Path(root) / "public").as_posix()


def refresh(root, now, fetch=download, config=None):
    root, config = Path(root), config or json.loads(CONFIG.read_text(encoding="utf-8"))
    held = json.loads((root / MANIFEST).read_text(encoding="utf-8")) if (root / MANIFEST).exists() else {"leagues": {}}
    running, before = season_start(now.date()), (now - timedelta(days=SETTLE_DAYS)).date().isoformat()
    crests = config["crests"]
    result = {}
    for league, setup in config["leagues"].items():
        old = held["leagues"].get(league)
        read = lambda url: unpack(json.loads((root / "public" / url.lstrip("/")).read_text(encoding="utf-8")))
        published = {**read(old["history"]), **read(old["current"])} if old else {}
        history = {s: rows for s, rows in published.items() if s != label(running)}
        if not old:
            for start in range(FIRST, running):
                history[label(start)] = parse(fetch(start, setup["code"]), league, start, before, config)
        content = fetch(running, setup["code"])
        new = parse(content, league, running, before, config) if content else []
        current = {label(running): keep_published(published.get(label(running), []), new, league) if content else published.get(label(running), [])}
        if not current[label(running)]:
            current = {}        # summer: nothing played yet, last season stays the latest
        history_file = old["history"] if old and set(read(old["history"])) == set(history) else write(root, league, pack(history, crests))
        rows = [r for s in {**history, **current}.values() for r in s]
        result[league] = {"name": setup["name"], "history": history_file, "current": write(root, f"{league}-current", pack(current, crests)),
                          "matches": len(rows), "priced": sum(r[5] is not None for r in rows), "through": max(r[0] for r in rows)}
    manifest = {"schema": 1, "leagues": result}
    changed = result != held["leagues"]
    if changed:
        # Open browser tabs may still ask for the previous files.
        keep = {Path(v[k]).name for m in (held["leagues"], result) for v in m.values() for k in ("history", "current")}
        for path in (root / FOLDER).glob("*.json"):
            if path.name not in keep:
                path.unlink()
        (root / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return manifest, changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True, help="checkout of the site branch")
    done, moved = refresh(parser.parse_args().checkout, datetime.now(timezone.utc))
    for key, value in done["leagues"].items():
        print(f"{value['name']}: {value['matches']} matches, {value['priced']} with odds, through {value['through']}")
    print("Updated" if moved else "Nothing new")
