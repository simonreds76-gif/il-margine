"""Publish the daily public profile and scorer projections with a manifest-last commit."""
import argparse
import base64
import gzip
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
import re
import time

import requests
from hosted_match_store import PREFIX, complete_daily_receipt, daily_receipt_path
from lab_public_profiles import run_profiles, stamp
from lab_public_offers import get_offers
from soccer_data_feed import PrivateStore, dt
from statshub_daily_io import Provider, Store

BASE="https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/fair-odds-lab/"
STATE="fair-odds-lab/season-publication-v1.json"
MANIFEST="research/manifest.json"


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")


def read_public(path):
    response=requests.get(BASE+path,params={"version":datetime.now(timezone.utc).timestamp()},timeout=(5,20),allow_redirects=False)
    response.raise_for_status()
    return response.json()


def public_manifest():
    try:
        return read_public(MANIFEST)
    except requests.HTTPError as error:
        if error.response.status_code==404:return {}
        raise


def verify_manifest(expected):
    # The edge may keep a previous object (including a cached 404) until its TTL expires.
    for pause in (0, 2, 4, 8, 16, 32, 18):
        if pause:time.sleep(pause)
        if public_manifest()==expected:return
    raise ValueError("Public manifest propagation not verified")


def put_public(path,body):
    from vercel.blob.sync import put_blob
    result=put_blob("fair-odds-lab/"+path,body,access="public",content_type="application/json",
                    allow_overwrite=True,add_random_suffix=False,
                    cache_control_max_age=60 if path==MANIFEST else 31536000)
    url=result.get("url") if isinstance(result,dict) else getattr(result,"url",None)
    if url!=BASE+path:raise ValueError("Unexpected public artifact path")


def content_artifact(stem, value, previous, write):
    body=encode(value)
    digest=hashlib.sha256(body).hexdigest()
    path=f"research/{stem}{digest}.json"
    if previous!=path and write:put_public(path,body)
    return path


def load_state(store):
    saved=store.get(STATE)
    if saved is None:return {}
    body=gzip.decompress(base64.b64decode(saved["body"],validate=True))
    if hashlib.sha256(body).hexdigest()!=saved["sha256"]:raise ValueError("Private projection checksum mismatch")
    return json.loads(body)


def save_state(store,state):
    data=encode(state)
    store.put(STATE,dict(sha256=hashlib.sha256(data).hexdigest(),body=base64.b64encode(gzip.compress(data,mtime=0)).decode("ascii")))


def archive_receipt_for(store, name):
    """Return the saved receipt for a refresh run.

    Re-running only the failed jobs of a refresh raises its attempt number
    without archiving again, so an attempt with no receipt of its own reads
    the latest earlier attempt of the same run.
    """
    if not re.fullmatch(r"[0-9]+-[0-9]+",name):raise ValueError("Invalid archive receipt")
    run_id,attempt=name.split("-")
    for number in range(int(attempt),max(0,int(attempt)-10),-1):
        receipt=store.get(PREFIX+"receipts/"+run_id+"-"+str(number)+".json")
        if receipt:return receipt
    raise ValueError("Missing archive receipt")


def receipt_window(receipt):
    window = receipt.get("window")
    if not isinstance(window, list) or len(window) != 2:
        raise ValueError("Incomplete daily archive receipt window")
    start, end = (date.fromisoformat(day) for day in window)
    if end < start:
        raise ValueError("Invalid daily archive receipt window")
    return start, end


def daily_archive_receipt(store, name, now):
    receipt = archive_receipt_for(store, name)
    checked = dt(receipt["at"])
    if receipt.get("mode") != "daily" or checked > now:
        raise ValueError("Invalid daily archive receipt mode or timestamp")
    window = receipt_window(receipt)
    if not window[0] <= checked.date() <= window[1]:
        raise ValueError("Daily archive receipt timestamp falls outside its window")
    if complete_daily_receipt(receipt):
        return receipt
    if "listed" not in receipt or receipt["listed"] is not None or receipt.get("stop") != "daily hosted allowance":
        raise ValueError("Insufficient verified match evidence: incomplete daily archive receipt")

    checkpoint = store.get(daily_receipt_path(checked.date())) or {}
    fallback_id = checkpoint.get("receipt", "")
    if re.fullmatch(r"[0-9]+-[0-9]+", fallback_id):
        fallback = store.get(PREFIX + f"receipts/{fallback_id}.json") or {}
        if complete_daily_receipt(fallback) and fallback.get("at") == checkpoint.get("at"):
            timestamp = dt(fallback["at"])
            start, end = receipt_window(fallback)
            if (timestamp.date() == checked.date() and timestamp <= checked
                    and start <= window[0] and end >= window[1]):
                print(f"Daily calendar allowance reached. Using complete receipt {fallback_id}.")
                return fallback

    raise ValueError("Insufficient verified match evidence: no complete daily receipt covers the requested window")


