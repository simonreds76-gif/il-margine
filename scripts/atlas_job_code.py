"""Run the weekly Football / Manager Atlas job with its code from main.

The job's data still lives on (and is committed to) its data branch. This puts the
job code kept on main (jobs/football-atlas/scripts) over the data checkout's scripts/
folder before anything runs:

- identical files are left alone;
- changed tracked files are replaced and marked skip-worktree and assume-unchanged;
- new files are added and listed in .git/info/exclude.

So the job's own clean-checkout checks still pass, and its data commits (which stage
only explicit data paths) can never carry code. Nothing is committed here.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


def overlay(code, checkout):
    code, checkout = Path(code), Path(checkout)
    files = sorted(p for p in code.rglob("*") if p.is_file() or p.is_symlink())
    if not files:
        raise ValueError("No job code found")
    if any(p.is_symlink() for p in code.rglob("*")):
        raise ValueError("Job code must not contain links")
    tracked = set(git(checkout, "ls-files", "-z", "--", "scripts").split("\0")) - {""}
    result = {"identical": 0, "replaced": [], "added": []}
    for source in files:
        relative = "scripts/" + source.relative_to(code).as_posix()
        target = checkout / relative
        if target.is_symlink():
            raise ValueError("Data checkout path is a link: " + relative)
        if target.is_file() and target.read_bytes() == source.read_bytes():
            result["identical"] += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if relative in tracked:
            # skip-worktree hides it from a full checkout; assume-unchanged also hides it
            # in a sparse checkout, where git drops skip-worktree inside the cone.
            git(checkout, "update-index", "--skip-worktree", "--assume-unchanged", "--", relative)
            result["replaced"].append(relative)
        else:
            result["added"].append(relative)
    if result["added"]:
        exclude = Path(git(checkout, "rev-parse", "--git-path", "info/exclude").strip())
        exclude = exclude if exclude.is_absolute() else checkout / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write("".join("/" + path + "\n" for path in result["added"]))
    if git(checkout, "status", "--porcelain", "--", "scripts").strip():
        raise ValueError("Job code left the data checkout dirty")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    args = parser.parse_args(argv)
    result = overlay(args.code, args.checkout)
    print("Weekly Atlas job code from main: " + json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
