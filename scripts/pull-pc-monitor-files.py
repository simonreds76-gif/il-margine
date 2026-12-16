#!/usr/bin/env python3
"""Take the PC's copy of monitor files that only the PC can build correctly.

The PC uploads its private tennis evidence snapshot (scripts/tennis-evidence-snapshot.py)
with the files listed in data/tennis-props/monitor-file-manifest.json. Some of those
files are built from data that lives only on the PC (for example the derivatives
evidence report, which reads the PC's scored spread file). A hosted rebuild of them
would count an older file, so the weekly job takes the PC's copy instead.

Exit 0: every requested file was written. Exit 2: nothing was written (missing file,
hash mismatch, no snapshot or no connection); the caller then builds its own copy.
Never prints keys.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_TABLE = "goalscorer_live_snapshot"
SNAPSHOT_KEY = "tennis_evidence_v1"
OLD_AFTER_DAYS = 8


def fetch_snapshot(paths: list[str]) -> dict[str, Any] | None:
    base = (os.environ.get("NEXT_PUBLIC_SUPABASE_URL") or os.environ.get("SUPABASE_URL") or "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY") or ""
    if not base or not key:
        raise RuntimeError("Supabase connection settings are missing")
    columns = ["generated_at:payload->>generated_at"]
    for index, path in enumerate(paths):
        columns.append(f'f{index}:payload->files->"{path}"')
    query = urllib.parse.urlencode({"select": ",".join(columns), "snapshot_key": f"eq.{SNAPSHOT_KEY}"})
    request = urllib.request.Request(
        f"{base}/rest/v1/{SNAPSHOT_TABLE}?{query}",
        headers={"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        rows = json.loads(response.read().decode("utf-8"))
    if not rows:
        return None
    row = rows[0]
    files = {path: row.get(f"f{index}") for index, path in enumerate(paths) if row.get(f"f{index}")}
    return {"generated_at": row.get("generated_at"), "files": files}


def _hash_matches(entry: dict[str, Any]) -> bool:
    text = entry.get("content")
    if not isinstance(text, str):
        return False
    raw = text.encode("utf-8")
    expected = str(entry.get("sha256") or "")
    return expected in {hashlib.sha256(raw).hexdigest(), hashlib.sha256(b"\xef\xbb\xbf" + raw).hexdigest()}


def pull(
    paths: list[str],
    fetch: Callable[[], dict[str, Any] | None],
    *,
    root: Path = ROOT,
    now: datetime | None = None,
) -> tuple[bool, list[str]]:
    now = now or datetime.now(timezone.utc)
    lines: list[str] = []
    try:
        snapshot = fetch()
    except Exception as exc:  # network, credentials or response shape
        return False, [f"PC monitor files: could not read the PC snapshot ({type(exc).__name__})."]
    if not snapshot:
        return False, ["PC monitor files: no PC snapshot found."]
    files = snapshot.get("files") or {}
    ready: dict[Path, str] = {}
    for relative in paths:
        target = (root / relative).resolve()
        if not target.is_relative_to(root.resolve()):
            return False, [f"PC monitor files: refused path outside the repo: {relative}"]
        entry = files.get(relative)
        if not isinstance(entry, dict):
            return False, [f"PC monitor files: {relative} is not in the PC snapshot."]
        if not _hash_matches(entry):
            return False, [f"PC monitor files: {relative} does not match its saved hash."]
        ready[target] = entry["content"]
    for target, text in ready.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="")
    generated = str(snapshot.get("generated_at") or "")
    lines.append(f"PC monitor files: took {len(ready)} file(s) from the PC snapshot built {generated or 'at an unknown time'}.")
    try:
        built = datetime.fromisoformat(generated.replace("Z", "+00:00"))
        age_days = (now - built).total_seconds() / 86400
        if age_days > OLD_AFTER_DAYS:
            lines.append(
                f"::warning::The PC snapshot is {age_days:.0f} days old. The PC skips uploads when nothing changed, "
                "so this can be normal off-season; check the PC's daily run if it keeps growing."
            )
    except ValueError:
        lines.append("::warning::The PC snapshot has no readable build time.")
    return True, lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--path", action="append", required=True, help="Repo-relative file to take from the PC snapshot")
    args = parser.parse_args()
    ok, lines = pull(args.path, lambda: fetch_snapshot(args.path))
    for line in lines:
        print(line, flush=True)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
