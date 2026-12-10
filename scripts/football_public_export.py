"""Project the private identity maps onto the public schema, then replace one file."""
import argparse
from datetime import date
import gzip
import html
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from player_name_matching import fold_name_text

KINDS = {"players":r"IMP-[0-9]{6}", "clubs":r"IMC-[0-9]{5}", "leagues":r"IML-[0-9]{4}"}
SOURCES = {"bet365","paddy-power","statshub","pitchapi","logs","goalscorer","penalty-names","settlement",
           "european-display","fixture-names","club-display","site-names","form","archive-names",
           "site-corrections","player-names","sisal","grosvenor","kambi","fair-odds-lab","fable","admin","fixture-club-name"}
UNSAFE_TEXT = re.compile(r"[\\@:\x00-\x1f<>]|//|(?:^|\s)/|/\.|\b\w+\.(?:com|net|org|io|app|co|bet)\b|\d{4}-\d{2}-\d{2}",re.I)


def label(value):
    if value is None or value=="":
        return None
    if isinstance(value,str):
        value=value.replace("\t"," ").strip()
    if not isinstance(value,str) or len(value)>180 or UNSAFE_TEXT.search(value):
        raise ValueError("Invalid public text")
    return value


def status(value):
    return value if value in ("confirmed","probable") else "review"


def checked_date(value):
    if value is None:
        return None
    if date.fromisoformat(value).isoformat()!=value:
        raise ValueError("Invalid public date")
    return value


def exported(maps,kind,key,item):
    if item.get("id")!=key or not re.fullmatch(KINDS[kind],key):
        raise ValueError("Invalid canonical identity")
    def reference(target,value):
        if value is not None and value not in maps[target]:
            raise ValueError("Unknown identity reference")
        return value
    image=item.get("image") or {}
    blocked=image.get("blocked",False)
    if type(blocked) is not bool:
        raise ValueError("Invalid image block")
    version=image.get("version")
    saved=image.get("saved") is True and not blocked
    if saved and not re.fullmatch("[a-f0-9]{12}",version or ""):
        raise ValueError("Invalid image version")
    row={"name":label(item.get("name")),"status":status(item.get("status")),
         "image":{"blocked":blocked,"saved":saved,"version":version if saved else None}}
    native = item.get("ids", {}).get("feed")
    if not blocked and type(native) is int and native > 0 and item.get("status") == "confirmed" and not item.get("merged_into"):
        row["image"]["on_demand"] = True
    if item.get("merged_into"):
        row["merged_into"]=reference(kind,item["merged_into"])
    ids={}
    for source,value in item.get("ids",{}).items():
        if source not in {"pitchapi","logs"}:
            continue
        pattern=({"clubs":r"t_[A-Za-z0-9_-]+","players":r"p_[A-Za-z0-9_-]+"}.get(kind,r"(?!)")
                 if source=="pitchapi" else r"[0-9]+")
        if not re.fullmatch(pattern,str(value)):
            raise ValueError("Invalid public source ID")
        ids[source]={"value":str(value),"status":status(item.get("links",{}).get(source,{}).get("status"))}
    row["ids"]=ids
    spellings={}
    for s in item.get("spellings",[]):
        if s.get("source") not in SOURCES or not s.get("text"):
            continue
        spelling={"text":label(s["text"]),"status":status(s.get("status"))}
        parent=item.get("links",{}).get(s["source"])
        if parent is not None:
            evidence={spelling["status"],status(parent.get("status"))}
            spelling["status"]="review" if "review" in evidence else "probable" if "probable" in evidence else "confirmed"
        if s.get("rule") in {"admin","manual","verified-sheet","dated-registry","repeated-near-match",
                             "name-club-date","spelling-table","club-key-country-league","verified-club-spelling"}:
            spelling["rule"]=s["rule"]
        if s.get("club"):
            spelling["club"]=reference("clubs",s["club"])
        for k in ("first_seen","last_seen"):
            if s.get(k):
                spelling[k]=checked_date(s[k])
        # Only public fields determine uniqueness and ordering.
        key_fields = ("text", "club", "status", "rule", "first_seen", "last_seen")
        spellings[tuple(spelling.get(k, "") for k in key_fields)] = spelling
    public_spellings = [spellings[k] for k in sorted(spellings)]
    if kind == "clubs":
        def name_key(s):
            return " ".join(fold_name_text(html.escape(s["text"], quote=False)).lower().split())
        proved = {name_key(s) for s in public_spellings
                  if s.get("rule") == "verified-club-spelling" and s["status"] == "confirmed"}
        public_spellings = [s for s in public_spellings if s["status"] != "probable" or name_key(s) not in proved]
    row["spellings"] = public_spellings
    if kind=="players":
        row["clubs"]=[]
        for spell in item.get("clubs",[]):
            start,end=checked_date(spell["from"]),checked_date(spell.get("to"))
            club=reference("clubs",spell["club"])
            if not club or not start or (end and end<start):
                raise ValueError("Invalid club spell")
            row["clubs"].append({"club":club,"from":start,"to":end,"status":status(spell.get("status"))})
    else:
        row["country"]=label(item.get("country"))
        if kind=="clubs":
            row.update(short_name=label(item.get("short_name")),national=item.get("national") is True,
                       current_league=reference("leagues",item.get("current_league")))
    return row


