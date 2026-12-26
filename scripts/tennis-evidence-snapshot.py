#!/usr/bin/env python3

"""Persist one compact snapshot of local tennis evidence for hosted reports.



The Windows tennis pipelines own the prospective ledgers. GitHub's weekly

runner cannot see ignored local CSVs, so treating missing files as zero creates

false reports. This script summarizes those ledgers and transports the bounded

monitor files in one row; it never uploads raw OnCourt histories and skips

unchanged payloads.

"""



from __future__ import annotations



import argparse

import hashlib

import importlib.util

import json

import os

import sys

import re

import time

import urllib.error

import urllib.request

import urllib.parse

from datetime import UTC, datetime

from pathlib import Path

from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from admin_monitor_bundle import build_admin_bundle

from tennis_monitor_integrity import build_integrity
from tennis_match_shape_integrity import report_with_health
from frozen_paper_common import read_report as frozen_paper_report

from tennis_provisional_performance import provisional_summary





ROOT = Path(__file__).resolve().parents[1]

REPORT_SCRIPT = ROOT / "scripts" / "weekly-research-report.py"

DEFAULT_OUTPUT = ROOT / "data" / "tennis-props" / "tennis-evidence-snapshot.json"

DEFAULT_SNAPSHOT_KEY = "tennis_evidence_v1"

SNAPSHOT_TABLE = "goalscorer_live_snapshot"

SCHEMA_VERSION = 3

MONITOR_MANIFEST = ROOT / "data" / "tennis-props" / "monitor-file-manifest.json"

MAX_MONITOR_FILE_BYTES = 2 * 1024 * 1024

MAX_MONITOR_BUNDLE_BYTES = 6 * 1024 * 1024

VOLATILE_HASH_KEYS = {"age_days", "checked_at", "created_at", "generated_at", "updated_at"}





def load_env_files() -> None:

    for name in (".env.local", "env.local"):

        path = ROOT / name

        if not path.exists():

            continue

        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():

            line = raw_line.strip()

            if not line or line.startswith("#") or "=" not in line:

                continue

            key, value = line.split("=", 1)

            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))





def load_report_module() -> Any:

    spec = importlib.util.spec_from_file_location("weekly_research_report_snapshot", REPORT_SCRIPT)

    if spec is None or spec.loader is None:

        raise RuntimeError(f"Unable to load {REPORT_SCRIPT}")

    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    return module





def source_metadata(module: Any) -> dict[str, dict[str, Any]]:

    paths = {

        "gap_report": module.TENNIS_GAP_REPORT,

        "props_v3": module.TENNIS_PROPS_V3_LOCAL_JSON,

        "props_v4": module.TENNIS_PROPS_V4_JSON,

        "market_observations": module.TENNIS_PROPS_OBSERVATIONS,

        "shadow_signals": module.TENNIS_PROPS_SHADOW_SIGNALS,

        "pipeline_health": module.TENNIS_PROPS_PIPELINE_HEALTH,

        "break_point_feature_audit": ROOT / "data/tennis-props/experiments/break-point-feature-audit.json",

        "venue_factors": module.TENNIS_VENUE_ACE_FACTORS,

        "venue_observations": module.TENNIS_VENUE_ACE_V1_OBSERVATIONS,

        "most_aces_forecast": module.TENNIS_MOST_ACES_FORECAST_JSON,

        "most_aces_observations": module.TENNIS_MOST_ACES_OBSERVATIONS,

    }

    paths.update(

        {f"lane_{name}": path for name, path in module.TENNIS_LANE_FILES.items()}

    )

    paths.update(

        {f"lane_clv_{name}": path for name, path in module.TENNIS_CLV_FILES.items()}

    )

    output: dict[str, dict[str, Any]] = {}

    for name, path in paths.items():

        exists = path.exists()

        output[name] = {

            "path": module.display_path(path),

            "exists": exists,

            "size_bytes": path.stat().st_size if exists else 0,

            "modified_at": (

                datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)

                .replace(microsecond=0)

                .isoformat()

                .replace("+00:00", "Z")

                if exists

                else ""

            ),

        }

    return output





