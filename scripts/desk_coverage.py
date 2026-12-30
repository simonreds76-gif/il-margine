"""Publish tournament coverage from official playing days and committed Desk scans."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import re

from desk_davis import UNITED, folded, market as davis_market
from desk_match_returns import ReportingStore
from desk_schedule import next_singles, schedules
import requests
from tennis_sharp_feed import BUCKET, utc
from price_drop_watch import START


ROOT = "presentation/tournament-coverage-v1/"
TOURS = ("ATP","WTA")
NEXT_ROOT = "presentation/next-singles-v1/"


def next_programme(latest, moved, day, matches, checked, retained=False):
    groups = {tour: {} for tour in TOURS}
    def group(tour, label):
        return groups[tour].setdefault(folded(label), dict(name=label, matches=[], odds=set(), drops=set(), lastMoves=[]))
    for m in matches:
        if utc(m["start"]).date() == day:
            group(m["tour"], m["tournament"])["matches"].append({k:m[k] for k in ("home","away","start")})
    for metric, rows in (("odds", ((r["fixture"],r) for r in latest["events"].values())), ("drops", moved.items())):
        for uid,row in rows:
            start = utc(row["start"])
            if row["tour"].startswith("ITF"):  # no official calendar to compare with
                continue
            if start is None or start.date() != day:
                continue
            if metric == "odds" and row.get("verified_until") and utc(row["verified_until"]) <= utc(latest["observed"]):
                continue
            name = re.sub(r"^(?:ATP(?: Challenger)?|WTA(?: 125k?)?)\s+", "", row["league"].split(" - ")[0],flags=re.I).strip()
            if davis_market(row["league"])=="tie": name="Davis Cup country ties"
            if UNITED.match(row["league"]): name="United Cup"
            tour = "WTA" if row["tour"].startswith("WTA") else "ATP"
            if uid:
                g = group(tour, name)
                g[metric].add(uid)
                if metric == "drops" and row.get("lastMove"):
                    g["lastMoves"].append(dict(home=row["home"], away=row["away"], start=row["start"], **row["lastMove"]))
    return dict(schema=1, day=str(day), observed=latest["observed"], checked=checked, retained=retained,
                tours={tour:[dict(name=g["name"], matches=g["matches"], odds=len(g["odds"]), drops=len(g["drops"]),
                                  lastMoves=sorted(g["lastMoves"],key=lambda m:m["after"],reverse=True))
                             for g in sorted(groups[tour].values(),key=lambda x:folded(x["name"]))] for tour in TOURS})


def publish_next_programme(store, latest, moved, *, archive_calendar=False):
    today = utc(latest["observed"]).date()
    day = today + timedelta(days=1)
    end = today + timedelta(days=7)
    path = NEXT_ROOT + str(day) + ".json"
    prior = store.get(path)
    if prior:
        prior_time, scan_time = utc(prior["observed"]), utc(latest["observed"])
        if prior_time > scan_time or (prior_time == scan_time and prior.get("playingDays") and not prior.get("retained")):
            return
    retained = False
    evidence = []
    checked = datetime.now(timezone.utc).isoformat()
    try:
        if archive_calendar:
            matches = next_singles(today, until=end, calendar_evidence=evidence)
        else:
            matches = next_singles(today, until=end)
    except (requests.RequestException, KeyError, ValueError, TypeError):
        if not prior:
            prior = store.get(NEXT_ROOT + str(today) + ".json")
        if not prior:
            raise
        retained = True
        checked = prior["checked"]
        old_days = {prior["day"]: prior["tours"], **prior.get("playingDays", {})}
        matches = [dict(tour=tour,tournament=g["name"],**m) for d,tours in old_days.items()
                   if str(today) <= d <= str(end) for tour in TOURS for g in tours[tour] for m in g["matches"]]
    packet = next_programme(latest, moved, day, matches, checked, retained)
    if archive_calendar:
        packet["calendarEvidence"] = (prior.get("calendarEvidence", []) if retained
                                      else evidence)
    dates = {today + timedelta(days=i) for i in range(8)}
    # A market published further out also belongs on its actual playing date.
    dates.update(utc(r["start"]).date() for r in (*latest["events"].values(), *moved.values())
                 if utc(r["start"]) and utc(r["start"]).date() >= today)
    packet["playingDays"] = {str(d):next_programme(latest,moved,d,matches,checked,retained)["tours"]
                             for d in sorted(dates) if d != day}
    store.put(path,packet,replace=True)
    print("Next UTC playing day",day, {t:sum(len(g["matches"]) for g in packet["tours"][t]) for t in TOURS})


def batch_names(store, day):
    prefix = "drop-scans-v2/"+day.strftime("%Y/%m/%d")
    response = store.request("POST","/object/list/"+BUCKET,json={
        "prefix":prefix+"/","limit":200,"sortBy":{"column":"name","order":"asc"}})
    store.require(response)
    rows = response.json()
    if len(rows)>=200:
        raise ValueError("Incomplete scan directory")
    return [(datetime.strptime(str(day)+" "+row["name"],"%Y-%m-%d %H%M%S-%f.json").replace(tzinfo=timezone.utc),
             prefix+"/"+row["name"]) for row in rows if re.fullmatch(r"\d{6}-\d{6}\.json",row["name"])]


def move_index(store, previous, latest):
    through = utc(latest["observed"])
    cursor = utc(previous.get("observed"))
    earliest = (through.date()-timedelta(days=1)).isoformat()
    found = {k:v for k,v in previous.get("moved",{}).items() if v["start"][:10]>=earliest}
    # On first installation use the archived tapes to skip old scan days that
    # could not contain a match on either of this panel's playing days.
    day = cursor.date() if cursor else START.date()
    paths = []
    while day <= through.date():
        candidates = None
        covered = set()
        if not cursor:
            tape = store.get("presentation/desk-tapes/"+str(day)+".json")
            if tape:
                covered = {utc(t) for t in tape["slots"].values()}
                candidates = set()
                for key,series in tape["series"].items():
                    if key.split("|")[2][:10] < earliest:continue
                    quotes=series["quotes"]
                    for i,q in enumerate(quotes):
                        if not i or q[1]<quotes[i-1][1] or q[2]<quotes[i-1][2]:
                            candidates.add(utc(q[0]))
        paths += [(stamp,path) for stamp,path in batch_names(store,day)
                  if stamp<=through and (not cursor or stamp>cursor) and
                  (stamp==through or stamp not in covered or candidates is None or stamp in candidates)]
        day += timedelta(days=1)
    if through != cursor and not any(stamp==through for stamp,_ in paths):
        raise ValueError("Movement batch not yet committed")
    def read_entry(entry):
        stamp,path = entry
        batch = store.get(path)
        if not batch or utc(batch["observed"]) != stamp:
            raise ValueError("Missing movement batch")
        return batch["moves"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for rows in pool.map(read_entry,sorted(paths)):
            for m in rows:
                if m["start"][:10] >= earliest:
                    prior = found.get(m["fixture"], {})
                    stamps = prior.get("earlyScans", []) if prior.get("start") == m["start"] else []
                    scan = m.get("after", "")
                    if scan and scan[:10] < m["start"][:10] and (not stamps or stamps[-1] != scan):
                        stamps.append(scan)
                    found[m["fixture"]] = dict(start=m["start"],league=m["league"],tour=m["tour"],
                                               home=m["player"],away=m["opponent"],earlyScans=stamps)
                    if all(k in m for k in ("before","after","old","new")):
                        found[m["fixture"]]["lastMove"] = dict(selection=m.get("selection") or m["player"],
                            before=m["before"], after=m["after"], old=m["old"], new=m["new"])
    # Do not silently move an old drop to a new date after a reschedule.
    for e in latest.get("listings",{}).values():
        prior=found.get(e["fixture"])
        if prior and prior["start"]!=e["start"]:
            del found[e["fixture"]]
    return found


def coverage(events, failed, latest, moved):
    observed = utc(latest["observed"])
    days = [str(observed.date()+timedelta(days=i)) for i in (0,1)]
    rows = {tour:{day:{} for day in days} for tour in TOURS}
    pair_index, city_index = defaultdict(set), defaultdict(set)
    def make(name, count=None, retained=False):
        return dict(name=name, scheduled=count, odds=set(), drops=set(), retained=retained)
    for key,e in events.items():
        for day in days:
            published = e["days"].get(day)
            if published is None and not e["start"]<=day<=e["end"]:
                continue
            rows[e["tour"]][day][key]=make(e["city"],len(published) if published is not None else None,
                                          day in e.get("retained",[]))
            city_index[e["tour"],day,folded(e["city"])].add(key)
            for a,b in published or []:
                if a and b: pair_index[e["tour"],tuple(sorted((a,b)))].add((day,key))
    def count(uid, row, metric):
        if row["tour"].startswith("ITF"):
            return
        tour = "WTA" if row["tour"].startswith("WTA") else "ATP"
        day = row["start"][:10]
        pair=tuple(sorted(folded(row[k]) for k in ("home","away")))
        instant=utc(row["start"])
        def playing_day(target,key):
            offset=events[key].get("offsets",{}).get(target)
            return str((instant+timedelta(minutes=offset or 0)).date())==target
        candidates={(d,k) for d,k in pair_index[tour,pair] if playing_day(d,k)}
        if len(candidates)==1:
            # Official local playing day takes precedence over a UTC date near midnight.
            target,key=next(iter(candidates))
            rows[tour][target][key][metric].add(uid)
            return
        label=re.sub(r"^(?:ATP(?: Challenger)?|WTA(?: 125k?)?)\s+","",row["league"].split(" - ")[0],flags=re.I).strip()
        if davis_market(row["league"])=="tie":
            label="Davis Cup country ties"
        if UNITED.match(row["league"]):
            label="United Cup"
        places=[(d,k) for d in days for k in city_index[tour,d,folded(label)] if playing_day(d,k)]
        if len(places)==1:
            target,key=places[0]
            rows[tour][target][key][metric].add(uid)
            return
        if day not in days:return
        keys=city_index[tour,day,folded(label)]
        key=next(iter(keys)) if len(keys)==1 else "market-"+folded(label)
        rows[tour][day].setdefault(key,make(label))[metric].add(uid)
    for e in latest["events"].values():
        if utc(e["start"])>observed and (not e.get("verified_until") or utc(e["verified_until"])>observed):
            count(e["fixture"],e,"odds")
    for uid,m in moved.items():count(uid,m,"drops")
    result={}
    for tour in TOURS:
        result[tour]={"calendarComplete":tour not in failed,"days":{}}
        for day,by_event in rows[tour].items():
            result[tour]["days"][day]=[dict(**{k:v for k,v in r.items() if k not in ("odds","drops")},
                 odds=len(r["odds"]), drops=len(r["drops"])) for r in sorted(by_event.values(),key=lambda r:folded(r["name"]))]
    return result


def run(store, publish=True):
    latest=store.get("latest.json?revision="+store.revision)
    # Use a single private object as the checkpoint and publication. A failed
    # update leaves the last complete report with its original timestamp intact.
    previous=store.get(ROOT+"latest.json") or {}
    if previous and utc(previous["observed"]) >= utc(latest["observed"]):
        if publish and previous["observed"] == latest["observed"]:
            publish_next_programme(store,latest,previous.get("moved",{}),archive_calendar=True)
        return previous
    moved=move_index(store,previous,latest)
    today=utc(latest["observed"]).date()
    events, failed=schedules(today)
    keep_days={str(today),str(today+timedelta(days=1))}
    for key,old in previous.get("events",{}).items():
        if key not in events and old["tour"] in failed and old["end"]>=str(today):
            events[key]={**old,"days":{},"retained":[]}
        if key in events:
            for day,pairs in old["days"].items():
                if day in keep_days and day not in events[key]["days"]:
                    events[key]["days"][day]=pairs
                    events[key].setdefault("retained",[]).append(day)
    packet=dict(schema=1,observed=latest["observed"],events=events,moved=moved,
                tours=coverage(events,failed,latest,moved))
    if publish:
        store.put(ROOT+"latest.json",packet,replace=True)
        publish_next_programme(store,latest,moved,archive_calendar=True)
    return packet


if __name__=="__main__":
    packet=run(ReportingStore())
    print("Tournament coverage saved for the scan at",packet["observed"])
