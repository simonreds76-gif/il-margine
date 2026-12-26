"""Attach a saved Il Margine photograph only on an unambiguous club/player match."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from player_name_matching import fold_name_text

CACHE = "lab-highlight-portrait-evidence.json"
CATALOGUE = Path(".local-portraits/src/data")


def key(value):
    return re.sub(r"[^a-z0-9]", "", fold_name_text(value or "").lower())


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def local_photos(root):
    index = defaultdict(set)

    def add(player, clubs, src):
        if not re.fullmatch(r"/players/football/[A-Za-z0-9._-]+", src or ""):
            src = None
        for club in clubs:
            for name in [player.get("name"), *player.get("aliases", [])]:
                if key(club) and key(name):
                    index[key(club), key(name)].add((key(player.get("name")), src))

    for squad in read(root / "football-squad-portraits.json", []):
        for player in squad.get("players", []):
            filename = player.get("file")
            add(player, squad["clubs"], "/players/football/" + filename if filename else None)
    for saved in read(root / "football-player-portraits.json", []):
        add(saved, saved["clubs"], saved.get("src"))
    return index


def enrich(highlights, input_dir: Path, *, catalogue=CATALOGUE, now=None):
    index = local_photos(catalogue)
    output, missing = [], []
    for original in highlights:
        row = dict(original)
        matches = index.get((key(row.get("team")), key(row.get("player"))), set())
        saved = row.get("player_photo_url") or ""
        if not re.fullmatch(r"/players/football/[A-Za-z0-9._-]+", saved):
            row["player_photo_url"] = next(iter(matches))[1] if len(matches) == 1 else None
        if not row.get("player_photo_url"):
            missing.append(dict(id=row["id"], player=row["player"], reason="no_unique_local_portrait"))
        output.append(row)
    coverage = dict(checked_at=(now or datetime.now(timezone.utc)).isoformat(), highlights=len(output),
                    with_photo=len(output)-len(missing), missing=missing, team_requests=0, image_requests=0)
    cache = input_dir / CACHE
    state = read(cache, {"schema": 1, "players": {}})
    state["coverage"] = coverage
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(cache)
    return output, coverage