def stable_hash_value(value: Any) -> Any:

    """Remove wall-clock fields while retaining every evidence value and source mtime."""

    if isinstance(value, dict):

        return {

            key: stable_hash_value(item)

            for key, item in value.items()

            if key not in VOLATILE_HASH_KEYS

        }

    if isinstance(value, list):

        return [stable_hash_value(item) for item in value]

    return value





def build_monitor_files(root: Path | None = None) -> dict[str, Any]:

    """Export only manifest allowlisted page inputs; preserve exact file contents.



    Dated discovery uses canonical names, never challenger comparisons or old

    capture histories. Size/read failures remain explicit missing coverage.

    """

    root = root or ROOT

    manifest = json.loads(MONITOR_MANIFEST.read_text(encoding="utf-8"))

    paths = set(manifest["files"])

    missing_groups: list[str] = []

    latest_by_prefix: dict[str, str] = {}

    for group in manifest["dated_files"]:

        directory = root / group["directory"]

        pattern = re.compile(re.escape(group["prefix"]) + r"-\d{4}-\d{2}-\d{2}\.csv$")

        candidates = sorted(path.name for path in directory.glob("*.csv") if pattern.fullmatch(path.name))

        if candidates:

            selected = f"{group['directory']}/{candidates[-1]}"

            paths.add(selected)

            latest_by_prefix[group["prefix"]] = selected

        else:

            missing_groups.append(f"{group['directory']}/{group['prefix']}-YYYY-MM-DD.csv")

    required = set(manifest["required_files"])

    captures = [latest_by_prefix[prefix] for prefix in ("bet365-lines", "tennis-props-lines") if prefix in latest_by_prefix]

    if captures:

        selected_capture = max(captures, key=lambda name: (name[-14:-4], "tennis-props-lines-" in name))

        capture_date = selected_capture[-14:-4]

        selected_comparison = f"data/tennis-props/comparison-{capture_date}.csv"

        paths.add(selected_comparison)

        required.update([selected_capture, selected_comparison])

    # A health report can refer to an earlier capture generation. Preserve its

    # bounded pair too so readers can diagnose a mismatch, without exporting

    # arbitrary paths supplied by the report.

    try:

        health = json.loads((root / "data/tennis-props/pipeline-health.json").read_text(encoding="utf-8-sig"))

        if not isinstance(health, dict):

            health = {}

    except (OSError, UnicodeError, json.JSONDecodeError):

        health = {}

    health_paths: set[str] = set()

    for field in ("lines_file", "comparison_file"):

        name = str(health.get(field) or "").replace("\\", "/").rsplit("/", 1)[-1]

        for group in manifest["dated_files"]:

            if re.fullmatch(re.escape(group["prefix"]) + r"-\d{4}-\d{2}-\d{2}\.csv", name):

                health_paths.add(f"{group['directory']}/{name}")

    paths.update(health_paths)

    files: dict[str, dict[str, Any]] = {}

    omitted: dict[str, str] = {}

    total = 0

    # Keep required decision inputs first if the optional research ledgers grow.

    ordered = sorted(paths, key=lambda name: (0 if name in required else 1 if name in health_paths else 2, name))

    for relative in ordered:

        target = root / relative

        if not target.resolve().is_relative_to(root.resolve()):

            omitted[relative] = "outside_monitor_root"

            continue

        try:

            before = target.stat()

            if before.st_size > MAX_MONITOR_FILE_BYTES:

                omitted[relative] = "file_size_limit"

                continue

            raw = target.read_bytes()

            after = target.stat()

            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):

                omitted[relative] = "changed_during_snapshot"

                continue

            content = raw.decode("utf-8-sig")

            if total + len(raw) > MAX_MONITOR_BUNDLE_BYTES:

                omitted[relative] = "bundle_size_limit"

                continue

            files[relative] = {"content": content, "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

            total += len(raw)

        except (OSError, UnicodeError):

            omitted[relative] = "missing_or_unreadable"

    missing_required = sorted(name for name in required if name not in files)

    return {

        "files": files,

        "monitor_bundle": {

            "manifest_version": manifest["schema_version"],

            "file_count": len(files),

            "size_bytes": total,

            "omitted_files": omitted,

            "missing_required_files": missing_required,

            "missing_dated_groups": missing_groups,

            "status": "REQUIRED_INPUTS_MISSING" if missing_required else "AVAILABLE",

        },

    }





def build_snapshot() -> dict[str, Any]:
    from tennis_nonplay_reconcile import load_report, SCOUT, DF

    module = load_report_module()

    monitor = build_monitor_files()

    def monitor_json(relative: str) -> dict[str, Any]:

        try:

            value = json.loads(monitor["files"].get(relative, {}).get("content", ""))

            return value if isinstance(value, dict) else {}

        except json.JSONDecodeError:

            return {}

    tennis_model_evidence = module.tennis_model_evidence_summary()

    tennis_model_evidence.setdefault("lanes", {}).update(provisional_summary(ROOT))

    from tennis_input_health import summary as input_health_summary

    from tennis_runtime_health import summary as runtime_summary, overlay_feed_health
    runtime = runtime_summary(ROOT)
    # Save the refresh freshness first: the input rows read refresh-freshness.json (e.g. player
    # profiles), so building them first showed the previous run's times (19 Dec).
    from tennis_refresh_freshness import summary as freshness_summary
    freshness=freshness_summary(ROOT,include_delivery=False)
    try:
        freshness_path=ROOT/'data/tennis-input-health/refresh-freshness.json'
        if read_json(freshness_path)!=freshness:write_json(freshness_path,freshness)
    except OSError:
        freshness={**freshness,'state':'CHECK_REQUIRED','issues':freshness.get('issues',[])+['Local freshness report could not be saved; other Monitor data remains available.']}
    from tennis_input_freshness import VERSION as FRESHNESS_VERSION, write_local as write_input_freshness
    try:
        input_freshness = write_input_freshness(ROOT)
    except Exception as exc:
        input_freshness = {"version": FRESHNESS_VERSION, "state": "CHECK_FAILED", "error_type": type(exc).__name__}
    from tennis_opponent_return_reporting import section as opponent_return_section
    from tennis_masters_handicap_reporting import section as masters_section
    sections = {
        "tennis_input_freshness": input_freshness,
        "tennis_refresh_freshness": freshness,
        "tennis_runtime_health": runtime,

        "tennis_input_health": input_health_summary(module.load_json(ROOT / "data/tennis-input-health/status.json")),

        "tennis_ml_gap_guard": module.ml_gap_guard_summary(),

        # The Windows pipeline owns the current lane ledgers. Hosted copies can

        # lag for months, so transport their compact summaries with the other

        # local evidence instead of reconstructing them on GitHub.

        "tennis_model_evidence": tennis_model_evidence,

        "tennis_monitor_integrity": build_integrity(ROOT),

        "tennis_props_v3": module.tennis_props_v3_snapshot(),

        "tennis_ace_compass": module.load_json(ROOT / "data/tennis-props/shadow/ace-compass-v1/report.json"),

        "tennis_opponent_return": opponent_return_section(ROOT),
        "tennis_masters_handicap": masters_section(ROOT),
        "tennis_indoor_expansion": module.load_json(ROOT / "data/tennis-ml-research/indoor-expansion-v1/report.json"),
        "tennis_indoor_paper": module.load_json(ROOT / "data/tennis-ml-research/indoor-scout-v1/report.json"),

        "tennis_elo_rebuild": module.load_json(ROOT / "data/tennis-elo-rebuild/report.json"),

        "tennis_sisal_5050": module.load_json(ROOT / "data/tennis-props/shadow/sisal-5050-v1/report.json"),

        "tennis_breakpoint_quote_evidence": module.load_json(ROOT / "data/tennis-break-points/evidence-v1/report.json"),
        "tennis_breakpoint_c": module.load_json(ROOT / "data/tennis-break-points/forward-c-v1/report.json"),

        "tennis_match_shape": {**report_with_health(ROOT), "exploratory": frozen_paper_report(ROOT, "data/tennis-ml-research/match-shape-v1/j1-exploratory-v1")},

        "tennis_rate_trend": module.rate_trend_summary(),

        "tennis_full_refresh": module.full_refresh_summary(),

        "tennis_context_forward": module.load_json(ROOT / "data/tennis-ml-research/context-forward-v1/report.json"),

        "tennis_hardcourt_scout": load_report(ROOT, SCOUT),
        "challenger_qualifying_source": module.load_json(ROOT / "data/tennis-ml-research/challenger-qualifying-source-v1/report.json"),

        "tennis_astrissimo": module.load_json(ROOT / "data/tennis-ml-research/astrissimo-v1/report.json"),

        "tennis_props_v4": module.load_json(module.TENNIS_PROPS_V4_JSON),

        "tennis_venue_ace_factor_v1": module.venue_ace_factor_v1_summary(),

        "tennis_most_aces_forecast": module.load_json(module.TENNIS_MOST_ACES_FORECAST_JSON),

        "tennis_most_aces_prices": module.most_aces_price_summary(),
        "tennis_most_aces_reference": module.load_json(ROOT / "data/tennis-props/shadow/most-aces-fixed-reference-v1/report.json"),
        "tennis_most_aces_single": module.load_json(ROOT / "data/tennis-props/shadow/most-aces-single-book-v1/report.json"),

        "tennis_most_df": load_report(ROOT, DF),

        "tennis_props_market_benchmark": module.tennis_props_market_benchmark(),

        "tennis_props_shadow_decision": module.tennis_props_shadow_decision(),

        "tennis_props_pipeline_health": overlay_feed_health(monitor_json("data/tennis-props/pipeline-health.json"), runtime),

        "tennis_props_feature_audit": monitor_json("data/tennis-props/experiments/break-point-feature-audit.json"),

    }

    # A pending destination approval must also apply to unattended daily uploads.

    if (ROOT / "data/tennis-props/shadow/full-refresh-v1/upload-approval-pending.json").exists():

        sections.pop("tennis_full_refresh", None)

        for name in list(monitor["files"]):

            if name.startswith("data/tennis-props/shadow/full-refresh-v1/"):

                monitor["files"].pop(name)

                monitor["monitor_bundle"]["omitted_files"][name] = "destination_approval_pending"

        monitor["monitor_bundle"]["file_count"] = len(monitor["files"])

        monitor["monitor_bundle"]["size_bytes"] = sum(v["size_bytes"] for v in monitor["files"].values())

    admin_bundle=build_admin_bundle(ROOT, sections)
    # Production's menu is a build-time catalogue. Put the new diagnostic in
    # its existing input-health report so it is visible without a site release.
    enrich_freshness_report(admin_bundle,freshness)
    stable = {

        **admin_bundle,

        "schema_version": SCHEMA_VERSION,

        "source": "windows_local_tennis_pipeline",

        "source_files": source_metadata(module),

        "sections": sections,

        **monitor,

    }

    payload_hash = hashlib.sha256(

        json.dumps(stable_hash_value(stable), ensure_ascii=False, sort_keys=True).encode("utf-8")

    ).hexdigest()

    return {

        **stable,

        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),

        "payload_hash": payload_hash,

    }





