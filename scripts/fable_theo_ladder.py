"""Append source-level Theo ladders alongside the verified forward observations."""

import hashlib
import json
from datetime import datetime

from fable_forward_inputs import document
from fable_forward_store import schema as ledger_schema
from football_prop_names import utc
from football_shots_extract import decimal, hub_kickoff

CAPTURE_KIND = "theo-full-ladder"
MARKETS = {"shots":"shots", "onTargetScoringAttempt":"shots_on_target", "goalkeeperSaves":"goalkeeper_saves"}


def ladder_observations(doc, cutoff):
    if doc["schemaVersion"]!=1 or doc["capture_kind"]!=CAPTURE_KIND:
        raise ValueError("Invalid full-ladder capture header")
    fixture = doc["fixture"]
    kickoff = hub_kickoff(fixture["start"]) or utc(fixture["start"])
    if not kickoff or fixture["id"] is None:
        raise ValueError("Invalid full-ladder fixture")
    start = datetime.fromisoformat(kickoff)
    deadline = datetime.fromisoformat(cutoff)
    completed = {m["marketType"]:utc(m["at"]) for m in doc["markets"] if m["status"]=="done"}
    seen = set()
    for row in doc["rows"]:
        at = utc(row["at"])
        market = MARKETS.get(row["marketType"])
        line = decimal(row["line"])
        side = row["side"]
        if (not market or not at or at!=completed.get(row["marketType"]) or line is None or line<0
                or side not in ("over","under") or not str(row["playerId"]).isdigit()):
            raise ValueError("Invalid full-ladder row")
        captured = datetime.fromisoformat(at)
        offset = (captured-start).total_seconds()/60
        if not -60<=offset<=-40:
            raise ValueError("Full-ladder read is outside the capture window")
        if captured>deadline:
            continue
        fixture_id, player = str(fixture["id"]),str(row["playerId"])
        contract = (fixture_id,kickoff,player,market,line,side)
        if contract in seen:
            raise ValueError("Duplicate full-ladder contract")
        seen.add(contract)
        key = hashlib.sha256(json.dumps((CAPTURE_KIND,*contract),separators=(",",":")).encode()).hexdigest()
        yield dict(row,key=key,date=kickoff[:10],capture_kind=CAPTURE_KIND,kind="theo-ladder",source_event=fixture_id,
                   source_player=player,market=market,line=line,side=side,captured_at=at,kickoff=kickoff,
                   offset_minutes=offset, fixture_context=fixture)


def read_ladder(value, first, last, cutoff):
    rows, errors = [], {}
    for file in sorted((value/"theo-full-ladder").glob("*/theo-full-ladder-*.json.gz")):
        try:
            entries = list(ladder_observations(document(file),cutoff))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
            errors[str(file)]=str(error)
            continue
        rows.extend(r for r in entries if first<=r["date"]<=last)
    return rows,errors


def append_ladder(db, rows):
    # Install the view on old forward databases without rewriting their immutable observations.
    db.execute("begin immediate")
    try:
        db.execute("create table if not exists theo_full_ladder (key text primary key, payload text not null)")
        for operation in ("update","delete"):
            db.execute(f"""create trigger if not exists retain_ladder_{operation} before {operation} on theo_full_ladder
                           begin select raise(abort, 'Full-ladder records are append-only'); end""")
        # The research view joins this table to the stored quotes; it is rebuilt here only if its text is out of date.
        ledger_schema(db)
        added = conflicts = 0
        for row in rows:
            payload = json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(",",":"))
            previous = db.execute("select payload from theo_full_ladder where key=?",(row["key"],)).fetchone()
            if previous:
                conflicts += previous[0]!=payload
            else:
                db.execute("insert into theo_full_ladder(key,payload) values (?,?)",(row["key"],payload))
                added += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return added,conflicts
