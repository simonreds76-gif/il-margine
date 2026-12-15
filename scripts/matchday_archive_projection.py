"""Project the approved Matchday appointments onto the saved manager archive."""
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import importlib.util
from pathlib import Path
from urllib.parse import urlparse
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
REVIEW_PATH = "src/data/matchday-manager-review.json"


def name_key(name):
    folded = unicodedata.normalize("NFKD", name.removesuffix(" (interim)").casefold())
    return "".join(char for char in folded if char.isalnum())


def source_host(url):
    source = urlparse(url or "")
    return source.hostname.removeprefix("www.") if source.scheme == "https" and source.hostname else None


def apply_appointments(fixtures, review, archive_managers, portraits):
    """Use a reviewed ID only once the person's appointment applies to kickoff."""
    names = {manager["id"]: name_key(manager["name"]) for manager in archive_managers}
    for fixture in fixtures:
        for side in ("home", "away"):
            club = fixture[side]
            row = review["clubs"].get(club["providerId"], {})
            starts = row.get("effectiveOn") or row.get("appointedOn")
            while row.get("previous") and starts and starts > fixture["kickoff"][:10]:
                row = row["previous"]
                starts = row.get("effectiveOn") or row.get("appointedOn")
            name, manager_id = row.get("name"), row.get("id")
            club_host, other_host = source_host(row.get("source")), source_host(row.get("secondarySource"))
            if not (name and starts and starts <= fixture["kickoff"][:10] and club_host and other_host
                    and club_host != other_host and names.get(manager_id) == name_key(name)):
                continue
            portrait = portraits.get(row.get("portraitId") or manager_id, {}).get("file")
            old = club.get("manager") or {}
            match = {"id": manager_id, "name": name, "status": "verified", "portrait": portrait}
            if any(old.get(key) != value for key, value in match.items()):
                club["manager"] = {**match, "checkedAt": review["checkedAt"]}


def club_archive_row(row):
    """Put saved club evidence back in archive home-away order for the existing H2H builder."""
    odds = row["odds"]
    return {
        "id": row["id"], "date": row["date"], "league": row["league"],
        "home": row["home"], "away": row["away"], "hg": row["score"][0], "ag": row["score"][1],
        "odds": odds if row["firstWasHome"] or odds is None else odds[::-1], "basis": row["basis"],
    }


def project_saved_board(board, detail, manager_archive, review, portraits):
    from atlas_fixture_board import build, pair_key, summarize
    if detail["version"] != board["version"] or set(detail["fixtures"]) != {f["id"] for f in board["fixtures"]}:
        raise ValueError("Saved fixture board and evidence disagree")
    cards = [{**f, "home": dict(f["home"]), "away": dict(f["away"])} for f in board["fixtures"]]
    apply_appointments(cards, review, manager_archive["managers"], portraits)
    indexed = defaultdict(list)
    for row in manager_archive["rows"]:
        match = dict(zip(manager_archive["columns"], row, strict=True))
        indexed[pair_key(match["homeManager"], match["awayManager"])].append(match)
    evidence = {}
    cutoff = datetime.fromisoformat(board["historyCutoff"]).replace(tzinfo=timezone.utc)
    for card in cards:
        identity = card["id"]
        old = detail["fixtures"][identity]
        managers = [(card[side].get("manager") or {}) for side in ("home", "away")]
        ids = [manager.get("id") if manager.get("status") == "verified" else None for manager in managers]
        # Never carry a previous coach's evidence over to an unresolved club.
        if not all(ids):
            card.update(managers=summarize([]), shared=0, alignment=[])
            evidence[identity] = {**old, "managers": []}
            continue
        if ids[0] == ids[1]:
            raise ValueError("Same verified manager on both sides")
        kickoff = datetime.fromisoformat(card["kickoff"].replace("Z", "+00:00"))
        result, rebuilt = build(
            [card], [club_archive_row(row) for row in old["clubs"]], indexed[pair_key(*ids)],
            min(cutoff, kickoff), {},
        )
        for field in ("managers", "shared", "alignment"):
            card[field] = result[0][field]
        if "additionalManagerMeetings" in card:
            card["additionalManagerMeetings"] = 0
        evidence[identity] = {**old, "managers": rebuilt[identity]["managers"]}
    return cards, evidence


def refresh_saved():
    from atlas_fixture_board import atomic, encoded, read
    from atlas_covered_history import rebase_published
    package_path = ROOT / "scripts/package-manager-release.py"
    spec = importlib.util.spec_from_file_location("manager_archive_package", package_path)
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)

    release = read(ROOT / "src/data/manager-atlas-release.json")
    index = read(ROOT / "public" / release["indexUrl"].lstrip("/"))
    registry = read(ROOT / "scripts/config/manager-atlas-identities.json")
    known = {manager["id"]: manager["name"] for manager in index["managers"]}
    for row in registry["managers"]:
        if row["status"] != "appointment_verified":
            continue
        a, b = source_host(row["source"]), source_host(row["profile"])
        if not a or not b or a == b or known.get(row["id"], row["name"]) != row["name"]:
            raise ValueError(f"Invalid appointment identity evidence for {row['id']}")
        if row["id"] not in known:
            known[row["id"]] = row["name"]
            index["managers"].append({"id": row["id"], "name": row["name"]})

    board_path = ROOT / "src/data/atlas-fixtures.json"
    board = read(board_path)
    evidence = read(ROOT / "public" / board["evidenceUrl"].lstrip("/"))
    cards, detail = project_saved_board(
        board, evidence, index, read(ROOT / REVIEW_PATH), read(ROOT / "public/manager-atlas/portraits.json"),
    )
    manager_release, _ = package.package(package.unpack(index))
    candidate = {key: value for key, value in board.items() if key not in ("version", "evidenceUrl")}
    candidate.update(fixtures=cards, managerVersion=manager_release["version"])
    version = hashlib.sha256(encoded([candidate, detail])).hexdigest()[:12]
    evidence_url = f"/football-atlas/fixtures/evidence-{version}.json"
    atomic(ROOT / "public" / evidence_url.lstrip("/"), {"version": version, "fixtures": detail})
    atomic(board_path, {**candidate, "version": version, "evidenceUrl": evidence_url})
    rebase_published()
    print(f"Linked archived coaches on {len(cards)} Matchday cards · {version}.")


if __name__ == "__main__":
    refresh_saved()