def enrich_freshness_report(bundle: dict, freshness: dict) -> None:
    ident='tennis-input-health'
    raw=bundle.get('admin_files',{}).get(ident)
    if not isinstance(raw,str):
        bundle['freshness_report_enrichment']='source_missing';return
    try:report=json.loads(raw)
    except ValueError:
        bundle['freshness_report_enrichment']='source_unreadable';return
    if not isinstance(report,dict):
        bundle['freshness_report_enrichment']='source_not_object';return
    report={'refresh_freshness':freshness,**{k:v for k,v in report.items() if k!='refresh_freshness'}}
    content=json.dumps(report,ensure_ascii=False,indent=2)+'\n'
    growth=len(content.encode())-len(raw.encode())
    if len(content.encode())>4*1024*1024 or bundle.get('admin_bundle_bytes',0)+growth>12*1024*1024:
        bundle['freshness_report_enrichment']='excluded_size_guard';return
    bundle['admin_files'][ident]=content
    bundle['admin_bundle_bytes']=bundle.get('admin_bundle_bytes',0)+growth
    for entry in bundle.get('admin_manifest',[]):
        if entry.get('id')==ident:
            entry.update(source_sha256=entry.get('sha256'),source_modified_at=entry.get('modified_at'),
                         sha256=hashlib.sha256(content.encode()).hexdigest(),size_bytes=len(content.encode()),
                         display_enrichment='verified-refresh-chain-v1')

