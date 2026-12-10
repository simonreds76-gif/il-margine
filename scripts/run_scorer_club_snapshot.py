"""Run golden's scorer adapter with a private snapshot and report its club lookups."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def offer_prices(scorer, prices, root, snapshot, now):
    identity, problem = scorer.load_run_map(snapshot, now)
    matcher = scorer.ClubComparison(identity) if identity is not None else None
    if matcher is None:
        print(f"::warning::Scorer club snapshot {problem}. Using the legacy matcher for this run.")
    receipt = scorer.add_prices(prices, root=root, now=now, club_matcher=matcher)
    receipt["club_matcher"] = "confirmed-map" if matcher is not None else "legacy"
    if matcher is not None:
        receipt["club_names"] = {
            "matched": sum(club is not None for club in matcher.names.values()),
            "attempted": len(matcher.names),
            "legacy_fallback": sorted({name for (_, name), club in matcher.names.items() if club is None}),
        }
        receipt["club_comparisons"] = dict(matcher.counts)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    args = parser.parse_args()
    sys.path.insert(0, str(args.workspace.resolve()/"scripts"))
    import oddsdirect_scorer_prices as scorer

    receipt = offer_prices(scorer, args.prices, args.workspace, args.snapshot, datetime.now(timezone.utc))
    print("Bet365 scorer prices: " + json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
