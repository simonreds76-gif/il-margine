"""Local, exact-fixture count evidence. Never changes a forecast or its odds."""
from __future__ import annotations
import json
from hashlib import sha256
import math
import os
import csv
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from football_team_names import football_form_team_key as key
from football_count_source_policy import decide_counts, exact_source_record, METRICS, choose_keepers

def stamp(value):
    try:
        dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError,TypeError):return None

def identity(row):
    return (row.get('match_date') or row.get('date'),row.get('league'),key(row.get('home_team')),key(row.get('away_team')))

def count(value):
    try:
        x=float(value)
        return int(x) if math.isfinite(x) and x>=0 and x.is_integer() else None
    except (ValueError,TypeError):return None

def verified_base_index(root: Path, now: datetime):
    """Only reciprocal, completed provider results; never forecasts or xG counts."""
    path=root/'data/football-form/team-match-base.csv'
    if not path.exists():return {}
    grouped=defaultdict(list)
    with path.open(encoding='utf-8-sig',newline='') as handle:
        for row in csv.DictReader(handle):
            if row.get('match_source') in {'football-data','fotmob_verified_fulltime'}:
                grouped[identity(row)].append(row)
    result={}
    for ident,rows in grouped.items():
        home=[r for r in rows if r.get('venue')=='home' and key(r['team'])==ident[2] and key(r['opponent'])==ident[3]]
        away=[r for r in rows if r.get('venue')=='away' and key(r['team'])==ident[3] and key(r['opponent'])==ident[2]]
        if len(home)!=1 or len(away)!=1:continue
        h,a=home[0],away[0];item={};conflict=False
        for metric in ('shots','corners'):
            values=[count(r.get(f'{metric}_{s}')) for r,s in [(h,'for'),(a,'against'),(a,'for'),(h,'against')]]
            if any(v is None for v in values):continue
            if values[0]!=values[1] or values[2]!=values[3]:conflict=True;break
            item.update({f'home_{metric}':values[0],f'away_{metric}':values[2]})
            if metric=='corners':item['total_corners']=values[0]+values[2]
        if conflict or not item:continue
        result[ident]=dict(item,home_team=h['team'],away_team=a['team'],source=h['match_source'],
            observed_at=now.isoformat(),evidence_path=str(path.relative_to(root)))
    return result

def verified_supplement_index(root: Path, now: datetime):
    form = root / "data/football-form"
    supplement = form / "count-input-supplement.json"
    receipt = form / "count-input-completed-check.json"
    if not supplement.is_file() or not receipt.is_file():
        return {}
    try:
        blocks = json.loads(receipt.read_text(encoding="utf-8-sig"))["leagues"]
        records = json.loads(supplement.read_text(encoding="utf-8-sig"))
    except (ValueError, KeyError):
        return {}
    events = {(league, str(f["event_id"])): f
              for league, block in blocks.items() if block.get("status") == "VERIFIED"
              for f in block.get("completed", [])}
    results = {}
    ambiguous = set()
    for record in records.values():
        rows = record.get("rows") or []
        if len(rows) != 2 or any(row.get("match_source") != "espn_verified_fulltime" for row in rows):
            continue
        sides = {row.get("venue"): row for row in rows}
        if set(sides) != {"home", "away"}:
            continue
        home, away = sides["home"], sides["away"]
        fixture = events.get((home.get("league"), str(record.get("espn_event_id"))))
        if not fixture:
            continue
        ident = identity(fixture)
        kickoff, observed = stamp(fixture.get("kickoff")), stamp(record.get("observed_at"))
        if (not kickoff or not observed or not kickoff + timedelta(hours=3) <= observed <= now
                or ident[0] != kickoff.date().isoformat() or any(identity(row) != ident for row in rows)):
            continue
        if (key(home.get("team")) != ident[2] or key(home.get("opponent")) != ident[3]
                or key(away.get("team")) != ident[3] or key(away.get("opponent")) != ident[2]):
            continue
        if any(count(row.get("goals_for")) != fixture[side + "_goals"]
               or count(row.get("goals_against")) != fixture[opposite + "_goals"]
               for side, opposite, row in (("home", "away", home), ("away", "home", away))):
            continue
        evidence = {}
        for metric in ("shots", "corners"):
            h, a = count(home.get(metric + "_for")), count(away.get(metric + "_for"))
            if h is not None and a is not None and h == count(away.get(metric + "_against")) and a == count(home.get(metric + "_against")):
                evidence.update({f"home_{metric}": h, f"away_{metric}": a})
                if metric == "corners":
                    evidence["total_corners"] = h + a
        if not evidence:
            continue
        if ident in results:
            ambiguous.add(ident)
        results[ident] = dict(evidence, source="espn_verified_fulltime",
                              home_team=fixture["home_team"], away_team=fixture["away_team"],
                              observed_at=observed.isoformat(), fixture_kickoff=kickoff.isoformat(),
                              evidence_path=str(supplement.relative_to(root)))
    return {ident: item for ident, item in results.items() if ident not in ambiguous}