def read_json(path: Path) -> dict[str, Any]:

    if not path.exists():

        return {}

    try:

        payload = json.loads(path.read_text(encoding="utf-8"))

        return payload if isinstance(payload, dict) else {}

    except (OSError, json.JSONDecodeError):

        return {}





def write_json(path: Path, payload: dict[str, Any]) -> None:

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")

    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    temporary.replace(path)





def snapshot_is_private(base: str, snapshot_key: str, timeout: float = 8) -> bool:

    """Fail closed if the public website key can read private research evidence."""

    anon = os.environ.get("NEXT_PUBLIC_SUPABASE_ANON_KEY") or ""

    if snapshot_key != DEFAULT_SNAPSHOT_KEY or not anon:

        print("WARNING: private snapshot check requires the canonical key and public read credential.")

        return False

    query = urllib.parse.urlencode({"snapshot_key": f"eq.{snapshot_key}", "select": "snapshot_key", "limit": "1"})

    request = urllib.request.Request(

        f"{base}/rest/v1/{SNAPSHOT_TABLE}?{query}",

        headers={"apikey": anon, "Authorization": f"Bearer {anon}"},

    )

    try:

        with urllib.request.urlopen(request, timeout=timeout) as response:

            rows = json.load(response)

        if rows == []:

            return True

        print("WARNING: private snapshot upload blocked: public read access detected.")

    except (urllib.error.URLError, TimeoutError, ValueError):

        print("WARNING: private snapshot upload blocked: privacy could not be verified.")

    return False





