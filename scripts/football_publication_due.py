"""Check the golden map's content and last change at the exact proposed push base."""
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys

MAP = Path("data/identity/map.json.gz")


def latest_change(repository, head):
    response = subprocess.check_output([
        "gh", "api", "--method", "GET", f"repos/{repository}/commits",
        "-f", f"sha={head}", "-f", f"path={MAP.as_posix()}", "-F", "per_page=1",
    ], text=True)
    commits = json.loads(response)
    if commits == []:
        return None
    return datetime.fromisoformat(commits[0]["commit"]["committer"]["date"].replace("Z", "+00:00"))


def should_publish(current, candidate, last_change, now):
    if current.exists() and gzip.decompress(current.read_bytes()) == gzip.decompress(candidate.read_bytes()):
        return False
    last = last_change()
    if last is None:
        if current.exists():
            raise ValueError("Missing commit history for the existing golden map")
        return True
    return now - last >= timedelta(days=1)


if __name__ == "__main__":
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    due = should_publish(MAP, Path(sys.argv[1]),
                         lambda: latest_change(os.environ["GITHUB_REPOSITORY"], head),
                         datetime.now(timezone.utc))
    print("publish" if due else "skip")
