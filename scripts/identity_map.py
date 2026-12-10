"""Read the public football identity map. Lookups default to confirmed evidence."""
import gzip
import html
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from player_name_matching import fold_name_text

KINDS=("players","clubs","leagues")


def fold(value):
    return " ".join(fold_name_text(html.escape(value or "",quote=False)).lower().split())


def combine(*statuses):
    if any(s not in ("confirmed","probable") for s in statuses):
        return "review"
    return "probable" if "probable" in statuses else "confirmed"


def club_key(value):
    tokens=re.findall(r"[^\W_]+",re.sub(r"^1\.\s*","",fold(value)))
    return " ".join(t for t in tokens if t not in ("fc","de"))


class IdentityMap:
    def __init__(self,data):
        if data.get("version")!=1:
            raise ValueError("Unsupported identity export")
        self.data=data
        self.index=defaultdict(list)
        for kind in KINDS:
            for key,row in data[kind].items():
                for name in (row.get("name"),row.get("short_name")):
                    if name:self.index[kind,"name","",fold(name)].append((key,"display",None))
                for entry in row.get("spellings",[]):
                    if entry.get("source"):
                        self.index[kind,"name",entry["source"],fold(entry["text"])].append((key,entry["status"],entry.get("club")))
                    self.index[kind,"name","",fold(entry["text"])].append((key,entry["status"],entry.get("club")))
                for source,entry in row.get("ids",{}).items():
                    self.index[kind,"source_id",source,entry["value"]].append((key,entry["status"],None))
        for (kind,field,source,text),entries in list(self.index.items()):
            if kind=="clubs" and field=="name" and club_key(text):
                self.index[kind,"club_key",source,club_key(text)].extend(
                    (key,combine("probable",level if level!="display" else "confirmed"),side) for key,level,side in entries)

    @classmethod
    def load(cls,path=None):
        path=path or Path(__file__).resolve().parents[1]/"data/identity/map.json.gz"
        with gzip.open(path,"rt",encoding="utf-8") as f:
            return cls(json.load(f))

    def lookup_public(self,query):
        return self.lookup(dict(query,mode="confirmed-only"))

    def lookup(self,query):
        kind,mode=query.get("kind"),query.get("mode","confirmed-only")
        if kind not in KINDS or mode not in ("confirmed-only","live"):
            return None
        selectors=[k for k in ("id","source_id","name") if query.get(k)]
        if len(selectors)!=1:
            return None
        field=selectors[0]
        value=query[field]
        source=query.get("source") or ""
        if field=="id":
            if source:return None
            candidates=[(value,"confirmed",None)]
        else:
            if field=="source_id" and not source:return None
            candidates=self.index.get((kind,field,source,fold(value) if field=="name" else str(value)),[])
            if not candidates and kind=="clubs" and field=="name" and (query.get("league") or query.get("country")):
                candidates=self.index.get((kind,"club_key",source,club_key(value)),[])
        day,club=query.get("date"),query.get("club")
        if field=="name" and kind=="players":
            try:
                if not club or date.fromisoformat(day).isoformat()!=day:return None
            except (TypeError,ValueError):
                return None
        matches=defaultdict(set)
        confirmed_display=set()
        for key,link,side in candidates:
            primary=link=="display"
            if primary:link="confirmed"
            if side and side!=club:continue
            seen=set()
            row=self.data[kind].get(key)
            while row is not None:
                link=combine(link,row.get("status"))
                if key in seen:
                    return None
                seen.add(key)
                if not row.get("merged_into"):break
                key=row["merged_into"]
                row=self.data[kind].get(key)
            if row is None:continue
            if field=="name" and kind=="players":
                spells=[s for s in row.get("clubs",[]) if s["club"]==club and s["from"]<=day and
                        (s.get("to") is None or day<=s["to"])]
                if not spells:continue
                link=combine(link,*(s.get("status") for s in spells))
            leagues=set(row.get("leagues_seen",[])) | {row.get("current_league")}
            countries={fold(row.get("country"))} if row.get("country") else {
                fold(self.data["leagues"][l].get("country")) for l in leagues if l in self.data["leagues"]}
            if query.get("country") and fold(query["country"]) not in countries:continue
            if query.get("league") and query["league"] not in leagues:continue
            matches[key].add(link)
            if primary and link=="confirmed":confirmed_display.add(key)
        if len(matches)!=1:return None
        key,links=next(iter(matches.items()))
        effective="confirmed" if key in confirmed_display else combine(*links)
        if effective=="review" or (effective=="probable" and mode=="confirmed-only"):return None
        return {"id":key,"status":effective,"mode":mode}