def upload_snapshot(snapshot_key: str, payload: dict[str, Any], *, deadline: float | None = None) -> bool:

    load_env_files()

    base = (os.environ.get("NEXT_PUBLIC_SUPABASE_URL") or os.environ.get("SUPABASE_URL") or "").rstrip("/")

    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY") or ""

    if not base or not key:

        print("WARNING: tennis evidence snapshot upload skipped; Supabase credentials are missing.")

        return False



    deadline = deadline if deadline is not None else time.monotonic() + 70
    if deadline - time.monotonic() <= 0:
        print("WARNING: private snapshot upload budget exhausted before privacy check.", flush=True)
        return False
    if not snapshot_is_private(base, snapshot_key, min(8, deadline - time.monotonic())):

        return False



    body = json.dumps(

        [

            {

                "snapshot_key": snapshot_key,

                "updated_at": payload["generated_at"],

                "payload": payload,

            }

        ]

    ).encode("utf-8")

    request = urllib.request.Request(

        f"{base}/rest/v1/{SNAPSHOT_TABLE}?on_conflict=snapshot_key",

        data=body,

        headers={

            "apikey": key,

            "Authorization": f"Bearer {key}",

            "Content-Type": "application/json",

            "Prefer": "resolution=merge-duplicates,return=minimal",

        },

        method="POST",

    )

    error = ""

    for attempt in range(1, 4):

        try:

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("private snapshot upload deadline reached")
            print(f"Private Monitor upload attempt {attempt}/3", flush=True)
            with urllib.request.urlopen(request, timeout=min(15, remaining)) as response:

                response.read()

            if verify_uploaded_snapshot(base, key, snapshot_key, payload, deadline):
                return True
            error = "hosted snapshot hash/timestamp readback did not match"

        except urllib.error.HTTPError as exc:

            error = f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:300]}"

            if 400 <= exc.code < 500 and exc.code != 429:

                break

        except (urllib.error.URLError, TimeoutError) as exc:

            error = str(exc)

        if attempt < 3:

            remaining = deadline - time.monotonic()
            if remaining <= 0: break
            time.sleep(min(2**attempt, remaining))

    print(f"WARNING: tennis evidence snapshot upload failed after retries: {error}")

    return False





def refresh_saved_report(lane: str) -> None:
    """Existing history work; never run as part of snapshot transport."""
    if lane == 'indoor':
        from tennis_indoor_expansion import refresh as refresh_expansion
        refresh_expansion(ROOT)
        from tennis_indoor_paper import refresh
    elif lane == 'match-shape':
        from tennis_match_shape_collect import refresh_saved as refresh
    elif lane == 'first-return':
        from tennis_first_return_paper import summarize as refresh
    else:
        raise ValueError('unknown paper report')
    if lane == 'first-return':
        try:
            from tennis_masters_handicap_paper import automatic as masters_paper
            masters_paper(ROOT, capture_prices=False)
        except Exception as exc:
            print("Hard Masters paper check unavailable:", type(exc).__name__)
        try:
            from tennis_opponent_return_settlement_review import settle_and_review
            settle_and_review(ROOT)
        except Exception as exc:
            print("Opponent-return paper settlement unavailable:", type(exc).__name__)
    started = time.monotonic()
    refresh(ROOT)
    print(f"Paper report refreshed: {lane} ({time.monotonic()-started:.1f}s)", flush=True)