def run(data, archive_receipt=None, write=False, prices=False, now=None):
    now=now or datetime.now(timezone.utc)
    def read(name):return json.loads((data/name).read_text("utf-8"))
    seed=read("football-research.json")
    registry=read("football-research-clubs.json")
    store=PrivateStore();state=load_state(store)
    previous=state.get("manifest") or (public_manifest() if write else {})
    manifest=dict(previous)
    manifest.update(schema=1,season=seed["season"])
    old_clubs=previous.get("clubs",{})
    if archive_receipt:
        receipt=daily_archive_receipt(store,archive_receipt,now)
        if dt(receipt["at"]) < dt(state.get("through", seed["asOf"])):
            if not old_clubs or receipt.get("mode") != "daily":
                raise ValueError("Out-of-order archive receipt")
            print("A later daily archive is already published.")
            if not prices:
                return previous
            archive_receipt = None
    if archive_receipt:
        clubs,dates,held=run_profiles(store,seed,registry,read("football-research-metrics.json"),
                                      read("football-research-club-metrics.json"),state,receipt,now)
        manifest["clubs"]={}
        for slug,club in clubs.items():
            if not re.fullmatch(r"[a-z0-9-]+",slug):raise ValueError("Invalid club slug")
            prior=old_clubs.get(slug,{})
            path=content_artifact("clubs/"+slug+"-",club,prior.get("path"),write)
            manifest["clubs"][slug]=dict(path=path,asOf=dates[slug],complete=slug not in held,
                verifiedThrough=state["through"] if slug not in held else None)
    else:
        if not old_clubs:raise ValueError("Profile bootstrap must finish before updating scorer odds")
        clubs={c["slug"]:c for c in seed["clubs"]}
        # New squad members were identified from a verified final.
        for entry in state.get("matches",{}).values():
            for s in entry["sides"]:
                club=clubs[s["club"]];names={p["name"] for p in club["players"]}
                from lab_public_profiles import slug as player_slug
                for row in s["players"]:
                    if row["name"] not in names:
                        club["players"].append(dict(name=row["name"],slug=player_slug(row["name"]),aliases=[]))
                        names.add(row["name"])
    used=limit=0
    # Preserve distinct captured times. A document refresh never changes a price timestamp.
    saved=state.get("prices", read("football-research-scorer-quotes.json"))
    if prices:
        market_store=Store()
        board=read_public("daily-board.json")
        fresh,used,limit=get_offers(market_store,Provider(market_store),board,clubs,registry,read("football-uk-bookmakers.json"),now)
        saved+=fresh
    keep={}
    for line in saved:
        if abs((dt(line["kickoff"])-now).days)>7:continue
        identity=hashlib.sha256(encode(line)).hexdigest()
        keep[identity]=line
    saved=list(keep.values())
    state["prices"]=saved
    latest_capture = max((dt(s["capturedAt"]) for row in saved for s in row["sides"] if s.get("capturedAt")),
                         default=dt(seed["asOf"]))
    # A scan can take several minutes. The public reader checks captures against publication time.
    finished = datetime.now(timezone.utc)
    if latest_capture > finished:
        raise ValueError("Scorer odds captured after publication time")
    manifest["asOf"] = stamp(finished)
    content=content_artifact("scorers/",saved,(previous.get("scorerPrices") or {}).get("path"),write)
    manifest["scorerPrices"]=dict(path=content,asOf=stamp(latest_capture))
    if write:
        if previous!=manifest:put_public(MANIFEST,encode(manifest))
        state["manifest"]=manifest
        save_state(store,state)
        verify_manifest(manifest)
    print("Verified",sum(r["complete"] for r in manifest["clubs"].values()),"of",len(manifest["clubs"]),"clubs.",
          "New season finals",len(state.get("matches",{})),"outstanding",len(state.get("gaps",{})),
          "captured fixture observations",len(saved),"additional market reads",used,"of",limit)
    return manifest


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--seed",type=Path,required=True)
    p.add_argument("--archive-receipt")
    p.add_argument("--prices",action="store_true")
    p.add_argument("--publish",action="store_true")
    a=p.parse_args()
    run(a.seed,a.archive_receipt,a.publish,a.prices)
