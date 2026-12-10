"""Push the image job's local archive commit, preserving concurrent private archive writes."""

import argparse
from pathlib import Path
import subprocess
import time


# Both stages read the registry and identity maps for image scope and takedowns.
SCOPE_INPUTS = ("registry/state.json", "registry/teams.json", "registry/squads",
                "registry/worldcup", "identity/leagues.json", "identity/clubs.json",
                "identity/players.json", "identity/takedowns.json")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode


def push_archive(repo, stage):
    push = ("push", "--quiet", "origin", "HEAD:refs/heads/main")
    if git(repo, *push) == 0:
        return True

    inputs = SCOPE_INPUTS + (("images",) if stage == "thumbnails" else ())
    for retry in range(1, 4):
        print(f"Archive push unsuccessful; fetching main for retry {retry}/3.", flush=True)
        time.sleep(7 * retry)
        if git(repo, "fetch", "--quiet", "origin", "refs/heads/main"):
            continue
        if git(repo, "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD") == 0:
            return True  # The remote accepted our push before its reply was lost.
        if git(repo, "merge-base", "--is-ancestor", "HEAD^", "FETCH_HEAD"):
            print("::error::The archive no longer contains the image job's base commit.")
            return False
        if git(repo, "diff", "--quiet", "HEAD^", "FETCH_HEAD", "--", *inputs):
            print("::error::Archive inputs changed during image processing; recompute from current main.")
            return False
        if git(repo, "rebase", "--quiet", "FETCH_HEAD"):
            git(repo, "rebase", "--abort")
            print("::error::The image commit conflicts with the current private archive.")
            return False
        if git(repo, *push) == 0:
            return True

    print("::error::The image commit could not be pushed after three retries.")
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("originals", "thumbnails"))
    raise SystemExit(0 if push_archive(Path.cwd(), parser.parse_args().stage) else 1)
