"""Check the World Cup penalty research file: 48 teams, clean text, and the orders we settled.

The pages are checked in scripts/tests/world-cup-pages.test.cjs.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "goalscorer" / "world-cup-2026-penalty-takers.json"

EXPECTED_AUDITED_HIERARCHY = {
    "Australia": ("Ajdin Hrustic", "Mohamed Toure"),
    "Brazil": ("Neymar", "Raphinha"),
    "Cabo Verde": ("Ryan Mendes", "Jovane Cabral"),
    "Curacao": ("Leandro Bacuna", "Juninho Bacuna"),
    "IR Iran": ("Mehdi Taremi", "Alireza Jahanbakhsh"),
    "Korea Republic": ("Son Heung-min", "Hwang Hee-chan"),
    "Spain": ("Mikel Oyarzabal", "Lamine Yamal"),
    "Switzerland": ("Granit Xhaka", "Breel Embolo"),
    "Uruguay": ("Federico Valverde", "Rodrigo Bentancur"),
}

MOJIBAKE_MARKERS = ("Ã", "Â", "Ä", "�", "â€")


def fail(message: str) -> None:
    print(f"[wc-penalties] FAIL: {message}", file=sys.stderr)
    raise SystemExit(1)


def read_text(path: Path) -> str:
    if not path.exists():
        fail(f"missing required file: {path.relative_to(ROOT)}")
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        fail(f"{path.relative_to(ROOT)} has a UTF-8 BOM")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        fail(f"{path.relative_to(ROOT)} is not valid UTF-8: {exc}")


def parse_iso_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        fail(f"{label} is not ISO YYYY-MM-DD: {value!r}")


def as_team_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    teams = data.get("teams")
    if not isinstance(teams, list):
        fail("JSON field teams must be a list")

    names: list[str] = []
    result: dict[str, dict[str, Any]] = {}
    for row in teams:
        if not isinstance(row, dict):
            fail("team rows must be objects")
        name = row.get("team")
        if not isinstance(name, str) or not name:
            fail("each team row needs a team name")
        names.append(name)
        result[name] = row

    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        fail(f"duplicate teams in JSON: {', '.join(duplicates)}")
    return result


def check_no_mojibake(label: str, text: str) -> None:
    marker = next((item for item in MOJIBAKE_MARKERS if item in text), None)
    if marker:
        fail(f"{label} contains likely mojibake marker {marker!r}")


def check_json_data() -> dict[str, dict[str, Any]]:
    text = read_text(DATA_PATH)
    check_no_mojibake(DATA_PATH.relative_to(ROOT).as_posix(), text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        fail(f"World Cup penalty JSON is invalid: {exc}")

    if data.get("qualified_count") != 48:
        fail(f"qualified_count must be 48, got {data.get('qualified_count')!r}")
    if data.get("playoff_count") != 0:
        fail(f"playoff_count must be 0 after the final field, got {data.get('playoff_count')!r}")

    teams = as_team_map(data)
    if len(teams) != 48:
        fail(f"expected 48 team rows, got {len(teams)}")

    last_verified = parse_iso_date(str(data.get("last_verified", "")), "last_verified")
    latest_squad_date = last_verified
    for team in teams.values():
        squad_verified_at = team.get("squad_verified_at")
        if squad_verified_at:
            latest_squad_date = max(latest_squad_date, parse_iso_date(str(squad_verified_at), f"{team['team']}.squad_verified_at"))
    if last_verified < latest_squad_date:
        fail(f"last_verified {last_verified} is older than latest squad audit {latest_squad_date}")

    for team_name, (expected_primary, expected_secondary) in EXPECTED_AUDITED_HIERARCHY.items():
        row = teams.get(team_name)
        if not row:
            fail(f"audited team missing from JSON: {team_name}")
        actual = (row.get("likely_primary"), row.get("likely_secondary"))
        expected = (expected_primary, expected_secondary)
        if actual != expected:
            fail(f"{team_name} hierarchy regressed: expected {expected}, got {actual}")
        if not row.get("last_evidence"):
            fail(f"{team_name} is missing last_evidence")
        if not row.get("evidence_log"):
            fail(f"{team_name} is missing evidence_log")

    return teams


def main() -> None:
    check_json_data()
    print("[wc-penalties] OK: World Cup penalty research file passed.")


if __name__ == "__main__":
    main()
