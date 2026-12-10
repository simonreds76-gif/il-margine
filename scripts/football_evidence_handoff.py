"""Transfer only the verified PC spelling/sheet projection through the private archive."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


INBOX = "pc-football-evidence"
ARCHIVE = "simonreds76-gif/il-margine-match-archive"
CODE = "simonreds76-gif/il-margine"
FILE = "prop-name-evidence.json.gz"
RECEIPT = "pc-evidence-receipt.json"
NAME_FIELDS = set("source name event kickoff home away scope home_text away_text club club_text source_id error".split())
MARKETS = {"shots", "shots_on_target", "fouls_committed", "fouls_won"}
SHEETS = {"sheet", "starters", "kit", "native_sheet_ids"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_projection(data):
    doc = json.loads(gzip.decompress(data))
    keys = {"version", "names", "paddy_boards", "fixtures", "pitchapi_fixtures"}
    require(isinstance(doc, dict) and doc.keys() == keys and type(doc["version"]) is int and doc["version"] == 1,
            "Invalid PC evidence envelope")
    require(all(isinstance(doc[k], list) for k in keys - {"version"}), "Invalid PC evidence collections")
    for group in ("names", "paddy_boards"):
        for row in doc[group]:
            allowed = NAME_FIELDS | ({"priced_markets"} if group == "names" else set())
            require(isinstance(row, dict) and row.keys() <= allowed and
                    row.get("source") in ("paddy-power", "statshub") and isinstance(row.get("event"), str),
                    "Invalid name or board evidence")
            require(all(v is None or isinstance(v, str) for k, v in row.items() if k != "priced_markets"),
                    "Non-text name or board field")
            markets = row.get("priced_markets", [])
            require(isinstance(markets, list) and all(isinstance(m, str) and m in MARKETS for m in markets),
                    "Invalid market presence")
    for group in ("fixtures", "pitchapi_fixtures"):
        for row in doc[group]:
            fields = {"id", "home", "away", "kickoff", "outcome_check", "error"}
            require(isinstance(row, dict) and row.keys() <= fields | SHEETS and
                    all(isinstance(row.get(k), str) for k in ("id", "home", "away", "kickoff")) and
                    all(v is None or isinstance(v, str) for k, v in row.items() if k in fields),
                    "Invalid fixture evidence")
            for field in row.keys() & SHEETS:
                sides = row[field]
                if sides is None:
                    continue
                require(isinstance(sides, dict) and sides.keys() <= {row["home"], row["away"]}, "Invalid sheet side")
                for roster in sides.values():
                    require(isinstance(roster, list), "Invalid native roster")
                    for entry in roster:
                        width = 3 if field in ("kit", "starters") else 2
                        require(isinstance(entry, list) and len(entry) == width, "Invalid native roster row")
                        if field == "kit":
                            name, pos, shirt = entry
                            require(isinstance(name, str) and (pos is None or isinstance(pos, str)) and
                                    (shirt is None or type(shirt) in (str, int)), "Invalid kit evidence")
                        else:
                            require((entry[0] is None or type(entry[0]) is int) and isinstance(entry[1], str) and
                                    (width == 2 or entry[2] is None or isinstance(entry[2], str)), "Invalid player evidence")


def timestamp(receipt):
    require(isinstance(receipt, dict) and receipt.keys() == {"sha256", "as_of", "source_main_commit"} and
            all(isinstance(v, str) for v in receipt.values()) and
            re.fullmatch(r"[0-9a-f]{64}", receipt["sha256"]) and
            re.fullmatch(r"[0-9a-f]{40}", receipt["source_main_commit"]), "Invalid private evidence receipt")
    instant = datetime.fromisoformat(receipt["as_of"].replace("Z", "+00:00"))
    return instant if instant.utcoffset() is not None else instant.replace(tzinfo=timezone.utc)


def verify(data, receipt):
    timestamp(receipt)
    require(hashlib.sha256(data).hexdigest() == receipt["sha256"], "Private evidence checksum mismatch")
    validate_projection(data)


def git(repo, *args, data=None, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], input=data, stdout=subprocess.PIPE, check=check)


def inbox_tip(repo):
    ref = "refs/heads/" + INBOX
    if not git(repo, "ls-remote", "--heads", "origin", ref).stdout:
        return None
    git(repo, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", ref)
    return git(repo, "rev-parse", "FETCH_HEAD").stdout.decode().strip()


def stage(folder, scratch, remote):
    report = json.loads((folder / "report.json").read_bytes())
    require(report.get("integrity") == "ok", "PC dataset integrity check failed")
    receipt = {"sha256": report["evidence_sha256"], "source_main_commit": report["source_main_commit"],
               "as_of": report["as_of"]}
    data = (folder / FILE).read_bytes()
    verify(data, receipt)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        repo = Path(tmp)
        git(repo, "init", "--quiet")
        git(repo, "remote", "add", "origin", remote)
        for _ in range(4):
            tip = inbox_tip(repo)
            changed = True
            if tip:
                prior = json.loads(git(repo, "show", tip + ":receipt.json").stdout)
                old, new = timestamp(prior), timestamp(receipt)
                changed = prior["sha256"] != receipt["sha256"]
                if old > new or (old == new and not changed):
                    return False
                require(old < new, "Two different evidence files claim the same PC build time")
            # An identical later build advances only the inbox timestamp so delayed builds cannot roll it back.
            if changed:
                blob = git(repo, "hash-object", "-w", "--stdin", data=data).stdout.decode().strip()
            else:
                blob = git(repo, "rev-parse", tip + ":" + FILE).stdout.decode().strip()
            metadata = git(repo, "hash-object", "-w", "--stdin", data=json.dumps(receipt, sort_keys=True).encode())
            entries = f"100644 blob {blob}\t{FILE}\n100644 blob {metadata.stdout.decode().strip()}\treceipt.json\n"
            tree = git(repo, "mktree", data=entries.encode()).stdout.decode().strip()
            parent = ["-p", tip] if tip else []
            commit = git(repo, "-c", "user.name=PC evidence handoff", "-c", "user.email=pc@users.noreply.github.com",
                         "commit-tree", tree, *parent, "-m", "Stage verified PC football evidence").stdout.decode().strip()
            if not git(repo, "push", "--quiet", "origin", commit + ":refs/heads/" + INBOX, check=False).returncode:
                return changed
    raise RuntimeError("Could not stage private evidence after three retries")


def send_evidence(folder, scratch, *, retry=False):
    private = subprocess.check_output(["gh", "api", "repos/" + ARCHIVE, "--jq", ".private"], text=True).strip()
    require(private == "true", "Evidence requires the private archive")
    changed = stage(folder, scratch, "https://github.com/" + ARCHIVE + ".git")
    if changed or retry:
        subprocess.run(["gh", "workflow", "run", "football-identity-map.yml", "--repo", CODE,
                        "--ref", "main", "-f", "pc_evidence=true"], check=True)
        print("Private PC evidence replay requested.")
        return "sent"
    print("No new private evidence staged.")
    return "unchanged"


def receive(repo):
    tip = inbox_tip(repo)
    if not tip:
        return False
    receipt = json.loads(git(repo, "show", tip + ":receipt.json").stdout)
    stamp = timestamp(receipt)
    identity = repo / "identity"
    receipt_file, target = identity / RECEIPT, identity / FILE
    if receipt_file.exists():
        old = json.loads(receipt_file.read_bytes())
        require(timestamp(old) <= stamp, "Private evidence inbox is older than the applied receipt")
        if old["sha256"] == receipt["sha256"] and target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == old["sha256"]:
            return False
    payload = git(repo, "show", tip + ":" + FILE).stdout
    verify(payload, receipt)
    identity.mkdir(exist_ok=True)
    target.write_bytes(payload)
    receipt_file.write_text(json.dumps(receipt, sort_keys=True) + "\n", encoding="utf8")
    print(f"Verified private PC evidence SHA-256 {receipt['sha256']}")
    return True


def publish(archive, replay):
    for attempt in range(4):
        if attempt:
            git(archive, "fetch", "--quiet", "--no-tags", "origin", "refs/heads/main")
            # The failed work is committed in this disposable Actions checkout. Recompute on the winning tip.
            git(archive, "checkout", "--quiet", "--detach", "FETCH_HEAD")
            replay()
        diff = git(archive, "diff", "--cached", "--quiet", check=False).returncode
        if diff == 0:
            return
        require(diff == 1, "Could not inspect staged private identity changes")
        git(archive, "commit", "--quiet", "-m", "Update football identity maps")
        if not git(archive, "push", "--quiet", "origin", "HEAD:refs/heads/main", check=False).returncode:
            return
    raise RuntimeError("Private maps could not be saved after three replay attempts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("receive")
    commands.add_parser("publish").add_argument("--players", action="store_true")
    resend = commands.add_parser("resend", help="Verify and retry a completed merged-main PC build")
    resend.add_argument("folder", type=Path)
    resend.add_argument("--archive", required=True, type=Path)
    resend.add_argument("--warehouse", required=True, type=Path)
    resend.add_argument("--native-source", required=True)
    resend.add_argument("--require-main", required=True)
    args = parser.parse_args()
    repo = Path.cwd()
    if args.command == "resend":
        from fable_dataset import resend_verified
        resend_verified(args)
    elif args.command == "receive":
        receive(repo)
    else:
        scripts = Path(__file__).resolve().parent
        def replay():
            subprocess.run([sys.executable, scripts/"football_identity_map.py", "--archive", "."], check=True)
            if args.players:
                subprocess.run(["bash", scripts/"replay_football_players.sh"], check=True)
            git(repo, "add", "--", "identity/leagues.json", "identity/clubs.json")
        publish(repo, replay)


if __name__ == "__main__":
    main()
