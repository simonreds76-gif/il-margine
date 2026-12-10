"""Copy data published straight to the live site back into golden.

Some jobs publish data to ilmargine.bet from their own release branch, not from golden: the weekly Football Atlas
(fixture board, club history archives) and the PC's Return Atlas and tennis matchup archives. Golden never got those
files, so any deploy from golden put the old ones back. On 10 Dec 2026 that left the homepage "Next league fixtures"
empty (golden still had the 2 Dec board).

This job asks Vercel which commit is live. If it is not golden's, every file under DATA_PATHS that the live commit
changed more recently than golden did is copied into golden. Code is never touched, and nothing is deleted (old
hashed archive files are small and harmless). Golden data newer than the live release is kept.

    VERCEL_TOKEN=... python scripts/sync_live_data_to_golden.py --repo golden-checkout
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.request

TEAM = "team_UgA9caW5xCBxDyssrOuTQz7S"
PROJECT = "prj_OnvAAAzkpLa5N9uZI3Iy2mwEj6IL"
GOLDEN = "golden-with-speed-insights"
DATA_PATHS = ["src/data/atlas-fixtures.json", "src/data/covered-leagues-release.json",
              "src/data/football-atlas-release.json", "src/data/manager-atlas-release.json",
              "src/data/challenger-atlas-release.json", "src/data/tennis-matchup-release.json", "src/data/penalty-news.json",
              "public/football-atlas", "public/manager-atlas", "public/tennis-matchup/data",
              "public/return-atlas", "public/tennis-matchday"]


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def changed_at(repo, ref, path):
    stamp = git(repo, "log", "-1", "--format=%ct", ref, "--", path)
    return int(stamp) if stamp else 0


def sync(repo, live):
    """Copy into the working tree the data files the live commit has newer than golden's HEAD. Returns their paths."""
    present = [p for p in DATA_PATHS if git(repo, "ls-tree", "--name-only", live, "--", p)]
    if not present:
        return []
    taken = []
    for line in git(repo, "diff", "--name-status", "--no-renames", "HEAD", live, "--", *present).splitlines():
        status, path = line.split("\t", 1)
        if status == "D":
            continue                                    # only on golden: never deleted
        if changed_at(repo, live, path) > changed_at(repo, "HEAD", path):
            taken.append(path)
    if taken:
        git(repo, "checkout", live, "--", *taken)
    return sorted(taken)


def live_commit(token):
    """(sha, branch) of the deployment ilmargine.bet serves now."""
    def get(route):
        joiner = "&" if "?" in route else "?"
        request = urllib.request.Request(f"https://api.vercel.com{route}{joiner}teamId={TEAM}",
                                         headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)
    try:
        deployment = get("/v13/deployments/" + get("/v4/aliases/ilmargine.bet")["deploymentId"])
    except Exception:
        deployment = get(f"/v6/deployments?projectId={PROJECT}&target=production&state=READY&limit=1")["deployments"][0]
    meta = deployment.get("meta") or {}
    return meta.get("githubCommitSha"), meta.get("githubCommitRef")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    sha, ref = live_commit(os.environ["VERCEL_TOKEN"])
    if not sha:
        print("::warning::Could not tell which commit is live; nothing synced.")
        return
    if ref == GOLDEN:
        print(f"Golden is live ({sha[:10]}): nothing to sync.")
        return
    git(args.repo, "fetch", "--quiet", "origin", sha)
    taken = sync(args.repo, sha)
    print(f"Live commit {sha[:10]} from {ref}: {len(taken)} data file(s) newer than golden.")
    for path in taken[:20]:
        print("  " + path)
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as out:
        out.write(f"files={len(taken)}\nlive={sha}\nref={ref}\n")


if __name__ == "__main__":
    main()
