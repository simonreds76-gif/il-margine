"""The saved PitchAPI matches of a league season, one small file per calendar month.

Until 8 Dec 2026 a season was one file, <folder>/<league>.json.gz (this season) or
<folder>/<league>-2025-2026.json.gz, rewritten whole by every export. A season is now a folder with the same
name without the ending, holding one <YYYY-MM>.json.gz per month, so a newly played match rewrites only its
own month.

Every reader goes through read(): it takes the path of the old single file and returns the season in the old
shape. An old single file is still read where one is present; a month file wins for a match held in both.

The same file is kept on the main branch (the export writes with it) and on the golden branch (the models
read with it). Keep the two copies identical.
"""
import gzip
import json
import re
from pathlib import Path

ENDING = ".json.gz"
UNDATED = "undated"


def folder_of(path):
    """The folder of month files that stands for the single file at this path."""
    path = Path(path)
    return path.with_name(path.name[:-len(ENDING)] if path.name.endswith(ENDING) else path.name)


def month_of(match):
    """The calendar month a match is filed under, from its date (its kick-off time when it has no date)."""
    for key in ("date", "time_utc"):
        text = str((match or {}).get(key) or "")[:7]
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return text
    return UNDATED


def month_files(path):
    folder = folder_of(path)
    return sorted(folder.glob("*" + ENDING)) if folder.is_dir() else []


def exists(path):
    """True when the season is saved in either form."""
    return Path(path).is_file() or bool(month_files(path))


def _load(path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def read(path):
    """The whole season in the shape of the old single file ({"league", "season", "matches": {id: match}, ...}),
    with the matches in id order as the single file had them. {} when nothing is saved."""
    parts = ([_load(path)] if Path(path).is_file() else []) + [_load(file) for file in month_files(path)]
    if not parts:
        return {}
    season, matches = {}, {}
    for part in parts:
        season.update({key: value for key, value in part.items() if key not in ("matches", "month")})
        matches.update(part.get("matches") or {})
    season["exported_at"] = max((str(part.get("exported_at") or "") for part in parts), default="") or None
    season["matches"] = dict(sorted(matches.items()))
    return season


def write(path, header, matches, months=None):
    """Write the season's month files from all its matches: every month, or only the months named.
    A named month left with no match loses its file. Returns the files written."""
    folder = folder_of(path)
    by_month = {}
    for identity, match in matches.items():
        by_month.setdefault(month_of(match), {})[identity] = match
    written = []
    for month in sorted(by_month if months is None else months):
        file = folder / (month + ENDING)
        if month not in by_month:
            file.unlink(missing_ok=True)
            continue
        folder.mkdir(parents=True, exist_ok=True)
        value = dict({key: item for key, item in header.items() if key != "matches"}, month=month, matches=by_month[month])
        data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        with open(file, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
            handle.write(data)
        written.append(file)
    return written
