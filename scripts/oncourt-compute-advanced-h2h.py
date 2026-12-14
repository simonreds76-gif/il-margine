"""Rebuild player_advanced_stats and player_h2h from the local OnCourt extract.

Replaces sackmann-compute-advanced-stats.py and sackmann-compute-h2h.py in the weekly
job: Sackmann's repositories are gone and the archive copy stops at 25 May 2026.
Refuses to write when OnCourt's newest serve-stats match is too old, and records the
source state in data/tennis-input-health/player-stats-source.json either way.

Run:
  python scripts/oncourt-compute-advanced-h2h.py --dry-run
  python scripts/oncourt-compute-advanced-h2h.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oncourt_player_stats as ops
from sackmann_tml_id_map import get_supabase_rest, load_env


def upsert(base, headers, table, conflict, rows, batch_size=1000):
    post_headers = {**headers, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=minimal"}
    for i in range(0, len(rows), batch_size):
        r = requests.post(f"{base}/{table}", headers=post_headers, params={"on_conflict": conflict},
                          json=rows[i:i + batch_size], timeout=120)
        r.raise_for_status()
    print(f"  {table}: upserted {len(rows):,}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--since", default=ops.DEFAULT_SINCE)
    parser.add_argument("--max-age-days", type=int, default=ops.DEFAULT_MAX_AGE_DAYS)
    args = parser.parse_args()

    matches = ops.load_matches(since=args.since)
    state = ops.freshness(matches, max_age_days=args.max_age_days)
    with_stats = sum(1 for m in matches if m.stats)
    state.update(matches=len(matches), matches_with_stats=with_stats, since=args.since)
    ops.STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ops.STATUS_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"OnCourt matches since {args.since}: {len(matches):,} ({with_stats:,} with serve stats)")
    print(f"Newest match with serve stats: {state['latest_match_date']} ({state['age_days']} days old)")
    try:
        ops.require_fresh(state)
    except ops.StaleSource as problem:
        print(f"ERROR: {problem}")
        return 3

    adv = ops.advanced_stats(matches)
    h2h = ops.head_to_head(matches)
    print(f"Advanced stat rows: {len(adv):,}")
    print(f"H2H rows: {len(h2h):,}")
    if args.dry_run:
        return 0
    load_env()
    base, headers = get_supabase_rest()
    upsert(base, headers, "player_advanced_stats", "player_id,surface", adv)
    upsert(base, headers, "player_h2h", "player_a_id,player_b_id,surface", h2h)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
