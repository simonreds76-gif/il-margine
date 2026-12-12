"""Keep only validated identity URLs. Lab resolves missing portraits at display time."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

CACHE = "lab-highlight-portrait-evidence.json"
PLAYER_IMAGE = re.compile(r"/api/img/player/IMP-[0-9]{6}/(?:96|256)\?v=(?:1|[a-f0-9]{12})")


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def enrich(highlights, input_dir: Path, *, now=None):
    output, missing = [], []
    for original in highlights:
        row = dict(original)
        saved = row.get("player_photo_url")
        if not isinstance(saved, str) or not PLAYER_IMAGE.fullmatch(saved):
            row["player_photo_url"] = None
            missing.append(dict(id=row["id"], player=row["player"], reason="resolve_on_site"))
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
