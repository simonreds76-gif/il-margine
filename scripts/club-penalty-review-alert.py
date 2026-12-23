#!/usr/bin/env python3
"""Send one private Telegram alert for newly created club penalty review tickets."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import unicodedata
import urllib.request
from pathlib import Path
from typing import Iterable
from penalty_alert_reviews import is_closed, load_reviews


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REVIEW_URL = "https://ilmargine.bet/admin/penalties"
DEFAULT_ALERT_STATE = Path("data/goalscorer/club-penalty-alert-state.json")
REVIEW_FILES = (
    Path("data/goalscorer/penalty-duty-review.json"),
    Path("data/goalscorer/epl-penalty-duty-review.json"),
    Path("data/goalscorer/la-liga-penalty-duty-review.json"),
    Path("data/goalscorer/bundesliga-penalty-duty-review.json"),
    Path("data/goalscorer/ligue-1-penalty-duty-review.json"),
    Path("data/goalscorer/penalty-duty-live-review.json"),
    Path("data/goalscorer/epl-penalty-duty-live-review.json"),
    Path("data/goalscorer/la-liga-penalty-duty-live-review.json"),
    Path("data/goalscorer/bundesliga-penalty-duty-live-review.json"),
    Path("data/goalscorer/ligue-1-penalty-duty-live-review.json"),
    Path("data/goalscorer/club-penalty-roster-audit.json"),
)
ACTIONABLE_PRIORITIES = {"high", "medium"}
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
HIERARCHY_FILES = {
    "serie-a": Path("data/goalscorer/serie-a-penalty-takers.json"),
    "epl": Path("data/goalscorer/epl-penalty-takers.json"),
    "la-liga": Path("data/goalscorer/la-liga-penalty-takers.json"),
    "bundesliga": Path("data/goalscorer/bundesliga-penalty-takers.json"),
    "ligue-1": Path("data/goalscorer/ligue-1-penalty-takers.json"),
}
HELD_SOURCE = "published_report_held"
PRIORITY_HIERARCHY_STATUSES = {"conditional", "disputed"}


def normalise(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "", ascii_text)


def row_identity(row: dict) -> str:
    return "|".join(
        [
            str(row.get("date") or "").strip().lower(),
            str(row.get("league") or "").strip().lower(),
            normalise(row.get("team")),
            normalise(row.get("opponent")),
            normalise(row.get("actual_taker")),
        ]
    )

def team_identity(row: dict) -> str:
    return f"{str(row.get('league') or '').strip().lower()}|{normalise(row.get('team'))}"


def priority_hierarchy_teams() -> dict[str, str]:
    teams: dict[str, str] = {}
    for league, relative in HIERARCHY_FILES.items():
        path = ROOT / relative
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        for team, entry in payload.items():
            if str(team).startswith("_") or not isinstance(entry, dict):
                continue
            status = str(entry.get("hierarchy_status") or "unknown").strip().lower()
            if status in PRIORITY_HIERARCHY_STATUSES:
                teams[f"{league}|{normalise(team)}"] = status
    return teams


def payload_rows(raw: bytes | str) -> list[dict]:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return []
    rows = payload.get("rows", []) if isinstance(payload, dict) else []
    return [row for row in rows if isinstance(row, dict)]


def current_rows(paths: Iterable[Path]) -> list[dict]:
    rows: list[dict] = []
    for relative in paths:
        path = ROOT / relative
        if path.exists():
            rows.extend(payload_rows(path.read_bytes()))
    if paths is REVIEW_FILES:
        rows.extend(load_held_rows(ROOT, datetime.now(timezone.utc)))
    return rows


def teams_match(left: object, right: object) -> bool:
    a, b = normalise(left), normalise(right)
    return bool(a and b) and (a in b or b in a)


def published_but_held_rows(articles: list[dict], fixtures: dict, now: datetime) -> list[dict]:
    """Penalties already on the site whose match is held because the lineup proof is incomplete.

    The same ticket is queued in Admin by src/lib/penalty-review-tickets.ts.
    """
    held = [f for f in fixtures.values() if f.get("state") != "verified" and not f.get("duplicate_of")]
    rows = []
    for a in articles:
        published = datetime.fromisoformat(str(a["publishedAt"]).replace("Z", "+00:00"))
        match_day = datetime.fromisoformat(a["date"]).replace(tzinfo=timezone.utc)
        if now - published < timedelta(hours=6) or now - match_day > timedelta(days=21):
            continue
        if not any(f["date"] == a["date"] and f["league"] == a["league"]
                   and (teams_match(f["match"]["home"]["name"], a["home"]) or teams_match(f["match"]["away"]["name"], a["away"]))
                   for f in held):
            continue
        rows.append({
            "row_id": "news|" + a["slug"], "review_source": HELD_SOURCE, "published_at": a["publishedAt"],
            "club_id": a["league"] + "|" + normalise(a["clubUrl"].rsplit("/", 1)[-1]),
            "date": a["date"], "league": a["league"], "team": a["club"], "opponent": a["opponent"],
            "actual_taker": a["player"], "event_result": a["outcome"], "minute": a["minute"],
            "review_priority": "medium", "review_type": "check_who_was_on_the_pitch",
        })
    return rows


def load_held_rows(root: Path, now: datetime) -> list[dict]:
    try:
        articles = json.loads((root / "data/penalty-news/articles.json").read_text(encoding="utf-8"))["articles"]
        fixtures = json.loads((root / "data/goalscorer/penalty-hot-capture-state.json").read_text(encoding="utf-8"))["fixtures"]
        return published_but_held_rows(articles, fixtures, now)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"::warning::Held penalty reports were not checked: {type(exc).__name__}")
        return []


def order_saved_since(row: dict, reviews: dict) -> bool:
    saved = (reviews.get("clubs") or {}).get(row.get("club_id"), {}).get("at", "")
    parse = lambda value: datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return bool(saved) and parse(saved) >= parse(row["published_at"])


def previous_rows(paths: Iterable[Path], base_ref: str) -> list[dict]:
    rows: list[dict] = []
    for relative in paths:
        result = subprocess.run(
            ["git", "show", f"{base_ref}:{relative.as_posix()}"],
            cwd=ROOT,
            check=False,
            capture_output=True,
        )
        if result.returncode == 0:
            rows.extend(payload_rows(result.stdout))
    return rows


def dedupe_rows(rows: Iterable[dict]) -> dict[str, dict]:
    deduped: dict[str, dict] = {}
    for row in rows:
        identity = row_identity(row)
        if identity.replace("|", ""):
            existing = deduped.get(identity)
            if existing is None or PRIORITY_ORDER.get(str(row.get("review_priority") or "low").lower(), 9) < PRIORITY_ORDER.get(str(existing.get("review_priority") or "low").lower(), 9):
                deduped[identity] = row
    return deduped


def load_alert_state(path: Path) -> dict:
    if not path.exists():
        return {"schema_version": 1, "updated_at": None, "items": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "updated_at": None, "items": {}}
    items = payload.get("items", {}) if isinstance(payload, dict) else {}
    if not isinstance(items, dict):
        items = {}
    return {"schema_version": 1, "updated_at": payload.get("updated_at"), "items": items}


def write_alert_state(path: Path, state: dict, rows: Iterable[dict]) -> None:
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    items = dict(state.get("items") or {})
    for row in rows:
        identity = row_identity(row)
        items[identity] = {
            "alerted_at": now,
            "date": str(row.get("date") or ""),
            "league": str(row.get("league") or ""),
            "team": str(row.get("team") or ""),
            "opponent": str(row.get("opponent") or ""),
            "actual_taker": str(row.get("actual_taker") or ""),
        }
    payload = {"schema_version": 1, "updated_at": now, "items": items}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def has_reliable_pitch_context(row: dict) -> bool:
    """The taker's status, and the status of every slot ranked above the taker.

    A slot below the taker cannot change the review: the classifier reads only
    the taker and the slots above. Requiring it held fixtures forever when an
    unrelated deputy's name could not be matched (Osasuna and Atlético, 6 Dec).
    An unranked taker still needs every listed slot.
    """
    slots = ["primary", "secondary", "tertiary"]
    role = str(row.get("actual_role_pre_match") or "").strip().lower()
    if role in slots:
        slots = slots[:slots.index(role) + 1]
    fields = [slot + "_on_pitch_at_penalty" for slot in slots]
    values = [str(row.get(k) or "") for k in fields
              if not (row.get(k) in {"Not assigned - hierarchy slot empty", "Not recorded - pre-match hierarchy unavailable"}
                      and not str(row.get(k.replace("_on_pitch_at_penalty", "_pre_match")) or "").strip())]
    values.append(str(row.get("actual_taker_on_pitch_at_penalty") or row.get("actual_taker_match_status") or ""))
    return all(v.startswith(("Yes -", "No -")) for v in values)


def new_actionable_rows(
    current: Iterable[dict],
    previous: Iterable[dict],
    priority_teams: dict[str, str] | None = None,
    alerted_identities: set[str] | None = None,
    reviews: dict | None = None,
) -> list[dict]:
    previous_ids = {identity for identity, row in dedupe_rows(previous).items() if has_reliable_pitch_context(row)}
    priority_teams = priority_teams or {}
    alerted_identities = alerted_identities or set()
    rows = []
    for identity, row in dedupe_rows(current).items():
        is_held = row.get("review_source") == HELD_SOURCE
        if not is_held and not has_reliable_pitch_context(row):
            continue  # Retried on later refresh; never marked as delivered.
        if reviews is not None and (is_closed(row, reviews) or (is_held and order_saved_since(row, reviews))):
            continue
        hierarchy_status = priority_teams.get(team_identity(row), "")
        review_priority = str(row.get("review_priority") or "").lower()
        if identity in previous_ids or identity in alerted_identities:
            continue
        if review_priority not in ACTIONABLE_PRIORITIES and not hierarchy_status:
            continue
        rows.append({**row, "public_hierarchy_status": hierarchy_status or "stable"})
    rows.sort(
        key=lambda row: (
            0 if str(row.get("public_hierarchy_status") or "") in PRIORITY_HIERARCHY_STATUSES else 1,
            PRIORITY_ORDER.get(str(row.get("review_priority") or "low").lower(), 9),
            str(row.get("date") or ""),
            str(row.get("team") or ""),
        )
    )
    return rows


def compact(value: object, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else f"{text[: max(0, limit - 3)].rstrip()}..."


def build_message(rows: list[dict], review_url: str, run_url: str = "") -> str:
    counts = {priority: sum(str(row.get("review_priority") or "").lower() == priority for row in rows) for priority in ACTIONABLE_PRIORITIES}
    lines = [
        "CLUB PENALTY REVIEW",
        f"{len(rows)} new ticket(s): {counts['high']} high, {counts['medium']} medium",
        "",
    ]
    for row in rows[:8]:
        priority = str(row.get("review_priority") or "medium").upper()
        league = compact(row.get("league"), 20).upper()
        team = compact(row.get("team"), 36)
        opponent = compact(row.get("opponent"), 36)
        taker = compact(row.get("actual_taker"), 42)
        result = compact(row.get("event_result") or row.get("event_type"), 32)
        primary = compact(row.get("primary_pre_match"), 42) or "not filed"
        secondary = compact(row.get("secondary_pre_match"), 42) or "not filed"
        tertiary = compact(row.get("tertiary_pre_match"), 42) or "not filed"
        hierarchy_status = compact(row.get("public_hierarchy_status"), 20).upper()
        role = str(row.get("actual_role_pre_match") or "none").strip().lower()
        role_label = {
            "primary": "No.1 primary",
            "secondary": "No.2 backup",
            "tertiary": "No.3 backup",
            "none": "Unranked",
        }.get(role, role.replace("_", " ").title() or "Unranked")
        actual_status = compact(
            row.get("actual_taker_match_status") or row.get("actual_taker_on_pitch_at_penalty"),
            62,
        ) or "lineup unavailable"
        minute = compact(row.get("minute"), 12)
        if row.get("review_source") == HELD_SOURCE:
            lines.extend([
                f"[{priority}] {league} | {team}",
                f"{taker}: {result} vs {opponent}" + (f" | pen {minute}'" if minute else ""),
                "The match scan could not confirm who was on the pitch. Check the lineups before deciding.",
                "",
            ])
            continue
        penalty_minute = f" | pen {minute}'" if minute else ""
        lines.extend(
            [
                f"[{priority}] {league} | {team}",
                f"Public hierarchy: {hierarchy_status}",
                f"{taker}: {result} vs {opponent}",
                f"Taker rank: {role_label} | {actual_status}{penalty_minute}",
                "Top three at the penalty:",
                f"1. {primary} - {compact(row.get('primary_on_pitch_at_penalty'), 58) or 'unknown'}",
                f"2. {secondary} - {compact(row.get('secondary_on_pitch_at_penalty'), 58) or 'unknown'}",
                f"3. {tertiary} - {compact(row.get('tertiary_on_pitch_at_penalty'), 58) or 'unknown'}",
                f"Reason: {compact(row.get('review_type'), 55)}",
                "",
            ]
        )
    if len(rows) > 8:
        lines.extend([f"Plus {len(rows) - 8} more ticket(s) in the queue.", ""])
    lines.extend(
        [
            "Review in Admin:",
            review_url,
            "",
            "Done = reviewed and close the ticket",
            "Defer = park for more evidence",
            "Hierarchy changes remain a separate editorial action",
        ]
    )
    if run_url:
        lines.extend(["", f"Workflow: {run_url}"])
    return "\n".join(lines)[:4096]


def send_telegram(message: str, token: str, chat_id: str) -> None:
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": message,
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description="Alert on newly created club penalty review tickets")
    parser.add_argument("--base-ref", default="HEAD", help="Git ref containing the previously published review queues")
    parser.add_argument("--review-url", default=os.environ.get("PENALTY_REVIEW_URL", DEFAULT_REVIEW_URL))
    parser.add_argument("--state", default=str(DEFAULT_ALERT_STATE), help="Durable ledger of tickets already sent")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    state_path = Path(args.state)
    if not state_path.is_absolute():
        state_path = ROOT / state_path
    alert_state = load_alert_state(state_path)
    reviews = load_reviews()

    rows = new_actionable_rows(
        current_rows(REVIEW_FILES),
        previous_rows(REVIEW_FILES, args.base_ref),
        priority_hierarchy_teams(),
        set(alert_state["items"]),
        reviews,
    )
    if not rows:
        print("PENALTY_REVIEW_TELEGRAM no_new_actionable_tickets")
        return 0

    message = build_message(rows, args.review_url, os.environ.get("GITHUB_RUN_URL", "").strip())
    if args.dry_run:
        print(message)
        return 0

    token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("PENALTY_REVIEW_TELEGRAM skipped_missing_credentials")
        return 0

    send_telegram(message, token, chat_id)
    write_alert_state(state_path, alert_state, rows)
    print(f"PENALTY_REVIEW_TELEGRAM sent tickets={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
