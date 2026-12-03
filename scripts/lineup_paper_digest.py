"""Private addition to the existing weekly football Telegram digest."""
from datetime import date, datetime, timedelta, timezone
import math
import os
from zoneinfo import ZoneInfo

import requests


URL = ("https://nuqcgzbagxtbxlqrhtvc.supabase.co/storage/v1/object/authenticated/"
       "statshub-daily-private/football-evidence-v1/lineup-counts-paper-v1/current.json")
MONITOR = "https://ilmargine.bet/admin/models#family-lineup-paper"
MARKETS = (("shots","Team shots v4"),("sot","Team SOT volume (research)"),("saves","GK Saves v1"))
TITLE = "Football lineup paper comparison"


def metric(value,percent=False):
    if value is None:
        return "pending"
    if type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError("invalid metric")
    return f"{value*100:+.1f}%" if percent else f"{value:.3f}"


def weekly_text(snapshot, now):
    weekly=snapshot["periods"]["last_week"]
    start=date.fromisoformat(weekly["start"])
    end=date.fromisoformat(weekly["end_exclusive"])
    observed=datetime.fromisoformat(snapshot["at"])
    if end-start!=timedelta(days=7) or end!=observed.astimezone(ZoneInfo("Europe/London")).date() or observed>now:
        raise ValueError("invalid week")
    status=" · stale snapshot" if now-observed>timedelta(hours=24) else ""
    lines=[TITLE,f"{start:%d %b}–{end-timedelta(days=1):%d %b} · baseline → lineup{status}"]
    for market,label in MARKETS:
        row=weekly["metrics"][market+"_first"]
        base,candidate=row["base"],row["candidate"]
        lifetime=snapshot["metrics"][market+"_first"]["paired_contracts"]
        if not row["scored_matches"] and not (base["settled_units"] or candidate["settled_units"]):
            lines.append(f"{label} · awaiting results · {lifetime} paired lines to date")
        else:
            lines.append(f"{label} · {row['scored_matches']} scored matches\n"
                         f"Brier {metric(base['brier'])} → {metric(candidate['brier'])} · "
                         f"ROI {metric(base['roi'],True)} → {metric(candidate['roi'],True)} "
                         f"({base['settled_units']}/{candidate['settled_units']} settled)")
    return "\n".join([*lines,MONITOR])


def read_weekly_text():
    try:
        key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        response=requests.get(URL,headers={"apikey":key,"Authorization":"Bearer "+key},
                              timeout=12,allow_redirects=False)
        response.raise_for_status()
        return weekly_text(response.json(),datetime.now(timezone.utc))
    except (requests.RequestException,KeyError,ValueError,TypeError,OverflowError,AttributeError):
        return f"{TITLE}\nThe private comparison is unavailable for this digest.\n{MONITOR}"
