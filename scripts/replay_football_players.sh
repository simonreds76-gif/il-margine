#!/usr/bin/env bash
set -euo pipefail
git sparse-checkout add --stdin <<'PATHS'
/prices/oddsdirect-bet365/state/scorers.json
/identity/prop-name-evidence.json.gz
/identity/pc-evidence-receipt.json
/identity/prop-starter-coverage.json.gz
/identity/bet365-scorer-evidence.json.gz
/registry/players.json
/registry/squads/*.json
/registry/worldcup/*.json
/match-evidence-v1/fixtures/*/current.json
/match-evidence-v1/bodies/*/*.json
/identity/players.json
/identity/decisions.jsonl
/identity/portrait-decisions.json
/identity/club-replay.json.gz
/identity/verified-lineups.json.gz
/identity/review.json
/identity/review-report.json
/identity/spot-checks/
/identity/club-observations/
PATHS
python ../scripts/football_evidence_handoff.py receive
if [ -f identity/prop-name-evidence.json.gz ]; then
  git sparse-checkout add '/prices/odds-api-io/*/*.json.gz'
fi
python ../scripts/football_player_map.py --archive . --pitchapi-root ../golden-inputs --bet365-scorers --review-report
if [ -f identity/prop-starter-coverage.json.gz ]; then git add -- identity/prop-starter-coverage.json.gz; fi
if [ -f identity/portrait-decisions.json ]; then git add -- identity/portrait-decisions.json; fi
git add -- identity/review-report.json identity/spot-checks/
git add -- identity/bet365-scorer-evidence.json.gz
git add -- identity/players.json identity/review.json identity/verified-lineups.json.gz
if [ -f identity/club-replay.json.gz ]; then git add -- identity/club-replay.json.gz; fi
if [ -d identity/club-observations ]; then git add -- identity/club-observations; fi
if [ -f identity/pc-evidence-receipt.json ]; then
  git add -- identity/prop-name-evidence.json.gz identity/pc-evidence-receipt.json
fi