def export_map(archive,output,*,private_origin=None,clubs_only=False):
    maps = {kind: {} if clubs_only and kind == "players" else
            json.loads((archive/"identity"/(kind+".json")).read_bytes()) for kind in KINDS}
    doc={"version":1}
    for kind,records in maps.items():
        doc[kind]={key:exported(maps,kind,key,item) for key,item in records.items()}
    listings=json.loads((archive/"registry/state.json").read_bytes())["teams"]
    clubs={r["ids"]["feed"]:key for key,r in maps["clubs"].items() if "feed" in r.get("ids",{})}
    for league,r in sorted(maps["leagues"].items()):
        for team in listings.get(str(r.get("ids",{}).get("feed")),{}).get("clubs",[]):
            key=clubs.get(team["id"])
            if key and not doc["clubs"][key]["national"]:
                memberships=doc["clubs"][key].setdefault("leagues_seen",[])
                if league not in memberships:memberships.append(league)
    if clubs_only:
        day = checked_date(json.loads((archive/"identity/review-report.json").read_bytes())["as_of"])
        if not day or not doc["leagues"] or not any(
            alias.get("rule") == "verified-club-spelling" and alias["status"] == "confirmed"
            for club in doc["clubs"].values() for alias in club["spellings"]
        ):
            raise ValueError("Private club snapshot is not ready")
        doc["as_of"] = day
    body=json.dumps(doc,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()
    if private_origin is not None:
        host=urlsplit(private_origin).hostname or ""
        protected={s for s in host.split(".")[:-1] if s and s not in {"api","www"}}
        if not protected or any(s.encode() in body.lower() for s in protected):
            raise ValueError("Private source in public export")
    packed=gzip.compress(body,compresslevel=6,mtime=0)
    if not output.exists() or output.read_bytes()!=packed:
        output.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent,delete=False) as f:
            path=Path(f.name)
        try:
            path.write_bytes(packed)
            os.replace(path,output)
        finally:
            path.unlink(missing_ok=True)
    return {kind:len(records) for kind,records in maps.items()}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--clubs-only", action="store_true", help="prepare a dated club snapshot for a private runner")
    p.add_argument("--guard-origin",action="store_true",help="check public strings against the private connection settings")
    args=p.parse_args()
    try:
        origin=None
        if args.guard_origin:
            import hashlib
            from published_team_context_job import ORIGIN_HASH
            from soccer_data_feed import PrivateStore
            origin=(PrivateStore().get("published-team-xg-v1/connection.json") or {}).get("origin","").rstrip("/")
            if hashlib.sha256(origin.encode()).hexdigest()!=ORIGIN_HASH:
                raise ValueError("Unknown source")
        print(json.dumps(export_map(args.archive,args.output,private_origin=origin,clubs_only=args.clubs_only),sort_keys=True))
    except (OSError,ValueError,TypeError,AttributeError,KeyError):
        p.exit(1,"Public identity export failed validation.\n")
