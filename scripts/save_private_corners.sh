#!/usr/bin/env bash
# Execute in the private archive only. No payloads in job logs.
set -euo pipefail
repo=simonreds76-gif/il-margine-match-archive
test "$(gh api "repos/$repo" --jq .private)" = true
test "$(git remote get-url origin)" = "https://github.com/$repo" || test "$(git remote get-url origin)" = "https://github.com/$repo.git"
git config user.name "github-actions[bot]"
git config user.email "github-actions[bot]@users.noreply.github.com"
git add -- prices/football-corners
mapfile -t added < <(git diff --cached --name-only --diff-filter=A)
test "$(git diff --cached --name-only | wc -l)" = "${#added[@]}"
case "$1" in
  reserve)
    test "${#added[@]}" = 1
    [[ "${added[0]}" =~ ^prices/football-corners/[0-9-]+/attempts/[0-9-]+\.json$ ]]
    ;;
  save)
    test "${#added[@]}" = 2
    [[ "${added[0]}" =~ ^prices/football-corners/[0-9-]+/[0-9]{6}-[0-9]{6}\.json\.gz$ ]]
    test "${added[1]}" = "${added[0]%.gz}.sha256"
    (cd "$(dirname "${added[1]}")" && sha256sum --check --status "$(basename "${added[1]}")")
    ;;
  *) exit 1 ;;
esac
git commit -q -m "Save private football corners receipt"
for i in 1 2 3; do
  git pull --quiet --rebase origin main
  git push --quiet origin HEAD:main && break
  sleep 4
done
git fetch --quiet origin main
git merge-base --is-ancestor HEAD FETCH_HEAD
for f in "${added[@]}"; do
  git show "FETCH_HEAD:$f" | cmp -s - "$f"
done
