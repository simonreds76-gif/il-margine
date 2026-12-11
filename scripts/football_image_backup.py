"""Keep our own copy of the club badges, league logos and eligible squad photos.

Ids come from the master list (registry/) and the private match archive copy. Images come from the football
feed's public image service, whose address is kept in private storage. Each image is fetched once; a missing one
is asked for again after a week.
Use: to identify players and clubs on our cards, pages and admin only. Prints totals only.
"""
import argparse
import base64
import gzip
import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from football_squad_registry import TOP_FIVE, league_country, text

ARCHIVE = Path("match-evidence-v1")  # as laid out by match_archive_backup.py
KINDS = ("league", "team", "player")
TYPES = {"image/png": "png", "image/webp": "webp", "image/jpeg": "jpg", "image/svg+xml": "svg"}
RECHECK_MISSING = timedelta(days=7)


def decoded(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    raw = gzip.decompress(base64.b64decode(doc["body"], validate=True))
    if hashlib.sha256(raw).hexdigest() != doc.get("sha256"):
        raise ValueError("checksum")
    return json.loads(raw)


def eligible_players(registry, state):
    """Use current league listings and actual squad files, including the listed World Cup teams."""
    players = {}
    top = [league["id"] for league in state.get("leagues", [])
           if not league.get("is_women") and (league_country(league), text(league.get("name"))) in TOP_FIVE]
    teams = {c["id"] for league in top for c in state.get("teams", {}).get(str(league), {}).get("clubs", [])}
    for folder, ids in (("squads", teams), ("worldcup", state.get("worldcup", {}).get("ids", []))):
        for team in ids:
            if type(team) is not int or team <= 0:
                continue
            roster = registry / folder / f"{team}.json"
            if roster.is_file():
                for row in json.loads(roster.read_bytes()):
                    pid = row.get("id")
                    if type(pid) is int and pid > 0:
                        players[pid] = row.get("name") or ""
    return players


def ids_from_archive(root):
    from football_image_takedowns import archive_blocks

    blocks = archive_blocks(Path(root))
    found = {kind: {} for kind in KINDS}
    base = Path(root) / ARCHIVE
    for path in sorted((base / "fixtures").glob("*/current.json")):
        try:
            fixture = json.loads(path.read_text(encoding="utf-8")).get("fixture") or {}
        except ValueError:
            continue
        for key, kind in (("league_id", "league"), ("home_team_id", "team"), ("away_team_id", "team")):
            if type(fixture.get(key)) is int and fixture[key] > 0:
                found[kind].setdefault(fixture[key], "")
    for path in sorted((base / "bodies").glob("*/*.json")):
        try:
            doc = decoded(path)
        except (ValueError, KeyError, OSError):
            continue
        for side in ((doc.get("lineups") or {}).values() if isinstance(doc.get("lineups"), dict) else ()):
            if type(side.get("team_id")) is int:
                found["team"].setdefault(side["team_id"], "")
        for row in doc.get("player_stats") or []:
            if type(row.get("team_id")) is int:
                found["team"].setdefault(row["team_id"], "")
    registry = Path(root) / "registry"
    state = read_json(registry / "state.json", {})
    found["player"] = eligible_players(registry, state)
    for ident, entry in read_json(registry / "teams.json", {}).items():
        if str(ident).isdigit():
            found["team"][int(ident)] = found["team"].get(int(ident)) or (entry or {}).get("name") or ""
    for league in state.get("leagues") or []:
        if type(league.get("id")) is int and league["id"] > 0:
            found["league"][league["id"]] = league.get("name") or ""
    for kind, table in (("league","leagues"),("team","clubs"),("player","players")):
        path = Path(root)/"identity"/(table+".json")
        if path.exists():
            for key, record in json.loads(path.read_bytes()).items():
                if key in blocks or record.get("image",{}).get("blocked"):
                    found[kind].pop(record["ids"].get("feed"),None)
    return found


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def url_for(base, kind, ident):
    # Players: the face cut-out where one exists; the service falls back to the plain photo by itself.
    return f"{base}{kind}/{ident}/" + ("?sor=true" if kind == "player" else "")


def save_images(ids, fetch, out, now, pause=0.25, max_requests=3000, base=""):
    folder = Path(out) / "images"
    index_path = folder / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    report = dict(requested=0, saved=0, missing=0, kept=0, failed=0, stopped=None)
    stamp = datetime.fromisoformat(now.replace("Z", "+00:00"))
    for kind in KINDS:
        known = index.setdefault(kind, {})
        for ident in sorted(ids.get(kind, {})):
            entry = known.get(str(ident)) or {}
            if entry.get("file") and (folder / kind / entry["file"]).exists():
                report["kept"] += 1
                continue
            checked = entry.get("missing_checked")
            if checked and stamp - datetime.fromisoformat(checked.replace("Z", "+00:00")) < RECHECK_MISSING:
                report["kept"] += 1
                continue
            if report["requested"] >= max_requests:
                report["stopped"] = "request limit"
                break
            report["requested"] += 1
            try:
                status, headers, data = fetch(url_for(base, kind, ident))
            except requests.RequestException:
                status, headers, data = 0, {}, b""
            kind_of = str(headers.get("Content-Type", "")).split(";")[0].strip().lower()
            name = ids[kind].get(ident) or entry.get("name") or ""
            if status == 200 and headers.get("X-Image-Missing") == "1":
                known[str(ident)] = dict(name=name, missing_checked=now)
                report["missing"] += 1
            elif status == 200 and kind_of in TYPES and len(data) > 100:
                file = f"{ident}.{TYPES[kind_of]}"
                (folder / kind).mkdir(parents=True, exist_ok=True)
                (folder / kind / file).write_bytes(data)
                known[str(ident)] = dict(name=name, file=file, sha256=hashlib.sha256(data).hexdigest(), saved=now)
                report["saved"] += 1
            else:
                report["failed"] += 1
            if pause:
                time.sleep(pause)
        if report["stopped"]:
            break
    folder.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    return report


def http_fetch():
    session = requests.Session()
    session.headers.update({"User-Agent": "IlMargine-images/1.0"})

    def fetch(url):
        reply = session.get(url, timeout=20)
        return reply.status_code, reply.headers, reply.content
    return fetch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="the private match archive copy")
    parser.add_argument("--max-requests", type=int, default=3000)
    args = parser.parse_args()
    from football_squad_registry import private_api
    _, origin = private_api()
    ids = ids_from_archive(args.archive)
    if not any(ids.values()):
        raise SystemExit("No ids found in the archive copy: check its folder layout")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = save_images(ids, http_fetch(), args.archive, now, max_requests=args.max_requests, base=origin + "/img/")
    report.update({f"{kind}_ids": len(ids[kind]) for kind in KINDS})
    print(json.dumps(report))
    if report["requested"] and report["failed"] > report["requested"] // 2:
        raise SystemExit("More than half the image requests failed")


if __name__ == "__main__":
    main()
