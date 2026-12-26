"""Audited paper-accounting overlays; never rewrite or regrade original rows."""
import json
from pathlib import Path

def reconciliation_cases(root):
    path = Path(root) / "config/football-count-reconciliations.json"
    return json.loads(path.read_text(encoding="utf-8")).get("cases", []) if path.exists() else []


def bookmaker_review_pick_ids(root):
    return {case["retained_pick_id"] for case in reconciliation_cases(root)
            if case.get("first_selection_settlement") == "REVIEW_REQUIRED"}


def reconcile(rows,root):
    cases = reconciliation_cases(root)
    by_id={r.get('pick_id'):r for r in rows}; excluded=[]; applied=[]
    for case in cases:
        duplicate=by_id.get(case['duplicate_pick_id']); original=by_id.get(case['retained_pick_id'])
        if duplicate is None or original is None: continue
        expected=case['expected_duplicate']
        for key,value in expected.items():
            actual=duplicate.get(key)
            if key=='book_odds': actual=duplicate.get('book_price_at_publication') or actual
            equal=float(actual)==float(value) if key in {'book_odds','line'} else str(actual)==value
            if not equal: raise ValueError('Reconciliation evidence no longer matches: '+case['id'])
        excluded.append(case['duplicate_pick_id']);applied.append(case)
    return [r for r in rows if r.get('pick_id') not in excluded],dict(
        excluded_pick_ids=excluded,excluded_duplicates=len(excluded),cases=applied,
        historical_records_unchanged=True)