def count_result_index(root: Path, now: datetime):
    """Produce settlement facts only from verified private-feed or PitchAPI receipts."""
    file = os.environ.get("FOOTBALL_COUNT_SETTLEMENT_FILE")
    if not file:
        return {}
    try:
        payload = json.loads(Path(file).read_text(encoding="utf-8"))
        if payload.get("version") != 1 or not isinstance(payload.get("fixtures"), list):
            return {}
    except (OSError, ValueError, AttributeError):
        return {}
    cross_checks = verified_supplement_index(root, now)
    results, duplicate = {}, set()
    for item in payload["fixtures"]:
        ident = tuple(item.get("fixture") or ())
        kickoff = stamp(item.get("kickoff"))
        if len(ident) != 4 or not kickoff or ident[0] != kickoff.date().isoformat():
            continue
        sources, keeper_sources = {}, {}
        for source in ("private-feed", "pitchapi"):
            record = item.get(source)
            if exact_source_record(record, ident, kickoff, now):
                sources[source] = record.get("counts", {})
                # Named keepers are saved beside the team counts, not inside them.
                keeper_sources[source] = record.get("keepers") or {}
        espn = cross_checks.get(ident, {})
        check = {metric: (espn.get("home_" + metric), espn.get("away_" + metric)) for metric in METRICS} if (
            stamp(espn.get("fixture_kickoff")) == kickoff) else {}
        counts, provenance, pending = decide_counts(sources.get("private-feed", {}), sources.get("pitchapi", {}), check)
        data = dict(home_team=ident[2], away_team=ident[3], fixture_kickoff=kickoff.isoformat(),
                    observed_at=now.isoformat(), pending_counts=pending, count_sources=provenance,
                    source="approved count evidence", evidence_path="verified completed fixture",
                    count_evidence_sha256=sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest())
        data["keepers"], data["keeper_pending"] = choose_keepers(
            keeper_sources.get("private-feed", {}), keeper_sources.get("pitchapi", {}))
        for metric, (home, away) in counts.items():
            data["home_" + metric], data["away_" + metric] = home, away
            if metric == "corners":
                data["total_corners"] = home + away
        if ident in results:
            duplicate.add(ident)
        results[ident] = data
    return {ident: data for ident, data in results.items() if ident not in duplicate}


def exact_result(row, results, now):
    kickoff=stamp(row.get('kickoff_utc') or row.get('kickoff_iso') or row.get('kick_off') or row.get('kickoff_at'))
    result=results.get(identity(row))
    if not kickoff or now<kickoff+timedelta(hours=3) or not result or result.get('conflicting_counts'):return None
    if result.get("fixture_kickoff") and stamp(result["fixture_kickoff"]) != kickoff:
        return None
    observed=stamp(result.get('observed_at'))
    if observed is None or observed<kickoff+timedelta(hours=3) or observed>now:return None
    return result

def has_required_counts(result, required):
    for metric in required:
        if metric == "corners" and count(result.get("total_corners")) is not None:
            continue
        if any(count(result.get(f"{side}_{metric}")) is None for side in ("home", "away")):
            return False
    return True


def waiting_count_results(rows, results, now, metric, *, review_ids=()):
    """Count unresolved selections once their normal settlement window has opened."""
    waiting = Counter()
    for row in rows:
        if str(row.get("result") or "").strip().lower() not in ("", "pending"):
            continue
        kickoff = stamp(row.get("kickoff_utc") or row.get("kickoff_iso") or row.get("kick_off") or row.get("kickoff_at"))
        if not kickoff or now < kickoff + timedelta(hours=3):
            continue
        if row.get("pick_id") in review_ids:
            waiting["bookmaker treatment under review"] += 1
            continue
        ident = identity(row)
        evidence = results.get(ident)
        if evidence is None:
            dates = {(kickoff.date() + timedelta(days=d)).isoformat() for d in (-1, 1)}
            reason = ("result on a different date" if any((d, *ident[1:]) in results for d in dates)
                      else "approved sources missing")
        elif evidence.get("conflicting_counts"):
            reason = "conflicting counts"
        elif not exact_result(row, results, now):
            reason = "no verified post-match result"
        elif not has_required_counts(evidence, [metric]):
            reason = evidence.get("pending_counts", {}).get(metric, f"missing {metric} counts")
        else:
            reason = "selection needs review"
        waiting[reason] += 1
    return dict(sorted(waiting.items()))


def snapshot_index(root: Path, now: datetime):
    """Keep dated evidence, including corrections, without arbitrary +/-day joins."""
    result={}
    for path in sorted((root/'data/results-snapshot').glob('????-??-??.json')):
        payload=json.loads(path.read_text(encoding='utf-8-sig'))
        observed=stamp(payload.get('fetched_at'))
        if observed is None or observed>now:continue
        for league, data in payload.get('leagues',{}).items():
            for fid,row in data.get('fixtures',{}).items():
                parts=fid.split('|')
                if len(parts)!=3 or not row.get('source'):continue
                date,home,away=parts
                if key(row.get('home_team'))!=key(home) or key(row.get('away_team'))!=key(away):continue
                ident=(date,league,key(home),key(away))
                item=dict(row,observed_at=observed.isoformat(),evidence_path=str(path.relative_to(root)))
                if ident not in result or observed>stamp(result[ident]['observed_at']):result[ident]=item
    return result

def paired_result_rows(ledger, base, snapshots, now):
    """Overlay only verified post-match counts, retaining conflicts for the report."""
    output=list(base); audit=[]
    for row in ledger:
        kickoff=stamp(row.get('kickoff_utc')); fixture=snapshots.get(identity(row))
        if kickoff is None or now<kickoff+timedelta(hours=3) or not fixture:continue
        observed=stamp(fixture.get('observed_at'))
        if observed is None or observed<kickoff+timedelta(hours=3):continue
        side='home' if key(row['team'])==key(row['home_team']) else 'away' if key(row['team'])==key(row['away_team']) else None
        actual=count(fixture.get(f'{side}_shots')) if side else None
        if actual is None:continue
        output.append(dict(date=row['match_date'],league=row['league'],home_team=row['home_team'],away_team=row['away_team'],team=row['team'],shots_for=actual))
        audit.append(dict(contract_id=row['contract_id'],actual_team_shots=actual,source=fixture['source'],observed_at=fixture['observed_at'],evidence_path=fixture['evidence_path']))
    return output,audit
