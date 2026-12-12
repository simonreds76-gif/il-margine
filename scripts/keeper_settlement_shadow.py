"""Compare named and team goalkeeper grades without writing the official ledger."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
import unicodedata

TERMINAL = {"won", "lost", "push", "void"}
ALLOWED = {"private-feed", "pitchapi"}
TERMS = ("league", "home_team", "away_team", "venue", "team", "goalkeeper", "bookmaker",
         "contract_scope", "line", "side", "odds_decimal", "stake_units", "kickoff_at")
HOLDS = {"approved keeper evidence disagrees", "approved keeper evidence missing",
         "approved sources missing", "approved sources disagree", "ESPN cross-check disagrees"}


def stamp(value):
    try:
        t = datetime.fromisoformat(value)
        return t.astimezone(timezone.utc) if t.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def folded(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def status(row):
    return (row.get("status") or row.get("result") or "pending").strip().casefold()


def saves_count(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    return None


def verified_grade(row, result, quote_issue):
    if quote_issue(dict(row)):
        return "pending", None, None, "official quote integrity check failed"
    venue = row.get("venue")
    if venue not in ("home","away") or folded(row.get("team")) != folded(row.get(venue+"_team")):
        return "pending", None, None, "selected side unverified"
    book, scope = folded(row.get("bookmaker")), row.get("contract_scope")
    if scope == "team_goalkeeper_" + venue and book in ("paddypower","grosvenor"):
        actual = result.get(venue + "_saves")
        source = result.get("count_sources", {}).get("saves")
        reason = result.get("pending_counts", {}).get("saves")
        missing = "approved team saves missing"
    elif scope == "named_player" and book == "bet365":
        keeper = result.get("keepers", {}).get(venue, {})
        source = keeper.get("source")
        actual = keeper.get("saves")
        reason = result.get("keeper_pending", {}).get(venue)
        missing = "approved keeper evidence missing"
        if source in ALLOWED and (not keeper.get("name") or folded(keeper["name"]) != folded(row.get("goalkeeper"))):
            return "pending", None, None, "approved evidence does not identify the locked keeper as starter"
    else:
        return "pending", None, None, "original keeper contract unverified"
    if source not in ALLOWED or type(actual) is not int or actual < 0:
        return "pending", None, None, reason if reason in HOLDS else missing
    try:
        line, odds, stake = (Decimal(str(row.get(k))) for k in ("line", "odds_decimal", "stake_units"))
    except InvalidOperation:
        return "pending", None, None, "original settlement terms unverified"
    side = row.get("side")
    if (not all(x.is_finite() for x in (line, odds, stake)) or line < 0 or odds <= 1 or stake <= 0
            or side not in ("over","under")):
        return "pending", None, None, "original settlement terms unverified"
    won = actual > line if side == "over" else actual < line
    return "push" if actual == line else "won" if won else "lost", actual, source, None


def compare(before, after, results, now, lookup, quote_issue, *, espn_check=lambda _: None):
    current = defaultdict(list)
    for row in after:
        current[row.get("signal_id")].append(row)
    original = defaultdict(list)
    for row in before:
        signal = row.get("signal_id")
        if signal:
            original[signal].append(row)
    comparisons = []
    for signal, records in sorted(original.items()):
        if len(records) != 1:
            continue
        pick, = records
        if status(pick) in TERMINAL:
            continue
        at = stamp(pick.get("kickoff_at"))
        shadow_status, shadow_saves, source, reason = "pending", None, None, "kickoff unverified"
        if at and now >= at + timedelta(hours=3):
            lookup_row = dict(pick, match_date=at.date().isoformat(), kickoff_utc=at.isoformat())
            shadow_status, shadow_saves, source, reason = verified_grade(
                pick, lookup(lookup_row, results, now) or {}, quote_issue)
            if shadow_saves is not None:
                espn_saves = espn_check(pick)
                if espn_saves is not None and espn_saves != shadow_saves:
                    shadow_status, shadow_saves, source, reason = "pending", None, None, "ESPN cross-check disagrees"
        elif at:
            reason = "fixture inside settlement waiting period"
        official = current[signal]
        official_status = status(official[0]) if len(official) == 1 else None
        official_saves = saves_count(official[0].get("actual_saves")) if len(official) == 1 else None
        if len(official) != 1:
            comparison = "official_missing" if not official else "official_identity_ambiguous"
        elif any(pick.get(k) != official[0].get(k) for k in TERMS):
            comparison = "official_terms_changed"
        elif official_status in TERMINAL and shadow_status in TERMINAL:
            comparison = "agree" if (official_status, official_saves) == (shadow_status, shadow_saves) else "different"
        elif official_status in TERMINAL:
            comparison = "official_only"
        elif shadow_status in TERMINAL:
            comparison = "shadow_only"
        else:
            comparison = "not_due" if at and now < at + timedelta(hours=3) else "both_pending"
        comparisons.append(dict(pick=sha256(signal.encode()).hexdigest(), kickoff=at.isoformat() if at else None,
                                official_status=official_status, official_saves=official_saves,
                                shadow_status=shadow_status, shadow_saves=shadow_saves, shadow_source=source,
                                shadow_reason=reason, comparison=comparison))
    return comparisons


def summarize(runs):
    observations = defaultdict(list)
    for report in runs:
        for row in report["rows"]:
            observations[row["pick"]].append(row)
    categories = Counter()
    reasons = Counter()
    later_differences = 0
    for rows in observations.values():
        paired = [row for row in rows if row["comparison"] in ("agree", "different")]
        if paired:
            categories[paired[0]["comparison"]] += 1
            later_differences += any(r["comparison"] == "different" for r in paired[1:])
        else:
            categories[rows[-1]["comparison"]] += 1
            reason = rows[-1].get("shadow_reason")
            if reason:
                reasons[reason] += 1
    comparable = categories["agree"] + categories["different"]
    return dict(picks_observed=len(observations), comparable=comparable,
                agreement=categories["agree"]/comparable if comparable else None,
                outcomes=dict(categories), picks_with_later_differences=later_differences,
                unpaired_reasons=dict(reasons))


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def archived_espn_check(root):
    """Use the same validated archived ESPN counts as an independent check."""
    from football_settlement_evidence import archived_keeper
    from requests import RequestException
    from skyline_store import fetch
    from soccer_data_feed import Pending
    try:
        payload = (fetch(root) or {}).get("payload", {})
        fixtures = (payload.get("keeper_source_comparison", {}).get("archive", {}).get("fixtures", {}))
        records = [versions[-1] for versions in fixtures.values() if versions]
    except (RequestException, ValueError, KeyError, TypeError, AttributeError):
        records = []

    def check(row):
        try:
            # The archived validator returns a count only where ESPN matched
            # the correct final fixture, side, contract and recorded player.
            return archived_keeper(row, records, stamp(row.get("kickoff_at")))
        except (Pending, ValueError, KeyError, TypeError):
            return None

    return check


def main():
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command",required=True)
    audit = sub.add_parser("compare")
    for name in ("before", "after", "out"):
        audit.add_argument("--"+name, type=Path, required=True)
    tally = sub.add_parser("summarize")
    tally.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    if args.command == "summarize":
        runs = sorted((json.loads(p.read_text(encoding="utf-8")) for p in args.reports), key=lambda x:x["observed_at"])
        print(json.dumps(summarize(runs),indent=2))
        return
    root = Path.cwd()
    sys.path.insert(0, str(root / "scripts"))
    from football_count_results import count_result_index, exact_result
    quote_issue = runpy.run_path(str(root/"scripts/goalkeeper-saves-settle.py"))["recorded_quote_issue"]
    now = datetime.now(timezone.utc)
    comparisons = compare(rows(args.before), rows(args.after), count_result_index(root, now), now,
                          exact_result, quote_issue, espn_check=archived_espn_check(root))
    artifact = dict(version=1, observed_at=now.isoformat(), rows=comparisons)
    args.out.write_text(json.dumps(artifact,indent=2)+"\n",encoding="utf-8")
    for item in comparisons:
        print(f"GK v1 shadow {item['pick'][:16]} | official {item['official_status']} ({item['official_saves']})"
              f" | shadow {item['shadow_status']} ({item['shadow_saves']}) | {item['comparison']}"
              + (f" | {item['shadow_reason']}" if item["shadow_reason"] else ""))
    print("GK v1 shadow summary " + json.dumps(summarize([artifact]),sort_keys=True))


if __name__ == "__main__":
    main()
