"""Versioned, private football evidence. Consumer reads never contact an upstream API."""
import base64
from datetime import datetime, timezone
import gzip
import hashlib
import json
import re

PREFIX = "match-evidence-v1/"


def daily_receipt_path(day):
    return PREFIX + f"receipts/latest-complete/{day}.json"


def complete_daily_receipt(receipt):
    listed = receipt.get("listed")
    return (receipt.get("mode") == "daily" and type(listed) is int and listed >= 0
            and not receipt.get("invalid") and not str(receipt.get("stop") or "").startswith("football service"))


def save_receipt(store, name, receipt):
    store.put(PREFIX + f"receipts/{name}.json", receipt)
    if not complete_daily_receipt(receipt):
        return
    checked = datetime.fromisoformat(receipt["at"]).astimezone(timezone.utc)
    path = daily_receipt_path(checked.date())
    previous = store.get(path)
    if previous is None or datetime.fromisoformat(previous["at"]) < checked:
        store.put(path, {"receipt": name, "at": receipt["at"]})


def packed(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def load_payload(store, ref):
    if not ref or not re.fullmatch(r"match-evidence-v1/bodies/[0-9a-f]{64}\.json", ref["path"]):
        raise ValueError("Invalid private match reference")
    obj = store.get(ref["path"])
    if not obj or obj.get("encoding") != "gzip+base64":
        raise ValueError("Missing private match body")
    data = gzip.decompress(base64.b64decode(obj["body"], validate=True))
    sha = checksum(data)
    if obj["sha256"] != sha or ref["path"] != PREFIX + "bodies/" + sha + ".json":
        raise ValueError("Private match checksum mismatch")
    return json.loads(data)


def current_path(event):
    return PREFIX + f"fixtures/{int(event)}/current.json"


def save_observation(store, state, family, doc, seen, phase, status):
    """Persist body and immutable transition before replacing the materialised pointer."""
    event = state["fixture"]["id"]
    raw = packed(doc)
    sha = checksum(raw)
    verified = state["resources"].get(family) or {}
    last_attempt = state.get("unverified_rechecks", {}).get(family) or {}
    previous = last_attempt if last_attempt.get("revision") else verified
    path = PREFIX + "bodies/" + sha + ".json"
    unchanged = (path, phase, status) == tuple(previous.get(k) for k in ("path", "phase", "status"))
    if unchanged:
        ref = dict(previous, last_checked=seen)
    else:
        if previous.get("path") != path:
            encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
            store.put(path, {"encoding":"gzip+base64", "sha256":sha, "body":encoded}, replace=False)
        key = checksum(packed([seen, sha, phase, status, previous.get("revision")]))
        rev = PREFIX + f"fixtures/{event}/history/{family}/{key}.json"
        ref = dict(path=path, first_seen=seen, last_checked=seen, phase=phase, status=status, revision=rev)
        store.put(rev, dict(ref, previous=previous.get("revision"), kickoff=state["fixture"]["event_date"]),
                  replace=False)
    state["resources"][family] = ref
    if family == "lineups" and status in ("predicted", "confirmed"):
        stage = state["lineup_stages"].get(status)
        state["lineup_stages"][status] = dict(ref, stage_first_seen=stage["stage_first_seen"] if stage else seen)
    if status in ("incomplete", "unavailable") and verified.get("status") in ("available","confirmed","predicted"):
        state.setdefault("unverified_rechecks", {})[family] = ref
        state["resources"][family] = verified
    elif family in state.get("unverified_rechecks", {}):
        del state["unverified_rechecks"][family]
    store.put(current_path(event), state)
    return ref