def verify_uploaded_snapshot(base, key, snapshot_key, payload, deadline):
    """A local file or HTTP success alone is not proof the hosted row is current."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    query = urllib.parse.urlencode({
        'snapshot_key': f'eq.{snapshot_key}',
        'select': 'snapshot_key,updated_at,payload_hash:payload->>payload_hash,generated_at:payload->>generated_at',
        'limit': '1',
    })
    request = urllib.request.Request(f'{base}/rest/v1/{SNAPSHOT_TABLE}?{query}',
        headers={'apikey': key, 'Authorization': f'Bearer {key}'})
    with urllib.request.urlopen(request, timeout=min(8, remaining)) as response:
        rows = json.load(response)
    return (isinstance(rows, list) and len(rows) == 1
        and rows[0].get('snapshot_key') == snapshot_key
        and rows[0].get('payload_hash') == payload.get('payload_hash')
        and rows[0].get('generated_at') == payload.get('generated_at'))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(DEFAULT_OUTPUT))
    parser.add_argument('--snapshot-key', default=DEFAULT_SNAPSHOT_KEY)
    parser.add_argument('--supabase', action='store_true')
    parser.add_argument('--refresh-report', choices=('indoor', 'match-shape', 'first-return'))
    args = parser.parse_args()
    if args.refresh_report:
        if args.supabase:
            parser.error('--refresh-report and --supabase must run separately')
        refresh_saved_report(args.refresh_report)
        return 0
    started = time.monotonic()
    deadline = started + 105  # leave room below existing 120-second caller limit
    output = Path(args.output)
    status_path = output.with_name('tennis-evidence-upload-status.json')
    previous_status=read_json(status_path)
    last_verified_at=previous_status.get('last_verified_at') or (previous_status.get('checked_at') if previous_status.get('phase')=='verified' else None)
    def status(phase, **details):
        nonlocal last_verified_at
        if phase=='verified':last_verified_at=datetime.now(UTC).isoformat()
        write_json(status_path, dict(phase=phase,
            last_verified_at=last_verified_at,run_id=os.environ.get('TENNIS_RUNTIME_RUN_ID'),
            checked_at=datetime.now(UTC).isoformat(), seconds=round(time.monotonic()-started, 3), **details))
        print(f'Private Monitor: {phase} ({time.monotonic()-started:.1f}s)', flush=True)
    status('building')
    try:
        previous = read_json(output)
        payload = build_snapshot()
        uploaded_hash = previous.get('last_uploaded_payload_hash')
        if uploaded_hash:
            payload['last_uploaded_payload_hash'] = uploaded_hash
        write_json(output, payload)
        status('built', payload_hash=payload['payload_hash'],
            generated_at=payload['generated_at'], file_count=len(payload.get('files', {})),
            admin_file_count=len(payload.get('admin_files', {})))
        print(f"Tennis evidence snapshot: {len(payload['sections'])} sections, hash={payload['payload_hash'][:12]}", flush=True)
        if args.supabase:
            if uploaded_hash == payload['payload_hash']:
                status('unchanged', payload_hash=uploaded_hash)
                print('Supabase upload skipped: evidence payload is unchanged.', flush=True)
            else:
                status('uploading', payload_hash=payload['payload_hash'])
                if not upload_snapshot(args.snapshot_key, payload, deadline=deadline):
                    status('upload_failed', payload_hash=payload['payload_hash'])
                    return 1
                payload['last_uploaded_payload_hash'] = payload['payload_hash']
                write_json(output, payload)
                status('verified', payload_hash=payload['payload_hash'], generated_at=payload['generated_at'])
                print(f"Uploaded and verified tennis evidence snapshot '{args.snapshot_key}'.", flush=True)
        return 0
    except Exception as exc:
        status('failed', error_type=type(exc).__name__)
        raise


if __name__ == "__main__":

    raise SystemExit(main())

