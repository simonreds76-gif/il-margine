"""Gate for counting Bet365 keeper saves prices read from MoviOdds' per-match route.

Simone's rule (11 Dec 2026): show these prices in alerts at once, marked unconfirmed;
count them in the trackers only after a week of spot checks on bet365.com (about
30 keepers) in which every 2+, 3+, 4+ label lines up with the same price ladder.
Any check where the labels do not line up closes the gate until it is reviewed.

A check is recorded in config/bet365-keeper-spot-checks.json, one entry per keeper:
checked_at (UTC), fixture, keeper, labels_aligned (true or false), rungs and
exact_prices. Price gaps from timing alone do not fail a check; a shifted or
swapped ladder does.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

PATH = Path(__file__).resolve().parents[1]/'config/bet365-keeper-spot-checks.json'
MIN_KEEPERS = 30
MIN_SPAN = timedelta(days=7)
MAX_AGE = timedelta(days=7)


def _when(value):
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return moment if moment.tzinfo else None
    except (TypeError, ValueError):
        return None


def gate_status(now, path=None):
    """Is the gate open at this moment? Only checks made by then count."""
    path = Path(path or PATH)
    closed = lambda reason, **extra: dict(open=False, reason=reason, **extra)
    try:
        entries = json.loads(path.read_text(encoding='utf-8'))['checks']
        if not isinstance(entries, list):
            raise TypeError
    except (OSError, ValueError, TypeError, KeyError):
        return closed('no_readable_spot_checks', keepers=0)
    # Any recorded mismatch closes the gate, whenever it was found.
    if any(isinstance(e, dict) and e.get('labels_aligned') is False for e in entries):
        return closed('label_mismatch_found', keepers=len(entries))
    stamps = sorted(t for e in entries if isinstance(e, dict) and e.get('labels_aligned') is True
                    and (t := _when(e.get('checked_at'))) and t <= now)
    if len(stamps) < MIN_KEEPERS:
        return closed(f'fewer_than_{MIN_KEEPERS}_keepers', keepers=len(stamps))
    if stamps[-1]-stamps[0] < MIN_SPAN:
        return closed('checks_span_under_7_days', keepers=len(stamps))
    if now-stamps[-1] > MAX_AGE:
        return closed('no_check_in_last_7_days', keepers=len(stamps))
    return dict(open=True, reason='spot_checks_passed', keepers=len(stamps))
