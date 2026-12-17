#!/usr/bin/env python3
"""Fail closed when public-page caching can waste Vercel Hobby ISR writes."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

# These pages are large or frequently visited. They must use on-demand
# invalidation with a long time-based fallback, not minute-level regeneration.
MIN_REVALIDATE_SECONDS = {
    "src/app/page.tsx": 86_400,
    "src/app/track-record/page.tsx": 86_400,
    "src/app/calculator/page.tsx": 86_400,
    "src/app/player-props/page.tsx": 86_400,
    "src/app/tennis-tips/page.tsx": 86_400,
    "src/app/tips/[slugId]/page.tsx": 86_400,
    "src/app/betting-tips/[slugId]/page.tsx": 86_400,
    "src/app/betting-tips/[slugId]/opengraph-image.tsx": 604_800,
    "src/app/tips/[slugId]/opengraph-image.tsx": 604_800,
    "src/app/world-cup-2026-free-picks/page.tsx": 86_400,
    "src/app/fair-odds-lab/world-cup/page.tsx": 86_400,
    "src/app/penalty-takers/page.tsx": 43_200,
    "src/app/penalty-takers/[leagueSlug]/page.tsx": 43_200,
    "src/app/penalty-takers/[leagueSlug]/[teamSlug]/page.tsx": 43_200,
    # Added 17 Dec 2026 after ISR writes reached 626K in half a billing cycle.
    "src/app/football-atlas/fixtures/page.tsx": 3_600,
    "src/app/fair-odds-lab/page.tsx": 600,
    "src/app/fair-odds-lab/match/[fixture]/page.tsx": 600,
    "src/app/fair-odds-lab/aerial/page.tsx": 900,
}

# Data caches (unstable_cache / fetch revalidate) that regenerate on their own.
MIN_DATA_CACHE_SECONDS = {
    "src/app/api/tip-portrait/[id]/route.ts": 86_400,
    "src/lib/lab-board-artifact.ts": 600,
    "src/lib/tennis-evidence-reader.ts": 3_600,
}
DATA_CACHE_PATTERN = re.compile(r"revalidate\s*:\s*(\d+)")

ADMIN_BETS_ROUTE = "src/app/api/admin/bets/route.ts"
REVALIDATE_PATTERN = re.compile(r"export\s+const\s+revalidate\s*=\s*(\d+)\s*;?")


def audit_isr_policy(root: Path = ROOT) -> list[str]:
    issues: list[str] = []

    for relative_path, minimum in MIN_REVALIDATE_SECONDS.items():
        path = root / relative_path
        if not path.exists():
            issues.append(f"missing protected route: {relative_path}")
            continue
        text = path.read_text(encoding="utf-8")
        match = REVALIDATE_PATTERN.search(text)
        if not match:
            issues.append(f"missing explicit revalidate fallback: {relative_path}")
            continue
        actual = int(match.group(1))
        if actual < minimum:
            issues.append(
                f"short revalidate on {relative_path}: {actual}s (minimum {minimum}s)"
            )

    for relative_path, minimum in MIN_DATA_CACHE_SECONDS.items():
        path = root / relative_path
        if not path.exists():
            issues.append(f"missing protected data cache: {relative_path}")
            continue
        values = [int(v) for v in DATA_CACHE_PATTERN.findall(path.read_text(encoding="utf-8"))]
        if not values:
            issues.append(f"missing data cache revalidate: {relative_path}")
        elif min(values) < minimum:
            issues.append(f"short data cache on {relative_path}: {min(values)}s (minimum {minimum}s)")

    admin_path = root / ADMIN_BETS_ROUTE
    if not admin_path.exists():
        issues.append(f"missing admin invalidation route: {ADMIN_BETS_ROUTE}")
        return issues

    admin_text = admin_path.read_text(encoding="utf-8")
    forbidden_fragments = {
        'revalidatePath("/tips/[slugId]"': "broad dynamic tip-page invalidation",
        'revalidatePath("/betting-tips/[slugId]"': "broad dynamic SEO-page invalidation",
        'revalidatePath("/", "layout")': "whole-site layout invalidation",
        "revalidatePath('/', 'layout')": "whole-site layout invalidation",
    }
    for fragment, label in forbidden_fragments.items():
        if fragment in admin_text:
            issues.append(f"{label} found in {ADMIN_BETS_ROUTE}")

    required_fragments = {
        'tipPaths.add(`/tips/${slugifyTip(bet.event, bet.id)}`)': "exact public tip invalidation",
        "tipPaths.add(previewPath)": "exact SEO tip invalidation",
        'tipPaths.add(`${previewPath}/opengraph-image`)': "exact social-image invalidation",
        'markets.has("props")': "market-scoped player-props invalidation",
        'markets.has("tennis")': "market-scoped tennis invalidation",
    }
    for fragment, label in required_fragments.items():
        if fragment not in admin_text:
            issues.append(f"missing {label} in {ADMIN_BETS_ROUTE}")

    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit machine-readable output.")
    args = parser.parse_args()

    issues = audit_isr_policy()
    payload = {"ok": not issues, "issues": issues}
    if args.json:
        print(json.dumps(payload, separators=(",", ":")))
    elif issues:
        print("VERCEL_ISR_POLICY_FAIL")
        for issue in issues:
            print(f"- {issue}")
    else:
        print("VERCEL_ISR_POLICY_OK")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
