"""Append verified StatsHub, MoviOdds and Theo observations to the PC research dataset."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import gzip
import io
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import zlib
from uuid import uuid4

from fable_dataset import collect_match, observation, resource, setup, sheet_id_evidence
from fable_forward_inputs import (LEAGUES, MOVIODDS_SOURCE, document, files, moviodds_observations,
                                  prop_observations, value_observations)
from fable_fouls import nonnegative
from fable_forward_store import COLUMNS, History, Ledger, Writer, as_history, history_csv, schema as ledger_schema
import fable_forward_guard as guard
import fable_forward_skip as unchanged_fixtures
import fable_forward_bydate as by_date
from fable_theo_ladder import append_ladder, read_ladder
from football_identity_names import ClubNames, folded
from football_identity_review import disputed_keys
from football_prop_names import NameIndex, apply_names, decide, fixture_index, source_key, utc
from football_prop_projection import restore_sheet_ids, squad_observations
from football_shots_extract import verified_roster

MARKET_FIELDS = ("shots","shots_on_target","fouls_committed","fouls_won","tackles")
COMPETITIONS = {"Premier League":"epl", "Serie A":"serie-a", "La Liga":"la-liga",
                "Bundesliga":"bundesliga", "Ligue 1":"ligue-1", "Champions League":"champions-league"}
DATASET_FIELDS = (*COLUMNS, "kickoff","capture_label","capture_kind","capture_status","scheduled_offset_minutes",
                  "source_event","source_player","name","scope","home_text","away_text","club_text",
                  "started","position",*MARKET_FIELDS,"minutes","identity_status","identity_rule",
                  "source_book","theo_model","theo_horizon","theo_selected","bet365_t50_captured_at","theo_t50_captured_at",
                  "theo_t50_fair_odds","theo_t50_model","theo_t50_horizon","t50_status",
                  "theo_descriptive_at","theo_descriptive_fair_odds","theo_descriptive_model","theo_descriptive_horizon",
                  "starts_history","source","price_ts")
DEFAULT_ROOT = Path("D:/IlMargine")
STATSHUB_SOURCE = "statshub"


def now_utc():
    return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()


def obs_key(r):
    key=[r.get(k) for k in ("source_event","source_player","name","club_text","kickoff","captured_at",
        "kind","book","market","line","side","theo_model","theo_horizon")]
    if r["kind"]=="theo":
        key.append(r["theo_schema"])
    if r.get("source") == MOVIODDS_SOURCE:
        key.append(MOVIODDS_SOURCE)
    return digest(key)


class DeadlineReached(RuntimeError):
    """The run stopped itself before the task's time limit; an append in progress is rolled back."""


_DEADLINE=None


def set_deadline(minutes):
    global _DEADLINE
    _DEADLINE=None if not minutes else time.monotonic()+minutes*60


def on_time():
    """Called inside the long loops, so a slow night ends cleanly instead of being cut off by Task Scheduler."""
    if _DEADLINE is not None and time.monotonic()>_DEADLINE:
        raise DeadlineReached("the forward join ran out of time and stopped cleanly")


def choose_step(staged, conflicts, late, row, position=None):
    """One step of the observation choice. staged maps key -> (position first staged, row)."""
    key = obs_key(row)
    if row["offset_minutes"] >= 0:
        late.add(key)
    elif key in staged and staged[key][1]["decimal_odds"]!=row["decimal_odds"]:
        conflicts.add(key)
    elif key not in staged or row["capture_kind"] in ("fixture","value-fixture"):
        # Replacing a staged row keeps its first position, as a dict keeps an existing key's place.
        staged[key] = (staged[key][0] if key in staged else position, dict(row,key=key))


def choose_observations(rows):
    staged, conflicts, late = {}, set(), set()
    for row in rows:
        choose_step(staged, conflicts, late, row)
    return [r for k,(_,r) in staged.items() if k not in conflicts], conflicts, late


def observation_group(row):
    """Rows that can share an observation key always share this group: the key holds the event and the source."""
    return (row.get("source") or STATSHUB_SOURCE)+"|"+str(row.get("source_event"))


class Scratch:
    """On-disk working tables for one run, so the 14-day window is never held in memory as dicts."""

    STAGES=("raw","chosen")  # attached files; joined lives in the main file

    def __init__(self, folder):
        self.folder=Path(folder)
        (self.folder/guard.SCRATCH_MARKER).write_text("Forward join scratch: safe to delete when no run is active.\n")
        self.db=sqlite3.connect(self.folder/"joined.sqlite3")
        for name in self.STAGES:
            self.db.execute("attach database ? as "+name,(str(self.folder/(name+".sqlite3")),))
        self.db.executescript("""
          pragma journal_mode=off; pragma raw.journal_mode=off; pragma chosen.journal_mode=off;
          pragma synchronous=off; pragma temp_store=file; pragma cache_size=-65536;
          create table raw.raw(seq integer primary key, grp text not null, body text not null);
          create table chosen.chosen(position integer primary key, body text not null);
          create table joined(seq integer primary key, body text not null);
          create table histories(id text primary key, body text not null) without rowid;
        """)
        self.raw_rows=self.joined_rows=0
        self.last_history=None

    def drop(self, name):
        """Free a finished stage's disk space at once: the 14-day window is several GB per stage."""
        self.db.commit()
        self.db.execute("detach database "+name)
        (self.folder/(name+".sqlite3")).unlink()

    def add_raw(self, row):
        self.raw_rows+=1
        self.db.execute("insert into raw.raw values(?,?,?)",(self.raw_rows,observation_group(row),
                        json.dumps(row,ensure_ascii=False,separators=(",",":"))))

    def add_joined(self, row):
        """A start history is the same for every book and line of one player at one capture: it is kept once."""
        self.joined_rows+=1
        if "starts_history" in row:
            history=as_history(row["starts_history"])
            if history.ref!=self.last_history:
                self.db.execute("insert or ignore into histories values(?,?)",(history.ref,history.body))
                self.last_history=history.ref
            row=dict(row,starts_history=history.ref)
        self.db.execute("insert into joined values(?,?)",(self.joined_rows,
                        json.dumps(row,ensure_ascii=False,separators=(",",":"))))

    def raw_groups(self):
        """Yield one group at a time as a stream of (seq, row): a group is never held in memory whole."""
        self.db.commit()
        self.db.execute("create index if not exists raw.raw_group on raw(grp,seq)")
        for (grp,) in self.db.execute("select distinct grp from raw.raw order by grp").fetchall():
            yield ((seq,json.loads(body)) for seq,body in
                   self.db.execute("select seq,body from raw.raw where grp=? order by seq",(grp,)))

    def raw_row(self, seq):
        return json.loads(self.db.execute("select body from raw.raw where seq=?",(seq,)).fetchone()[0])

    def chosen(self):
        """The chosen observations in the same order choose_observations would return them."""
        return Rows(self.db,"select body from chosen.chosen order by position")

    def joined(self):
        return JoinedRows(self.db)

    def close(self):
        self.db.close()


class Rows:
    """A re-iterable view of stored rows, decoded one at a time."""

    def __init__(self, db, query):
        self.db,self.query=db,query

    def __iter__(self):
        self.db.commit()
        for (body,) in self.db.execute(self.query):
            yield json.loads(body)


class JoinedRows:
    """The joined rows, each with its start history put back. Rows of one player share the same history object."""

    def __init__(self, db):
        self.db=db

    def __iter__(self):
        self.db.commit()
        histories={}
        for (body,) in self.db.execute("select body from joined order by seq"):
            row=json.loads(body)
            ref=row.get("starts_history")
            if ref is not None:
                if ref not in histories:
                    if len(histories)>=4096:
                        histories.clear()
                    histories[ref]=History.stored(self.db.execute("select body from histories where id=?",(ref,)).fetchone()[0])
                row["starts_history"]=histories[ref]
            yield row


def choose_light_step(staged, conflicts, late, row, seq):
    """choose_step keeping only what the choice reads: key -> (first position, seq, odds, kind, captured_at)."""
    key = obs_key(row)
    if row["offset_minutes"] >= 0:
        late.add(key)
    elif key in staged and staged[key][2]!=row["decimal_odds"]:
        conflicts.add(key)
    elif key not in staged or row["capture_kind"] in ("fixture","value-fixture"):
        staged[key] = (staged[key][0] if key in staged else seq, seq, row["decimal_odds"], row["kind"], row["captured_at"])


def choose_staged(scratch):
    """choose_observations, one observation group at a time from the scratch table: the same rows, order and counts.

    Exact because two rows with the same key always fall in the same group, and order inside a group is kept."""
    conflicts_n=late_n=prices=0
    first_capture=None
    for rows in scratch.raw_groups():
        on_time()
        staged, conflicts, late = {}, set(), set()
        for seq,row in rows:
            choose_light_step(staged, conflicts, late, row, seq)
        conflicts_n+=len(conflicts)
        late_n+=len(late)
        for key,(position,seq,_,kind,captured_at) in staged.items():
            if key in conflicts:
                continue
            prices+=kind=="price"
            if first_capture is None or captured_at<first_capture:
                first_capture=captured_at
            row=dict(scratch.raw_row(seq),key=key)
            scratch.db.execute("insert into chosen.chosen values(?,?)",
                               (position,json.dumps(row,ensure_ascii=False,separators=(",",":"))))
    scratch.db.commit()
    return dict(observed_prices=prices,first_saved_capture=first_capture,quote_conflicts=conflicts_n,
                at_or_after_kickoff=late_n)


def supports_primary(status, rule):
    return status == "confirmed" or (status == "probable" and rule == "verified-sheet")


def reconcile_tackles(event, teams, players, totals):
    if len({r.get("player_id") for r in players}) != len(players) or any(
        r.get("event_id")!=event or r.get("team_id") not in teams or not nonnegative(r.get("total_tackle"))
        for r in players
    ):
        return "unavailable"
    references = [totals.get(side,{}).get("total_tackles") for side in ("home","away")]
    if not all(nonnegative(n) for n in references) or not all(any(r["team_id"]==t for r in players) for t in teams):
        return "unavailable"
    sums = [sum(r["total_tackle"] for r in players if r["team_id"]==t) for t in teams]
    return "agree" if sums==references else "differ"


def append(db, rows):
    """Add rows to the ledger. A key already stored is compared on its whole content and never replaced.

    How rows are laid out on disk is in fable_forward_store: shared histories and contexts are stored once."""
    db.execute("pragma busy_timeout=15000")
    ledger_schema(db)
    added, conflict = 0, 0
    db.execute("begin immediate")
    try:
        writer=Writer(db)
        for n,row in enumerate(rows):
            if n%20000==0:
                on_time()
            outcome=writer.add(row)
            added+=outcome=="added"
            conflict+=outcome=="conflict"
        db.commit()
    except Exception:
        db.rollback()
        raise
    return added,conflict


def native_result(db, working, feed, eid, home, away, native_people, pick=None):
    """pick names the downloads to build from (see EvidenceLog); without it the current pointers are used."""
    reason, _, _, shots_ok = collect_match(db,working,feed,eid,home,away,native_people,pick=pick)
    if reason!="ok" or shots_ok!="agree":
        return None,reason if reason!="ok" else "shot-team-totals-"+shots_ok
    refs={family:pick[family] if pick else resource(db,feed,eid,family) for family in ("lineups","stats","player-stats")}
    if not all(refs.values()):
        return None,"missing-result-or-lineup"
    bodies={family:observation(db,ref,feed,f"/api/v2/events/{eid}/{family}/") for family,ref in refs.items()}
    starters={}
    sheet=verified_roster(int(eid),home,away,bodies["lineups"],starters=starters)
    if not sheet or not all(len(starters.get(side,[]))==11 for side in ("home","away")):
        return None,"no-verified-starting-sheet"
    if any(pid is None for side in sheet.values() for pid,_ in side):
        proof=sheet_id_evidence(int(eid),home,away,sheet,bodies["stats"],bodies["player-stats"])
        repaired=dict(sheet=sheet,starters=starters,native_sheet_ids=proof)
        restore_sheet_ids(repaired)
        sheet,starters=repaired["sheet"],repaired["starters"]
    match_rows=bodies["player-stats"]["player_stats"]
    tackle_status=reconcile_tackles(int(eid),(home,away),match_rows,bodies["stats"]["stats"])
    metrics={m:s for m,s in working.execute("select market,status from foul_checks where fixture=?",(eid,))}
    metrics.update(shots="agree",shots_on_target="agree",tackles=tackle_status)
    by_player={int(p[0]):dict(minutes=p[2],shots=p[3],shots_on_target=p[4],native_club=p[1])
               for p in working.execute("select native_player,native_club,minutes,shots,shots_on_target "
                                        "from player_match where fixture=?",(eid,))}
    for market,pid,value in working.execute("select market,native_player,value from foul_outcomes where fixture=?",(eid,)):
        if pid in by_player and metrics[market]=="agree":
            by_player[pid][market]=value
    native_rows={r["player_id"]:r for r in match_rows}
    for side,tid in (("home",home),("away",away)):
        start_by_id={pid:pos for pid,_,pos in starters[side] if pid is not None}
        all_ids={pid for pid,_ in sheet[side] if pid is not None}
        if len(start_by_id)!=11:
            return None,"unverified-starter-identity"
        for pid in all_ids & by_player.keys():
            fact=by_player[pid]
            if fact["native_club"]!=tid:
                continue
            fact.update(started=pid in start_by_id,position=start_by_id.get(pid))
            if not fact["started"]:
                reserve=(bodies["lineups"]["lineups"][side].get("substitutes") or [])
                fact["position"]=next((p.get("position") for p in reserve if p.get("id")==pid),None)
            if tackle_status=="agree":
                fact["tackles"]=native_rows[pid]["total_tackle"]
    return (sheet,by_player,metrics),"ok"


def read_inputs(args, cutoff):
    observations=[]
    processed,bad,inventory=scan_inputs(args,cutoff,observations.append)
    return observations,processed,bad,inventory


def scan_inputs(args, cutoff, keep):
    """Read the capture files one at a time and pass each row in the window to keep(), in file order."""
    bad, processed = {}, []
    pre_kickoff = 0
    moviodds = args.archive/"prices/moviodds-bet365-props"
    inventory = {"files_read":0,"price_rows_in_archive":0,"pre_kickoff_rows_in_replay":0}
    fixture_counts = defaultdict(set)
    instant = datetime.fromisoformat(cutoff)
    incoming = chain(files(args.props,args.value), ((p,MOVIODDS_SOURCE) for p in sorted(moviodds.glob("*/*.json.gz"))))
    for p,capture in incoming:
        on_time()
        try:
            data=document(p)
            if capture == MOVIODDS_SOURCE:
                rows=list(moviodds_observations(data))
                inventory["files_read"]+=1
                inventory["price_rows_in_archive"]+=len(rows)
                for r in rows:
                    fixture_counts[r["kickoff"][:10]].add(r["source_event"])
            else:
                rows=list(value_observations(data,capture) if capture.startswith("value") else prop_observations(data,capture))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as error:
            bad[str(p)]=str(error)
            continue
        processed.append(str(p))
        for r in rows:
            if args.first<=r["kickoff"][:10]<=args.last and r["kickoff"]<cutoff and datetime.fromisoformat(r["captured_at"])<=instant:
                pre_kickoff+=r.get("source")==MOVIODDS_SOURCE and r["offset_minutes"]<0
                keep(r)
        del rows,data
    inventory["pre_kickoff_rows_in_replay"]=pre_kickoff
    inventory["archive_fixtures_by_kickoff_day"]={day:len(events) for day,events in sorted(fixture_counts.items())}
    return processed,bad,inventory


def label(r):
    planned=r["scheduled_offset_minutes"]
    if r["capture_kind"] in ("fixture","value-fixture") and planned is not None:
        n=abs(planned)
        return f"T-{int(n)}" if isinstance(n,(int,float)) and n == int(n) else "fixture"
    return {"fixture":"catchup","value-fixture":"value-catchup","sweep":"daily-sweep",
            "value-bets":"daily-value-bets","moviodds":"archive-update"}.get(r["capture_kind"],"other")


def resolve_moviodds_names(people, names, candidates):
    if not names:
        return {}
    index = NameIndex(people)
    games = fixture_index(candidates)
    decisions = {}
    for name in names:
        game = (name["kickoff"],name["home"],name["away"])
        fixture = games.get(game, {})
        if not fixture.get("sheet"):
            pid, club, reason = None, None, fixture.get("error") or "no-verified-starting-sheet"
        else:
            pid, club, reason = decide(index,game,fixture["sheet"],name["name"],name["club"])
        decisions[source_key(name)] = dict(name,player=pid,linked_club=club,fixture=fixture.get("id"),
                                            reason=reason,status="probable" if pid else "review")
    return decisions


def history_before(records, capture):
    instant=datetime.fromisoformat(capture)
    limit=instant-timedelta(hours=3)
    return [r for r in records if datetime.fromisoformat(r["kickoff"])<=limit
            and datetime.fromisoformat(r["available_at"])<=instant]


def fixture_tables(working):
    """Working tables keyed by fixture, each indexed so one fixture's rows can be cleared quickly."""
    tables=[]
    for (name,) in working.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'").fetchall():
        if "fixture" in {c[1] for c in working.execute(f'pragma table_info("{name}")')}:
            working.execute(f'create index if not exists "forget_{name}" on "{name}"(fixture)')
            tables.append(name)
    return tables


HISTORY_FIXTURES_CACHED=4096
HISTORY_PLAYERS_CACHED=4096
HISTORY_AS_OF_CACHED=8192
HISTORY_RULE="evidence-as-of-capture-v2"
HISTORY_FAMILIES=("lineups","stats","player-stats")
HISTORY_EVIDENCE_FILE="history-evidence.sqlite3"
FIXTURE_LIST_ROUTES="/api/v2/events/?%"
LISTING_INDEX_VERSION="1"


class EvidenceLog:
    """What the warehouse held about a past match at a given moment, read from its download log.

    The warehouse keeps every download (an observation) with its body, but its match tables point at one
    download only, and those pointers move when a match is downloaded again. Dating evidence by the pointers let a
    later, identical download hide a match from every earlier capture. The log itself never changes, so:
      - lineups, stats and player-stats: the body in force at a moment is the latest good download up to then;
      - fixture list: the latest listing of the match up to then, which must show it finished, not replaced,
        with the teams and kickoff the fixture has now;
      - a body counts from the first time that exact content was downloaded.
    Nothing downloaded after the moment is used, so the answer for a past capture never changes.

    The fixture lists are large, so what each one says about each match is indexed once in a small file beside
    the ledger and only new lists are read on later runs. The file can be deleted at any time."""

    def __init__(self, db, feed, cache=None):
        self.db, self.feed = db, feed
        if cache is not None:
            Path(cache).parent.mkdir(parents=True,exist_ok=True)
        self.index=sqlite3.connect(str(cache) if cache is not None else ":memory:")
        self.ready=False
        self.lists_read=0
        self.family=lru_cache(maxsize=HISTORY_FIXTURES_CACHED*len(HISTORY_FAMILIES))(self._family)
        self.listings=lru_cache(maxsize=HISTORY_FIXTURES_CACHED)(self._listings)

    def close(self):
        self.index.close()

    def refresh(self):
        """Index the fixture lists downloaded since the last run. A changed warehouse starts the index again."""
        ix=self.index
        ix.executescript("""
          create table if not exists meta(key text primary key, value text);
          create table if not exists listing(match_id text not null, obs integer not null, at text not null,
            finished integer not null, home integer, away integer, kickoff text, primary key(match_id,obs)) without rowid;
        """)
        meta=dict(ix.execute("select key,value from meta"))
        last=int(meta.get("last_obs") or 0)
        mark=self.db.execute("select started,sha from observation where id=? and provider=?",(last,self.feed)).fetchone()
        trusted=(meta.get("version")==LISTING_INDEX_VERSION and meta.get("feed")==self.feed and last>0
                 and mark is not None and json.dumps(list(mark))==meta.get("last_mark"))
        if not trusted:
            ix.execute("delete from listing")
            ix.execute("delete from meta")
            last=0
        new=self.db.execute("select id,route,ended from observation where provider=? and status=200 and id>? "
                            "and route like ? and ended is not null and sha is not null order by id",
                            (self.feed,last,FIXTURE_LIST_ROUTES)).fetchall()
        current={m:sig for m,*sig in ix.execute(
            "select match_id,finished,home,away,kickoff from listing l "
            "where obs=(select max(obs) from listing where match_id=l.match_id)")} if new else {}
        for obs,route,ended in new:
            at=utc(ended)
            try:
                doc=observation(self.db,obs,self.feed,route)
                games=doc.get("results",[doc]) if isinstance(doc,dict) else doc
                seen=Counter(g.get("id") for g in games)
            except (ValueError,TypeError,AttributeError,zlib.error):
                continue  # an unreadable list says nothing; the match waits for the next one
            if not at:
                continue
            self.lists_read+=1
            for g in games:
                if g.get("id") is None:
                    continue
                ids=[g.get(k) if type(g.get(k)) is int else None for k in ("home_team_id","away_team_id")]
                final=g.get("status")=="finished" and g.get("replaced_by") is None and seen[g["id"]]==1
                sig=[int(final),*ids,utc(g.get("event_date"))]
                if current.get(str(g["id"]))!=sig:
                    ix.execute("insert or replace into listing values(?,?,?,?,?,?,?)",(str(g["id"]),obs,at,*sig))
                    current[str(g["id"])]=sig
        if new:
            mark=self.db.execute("select started,sha from observation where id=?",(new[-1][0],)).fetchone()
            ix.executemany("insert or replace into meta values(?,?)",
                           dict(version=LISTING_INDEX_VERSION,feed=self.feed,last_obs=str(new[-1][0]),
                                last_mark=json.dumps(list(mark))).items())
        ix.commit()
        self.ready=True

    def _listings(self, eid):
        """Every change in what the fixture lists said about this match, oldest first."""
        if not self.ready:
            self.refresh()
        rows=self.index.execute("select at,obs,finished,home,away,kickoff from listing where match_id=?",(str(eid),))
        return tuple(sorted((datetime.fromisoformat(at),obs,at,(finished,home,away,kickoff))
                            for at,obs,finished,home,away,kickoff in rows))

    def _family(self, eid, family):
        """Every change of body for one resource of this match, oldest first: (from, download to read, first seen)."""
        rows=self.db.execute("select id,ended,sha from observation where provider=? and route=? and status=200 "
                             "and ended is not null and sha is not null",
                             (self.feed,f"/api/v2/events/{eid}/{family}/")).fetchall()
        downloads=sorted((datetime.fromisoformat(utc(ended)),obs,utc(ended),sha) for obs,ended,sha in rows if utc(ended))
        first,changes,previous={},[],None
        for at,obs,text,sha in downloads:
            origin=first.setdefault(sha,(obs,text))
            if sha!=previous:
                changes.append((at,*origin))
                previous=sha
        return tuple(changes)

    def timeline(self, eid, home, away, kickoff):
        """Each moment the usable evidence for this match changed: (from, None) while it is not complete or not
        consistent, else (from, (downloads to read, when that evidence was first complete))."""
        families=[self.family(eid,family) for family in HISTORY_FAMILIES]
        listings=self.listings(eid)
        wanted=(1,home,away,kickoff)
        out=[]
        for moment in sorted({c[0] for changes in families for c in changes}|{l[0] for l in listings}):
            state=None
            listed=[l for l in listings if l[0]<=moment]
            picked=[[c for c in changes if c[0]<=moment] for changes in families]
            if listed and listed[-1][3]==wanted and all(picked):
                origin=next(l for l in listings if l[3]==wanted)
                parts=[(origin[1],origin[2])]+[(p[-1][1],p[-1][2]) for p in picked]
                state=(tuple(obs for obs,_ in parts),max((at for _,at in parts),key=datetime.fromisoformat))
            if not out or out[-1][1]!=state:
                out.append((moment,state))
        return tuple(out)


def dated_start_history(db,working,feed,native_people,evidence=None):
    """A player's earlier matches as they stood at a capture: see EvidenceLog for what counts as known then."""
    tables=fixture_tables(working)
    log=evidence or EvidenceLog(db,feed)
    timeline=lru_cache(maxsize=HISTORY_FIXTURES_CACHED)(log.timeline)

    def forget(eid):
        for table in tables:
            working.execute(f'delete from "{table}" where fixture=?',(eid,))

    @lru_cache(maxsize=HISTORY_FIXTURES_CACHED)
    def historical_fixture(eid,home,away,pick):
        # The result is read into Python, then the fixture's working rows are cleared: a fixture that falls out
        # of this cache is rebuilt cleanly instead of failing on a duplicate key, and the table never grows.
        forget(eid)
        try:
            return native_result(db,working,feed,eid,home,away,native_people,pick=dict(zip(("fixture",*HISTORY_FAMILIES),pick)))
        except (AttributeError,TypeError,KeyError,ValueError):
            return None,"invalid-historical-evidence"
        finally:
            forget(eid)

    @lru_cache(maxsize=HISTORY_PLAYERS_CACHED)
    def records(pid):
        # Which matches to look at comes from the current tables. Whether and how each one counts at a capture
        # comes from the download log.
        rows=db.execute("""select f.match_id,f.when_utc,f.home_id,f.away_id,p.team_id
           from player_match p join fixture f using(provider,match_id)
           join lineup l on l.provider=p.provider and l.match_id=p.match_id and l.team_id=p.team_id and l.player_id=p.player_id
           where p.provider=? and p.player_id=? and l.confirmed=1 and f.home_id is not null and f.away_id is not null
           order by f.when_utc desc,f.match_id""",(feed,str(pid))).fetchall()
        result=[]
        for eid,when,home,away,team in rows:
            if not utc(when) or not team:
                continue
            result.append(dict(fixture=eid,date=utc(when)[:10],kickoff=utc(when),home=int(home),away=int(away),team=int(team)))
        return result

    @lru_cache(maxsize=HISTORY_PLAYERS_CACHED)
    def player_matches(pid):
        # The player's past fixtures with their evidence timelines, and a memo of what has been read for him.
        rows=tuple((row,datetime.fromisoformat(row["kickoff"]),timeline(row["fixture"],row["home"],row["away"],row["kickoff"]))
                   for row in records(pid))
        return rows,{},{}

    def usable(pid,row,state,read):
        """This player's record in one version of a past match, or None. Each version is read once per player."""
        key=(row["fixture"],state[0])
        if key not in read:
            native, _ = historical_fixture(row["fixture"],row["home"],row["away"],state[0])
            fact=native[1].get(pid) if native else None
            ok=fact and "started" in fact and fact["native_club"]==row["team"] and (fact.get("minutes") or 0)>0
            read[key]=fact if ok else None
        return read[key]

    @lru_cache(maxsize=HISTORY_AS_OF_CACHED)
    def as_of(pid,market,capture):
        instant=datetime.fromisoformat(capture)
        limit=instant-timedelta(hours=3)
        rows,read,known=player_matches(pid)
        results=[]
        for row,kickoff,versions in rows:
            if kickoff>limit:
                continue
            state=None
            for start,version in versions:
                if start>instant:
                    break
                state=version
            fact=usable(pid,row,state,read) if state else None
            if not fact or fact.get(market) is None:
                continue
            if row["fixture"] not in known:
                # available_at: when his record for this match was first complete and usable. Later versions of
                # the evidence can change the values a later capture sees, never that date.
                known[row["fixture"]]=next(v[1] for _,v in versions if v and usable(pid,row,v,read))
            results.append({**{k:row[k] for k in ("fixture","date","kickoff")},"available_at":known[row["fixture"]],
                            "stat_value":fact[market],"minutes":fact["minutes"],"started":fact["started"]})
        return History(results)  # its stored text and name are worked out once for all the rows that share it
    def evidence_state(pid,upto):
        """Everything this player's start histories can draw on for captures up to a moment: his earlier matches
        and, for each, which downloads counted from when. Nothing later is in it, and no body is read: a download
        never changes, so the same state means the same history for every capture up to then. A match with no
        evidence by then (a season filled in later, say) cannot count for any such capture and is left out."""
        instant=datetime.fromisoformat(upto)
        state=[]
        for row,kickoff,versions in player_matches(pid)[0]:
            known=[[start.isoformat(),version] for start,version in versions if start<=instant] if kickoff<=instant else []
            if known:
                state.append([row["fixture"],row["kickoff"],row["home"],row["away"],row["team"],known])
        return state
    as_of.state=evidence_state
    as_of.historical_fixture=historical_fixture
    as_of.records=records
    as_of.evidence=log
    return as_of


def fixture_club_lookup(club_names, clubs, scheduled):
    canonical = defaultdict(set)
    for cid,row in clubs.items():
        if row.get("name") and not row.get("national"):
            canonical[folded(row["name"])].add(cid)

    @lru_cache(maxsize=None)
    def club_hits(scope, text):
        if not text:
            return set()
        if scope == "champions-league":
            # The native registry includes names such as Bodø/Glimt that the spelling index omits.
            return club_names.find(None,text) or canonical.get(folded(text),set())
        return club_names.find(scope,text)

    def unique(ids):
        return next(iter(ids)) if len(ids)==1 else None

    @lru_cache(maxsize=None)
    def resolve_clubs(scope, kickoff, home_text, away_text, club_text):
        homes,aways=[club_hits(scope,text) for text in (home_text,away_text)]
        possible=[(home,away) for home,away in scheduled.get((scope,kickoff),())
                  if home in homes and away in aways]
        home,away=possible[0] if len(possible)==1 else (unique(homes),unique(aways))
        stated=club_hits(scope,club_text)
        if len(possible)==1:
            stated=stated & {home,away} or stated
        return home,away,unique(stated) or ("unknown" if club_text else None)

    return resolve_clubs


def resolve(args, captured, cutoff, emit=None, unchanged=None, counted=None):
    """captured may be a list or any re-iterable (it is read twice). Joined rows go to emit, or are returned.

    unchanged (fable_forward_skip.Unchanged): a fixture it says is the same as when its rows were last stored is
    not rebuilt; each of its rows that would join goes to counted(row, fixture) instead of emit."""
    root=args.archive
    identity=root/"identity"
    people,clubs,leagues,review=[document(identity/(k+".json")) for k in ("players","clubs","leagues","review")]
    club_names=ClubNames(clubs,leagues,args.golden,document(root/"registry/state.json")["teams"],disputed_keys(review))
    native_clubs={c["ids"]["feed"]:cid for cid,c in clubs.items() if c["ids"].get("feed")}
    native_people={p["ids"]["feed"]:pid for pid,p in people.items() if p["ids"].get("feed")
                   and p.get("status")=="confirmed" and not p.get("merged_into")}

    history_evidence=Path(args.out)/HISTORY_EVIDENCE_FILE if getattr(args,"out",None) else None
    names={}
    requested={}
    outcomes={}
    checked={}
    known={}
    errors={}
    with closing(sqlite3.connect(args.warehouse.resolve().as_uri()+"?mode=ro",uri=True)) as db, \
         closing(sqlite3.connect(":memory:")) as working, closing(sqlite3.connect(":memory:")) as history_working, \
         closing(EvidenceLog(db,args.feed,history_evidence)) as evidence:
        db.execute("begin")
        setup(working)
        setup(history_working)
        candidates=[]
        fixture_rows=[]
        scheduled=defaultdict(set)
        for eid,competition,when,h,a in db.execute("""select match_id,competition,when_utc,home_id,away_id
             from fixture where provider=? and when_utc>=? and when_utc<?""",
             (args.feed,args.first,args.last+"T24")):
            scope=COMPETITIONS.get(competition)
            kickoff=utc(when)
            if not scope or not h or not a or not kickoff or kickoff>=cutoff:
                continue
            known[eid]=scope
            home,away=native_clubs.get(int(h)),native_clubs.get(int(a))
            if home and away and home!=away:
                fixture_rows.append((eid,scope,kickoff,int(h),int(a),home,away))
                scheduled[scope,kickoff].add((home,away))
        clubs_for_fixture=fixture_club_lookup(club_names,clubs,scheduled)

        def name_of(row):
            home,away,stated=clubs_for_fixture(row["scope"],row["kickoff"],row["home_text"],row["away_text"],row.get("club_text"))
            n=dict(source=row.get("source",STATSHUB_SOURCE),event=row["source_event"],kickoff=row["kickoff"],home=home,away=away,
                   name=row["name"],club=stated,source_id=row["source_player"])
            return source_key(n),n

        marks=unchanged_fixtures.NameMarks() if unchanged is not None else None
        for row in captured:
            key,n=name_of(row)
            names.setdefault(key,n)
            requested.setdefault((row["kickoff"],n["home"],n["away"]),set()).add(row["scope"])
            if marks is not None:
                marks.add(key,row)
        for eid,scope,kickoff,h,a,home,away in fixture_rows:
            if scope not in requested.get((kickoff,home,away),set()):
                continue
            try:
                p,why=native_result(db,working,args.feed,eid,h,a,native_people)
            except (AttributeError,TypeError,KeyError,ValueError) as error:
                p,why=None,"invalid-native-evidence"
                errors[eid]=str(error)
            if review.get("bad-sheet/"+eid,{}).get("active_failure"):
                p,why=None,"held-sheet"
            checked[eid]=why
            if not p:
                candidates.append(dict(id=eid,kickoff=kickoff,home=home,away=away,sheet=None,error=why))
                continue
            sheet,facts,market_checks=p
            outcomes[eid]=facts,market_checks
            candidates.append(dict(id=eid,kickoff=kickoff,home=home,away=away,sheet={home:sheet["home"],away:sheet["away"]}))
        decisions=resolve_moviodds_names(people,[n for n in names.values() if n["source"]==MOVIODDS_SOURCE],candidates)
        hub_names=[n for n in names.values() if n["source"]==STATSHUB_SOURCE]
        decisions.update((source_key(r),r) for r in apply_names(people,review,hub_names,candidates,cutoff[:10],squad_observations(root)))
        historical=dated_start_history(db,history_working,args.feed,native_people,evidence)
        same=set()
        if unchanged is not None:
            # One fingerprint per fixture, from everything its joined rows are made of (see fable_forward_skip).
            parts=defaultdict(list)
            for key,c in decisions.items():
                if key in marks and c.get("fixture") in outcomes and supports_primary(c["status"],c["reason"]):
                    pid=people[c["player"]]["ids"]["feed"]
                    parts[c["fixture"]].append([key,*marks.mark(key),c,pid,clubs[c["linked_club"]]["ids"]["feed"],
                                                native_people.get(pid),historical.state(pid,marks.last_capture(key))])
            code=unchanged_fixtures.code_digest()
            for fixture,named in parts.items():
                on_time()
                if unchanged.same(fixture,unchanged_fixtures.fingerprint(fixture,outcomes[fixture],named,HISTORY_RULE,code)):
                    same.add(fixture)
        rows=[]
        emit=emit or rows.append
        reasons=Counter()
        joined_names=set()
        scope_names=set()
        missed=defaultdict(set)
        for row in captured:
            key,_=name_of(row)  # the same key as the first pass: name_of depends only on the row
            c=decisions[key]
            if c.get("fixture"):
                scope_names.add(key)
            reason=c["reason"]
            if not c.get("fixture"):
                reason="no-exact-settled-fixture" if c["home"] and c["away"] else "unresolved-fixture-club"
            elif supports_primary(c["status"],c["reason"]) and c["fixture"] in outcomes:
                joined_names.add(key)
                pid=people[c["player"]]["ids"]["feed"]
                tid=clubs[c["linked_club"]]["ids"]["feed"]
                facts,checks=outcomes[c["fixture"]]
                f=facts.get(pid) or {}
                if f.get("native_club")==tid and "started" in f and (f.get("minutes") or 0)>0 and f.get(row["market"]) is not None and checks[row["market"]]=="agree":
                    if c["fixture"] in same:
                        unchanged.rows_not_rebuilt+=1
                        if counted:
                            counted(row,c["fixture"])
                        continue
                    payload={k:row[k] for k in row if k!="decimal_odds"}
                    payload.update(date=row["kickoff"][:10],fixture=c["fixture"],price=row["decimal_odds"],
                         player_identity_id=c["player"],native_player=pid,native_club=tid,outcome_value=f[row["market"]],
                         identity_rule=c["reason"],identity_status=c["status"],capture_label=label(row),
                         minutes=f["minutes"],position=f["position"],started=f["started"],
                         **{m:f.get(m) for m in MARKET_FIELDS})
                    payload["starts_history"]=historical(pid,row["market"],row["captured_at"])
                    emit(payload)
                    continue
                reason="market-check-"+checks[row["market"]] if checks[row["market"]]!="agree" else "no-verified-player-outcome"
            b=(row["kind"],canonical_book(row["book"]),row["market"],row.get("source",STATSHUB_SOURCE))
            reasons[*b,reason]+=1
            missed[b].add(key)
        coverage={}
        for source in (STATSHUB_SOURCE,MOVIODDS_SOURCE):
            requested_names={k for k in names if k[0]==source}
            total=len(requested_names)
            joined=len(joined_names & requested_names)
            coverage[source]=dict(requested_player_fixtures=total,verified_player_fixtures=joined,
                exact_fixture_player_fixtures=len(scope_names & requested_names),unmatched_player_fixtures=total-joined,
                share_verified=round(joined/total,6) if total else None)
    return rows,coverage,reasons,missed,known,checked,errors


def t50(row):
    return row["capture_label"]=="T-50" and -60 <= row["offset_minutes"] <= -40


def canonical_book(book):
    return "Bet365" if book.casefold()=="bet365" else book


def contract(row):
    return tuple(row[k] for k in ("fixture","player_identity_id","market","line","side"))


def agreement_window(offset):
    if -60 <= offset <= -40:
        return "T-50"
    if -20 <= offset < 0:
        return "T-10"
    return "earlier" if offset < -60 else "between"


def new_agreement_counts():
    return Counter(), defaultdict(Counter), defaultdict(Counter)


def add_agreement_counts(rows, counts):
    """Add one batch of rows to the Bet365 agreement counts. Every comparison stays inside one contract
    (fixture, player, market, line, side), so batches that keep a fixture's rows together add up exactly."""
    total, windows, markets = counts
    movi, hub = defaultdict(list), {}
    for row in rows:
        if row["kind"]!="price" or canonical_book(row["book"])!="Bet365":
            continue
        group = contract(row), agreement_window(row["offset_minutes"])
        at = datetime.fromisoformat(row["captured_at"])
        if row.get("source")==MOVIODDS_SOURCE:
            movi[group].append((at,row))
            for bucket in (total,windows[group[1]],markets[row["market"]]):
                bucket["moviodds_quotes"]+=1
        else:
            hub.setdefault((group,at),[]).append(row["price"])
    for (group,at),prices in hub.items():
        market = group[0][2]
        buckets = (total,windows[group[1]],markets[market])
        for bucket in buckets:
            bucket["statshub_quotes"]+=1
        if len(set(prices))!=1:
            for bucket in buckets:
                bucket["ambiguous_statshub"]+=1
            continue
        candidates = [(abs((then-at).total_seconds()),then,quote["price"])
                      for then,quote in movi.get(group,()) if abs((then-at).total_seconds())<=300]
        if not candidates:
            continue
        _, then, price = min(candidates)
        ambiguous = any(t==then and p!=price for _,t,p in candidates)
        rounded = lambda p: Decimal(str(p)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        for bucket in buckets:
            if ambiguous:
                bucket["ambiguous_moviodds"]+=1
            else:
                bucket["compared"]+=1
                bucket["agree"]+=rounded(price)==rounded(prices[0])
    return counts


def agreement_summary(counts):
    total, windows, markets = counts

    def summarize(counts):
        return dict(statshub_quotes=counts["statshub_quotes"],moviodds_quotes=counts["moviodds_quotes"],
                    compared=counts["compared"],agree=counts["agree"],differ=counts["compared"]-counts["agree"],
                    statshub_without_comparison=counts["statshub_quotes"]-counts["compared"],
                    ambiguous_statshub=counts["ambiguous_statshub"],ambiguous_moviodds=counts["ambiguous_moviodds"],
                    agreement_rate=counts["agree"]/counts["compared"] if counts["compared"] else None)

    return dict(max_quote_gap_seconds=300,decimal_price_places=2,total=summarize(total),
                by_window={k:summarize(windows[k]) for k in ("T-50","T-10","earlier","between")},
                by_market={k:summarize(v) for k,v in sorted(markets.items())})


def bet365_agreement(rows):
    return agreement_summary(add_agreement_counts(rows, new_agreement_counts()))


def with_theo(rows):
    matches=defaultdict(list)
    for row in rows:
        if row["kind"]=="theo" and row.get("theo_schema")!=2:
            continue
        matches[contract(row)].append(row)
    for entries in matches.values():
        bet365=[r for r in entries if r["kind"]=="price" and r.get("source")!=MOVIODDS_SOURCE
                and r["book"].casefold()=="bet365" and r["capture_label"]=="T-50"]
        theo=[r for r in entries if r["kind"]=="theo" and r.get("theo_selected") and r["capture_kind"]=="value-fixture"
              and r["capture_label"]=="T-50"]
        descriptive=sorted((r for r in entries if r["kind"]=="theo" and r.get("theo_selected")
                            and r["capture_kind"]=="value-bets"),key=lambda r:r["captured_at"],reverse=True)
        for row in entries:
            if row["kind"]!="price":
                continue
            capture=datetime.fromisoformat(row["captured_at"])
            def nearest(prices):
                return min(prices,key=lambda p:(abs((datetime.fromisoformat(p["captured_at"])-capture).total_seconds()),
                                                 p["captured_at"],p["key"]),default=None)
            current_b= row if row in bet365 else nearest([r for r in bet365 if t50(r)]) or nearest(bet365)
            current_t=nearest([r for r in theo if t50(r)]) or nearest(theo)
            early=next((r for r in descriptive if datetime.fromisoformat(r["captured_at"])<=capture),None)
            issues=[] if row.get("source")!=MOVIODDS_SOURCE and t50(row) else ["quote-not-T-50"]
            for key,item in (("bet365",current_b),("theo",current_t)):
                if not item:
                    issues.append(key+"-missing")
                elif not t50(item):
                    issues.append(key+"-outside")
            yield dict(row,source=row.get("source",STATSHUB_SOURCE),
                source_book=row["book"],book=canonical_book(row["book"]),bet365_t50_captured_at=current_b["captured_at"] if current_b else None,
                theo_t50_captured_at=current_t["captured_at"] if current_t else None,
                theo_t50_fair_odds=current_t["price"] if current_t else None,
                theo_t50_model=current_t.get("theo_model") if current_t else None,
                theo_t50_horizon=current_t.get("theo_horizon") if current_t else None,
                theo_descriptive_at=early["captured_at"] if early else None,
                theo_descriptive_fair_odds=early["price"] if early else None,
                theo_descriptive_model=early.get("theo_model") if early else None,
                theo_descriptive_horizon=early.get("theo_horizon") if early else None,
                t50_status=";".join(issues) if issues else "eligible")


def atomic_json(path,data):
    tmp=path.with_name(path.name+"."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    os.replace(tmp,path)


def publish_readme(folder,report):
    verified=report["identity"]
    count=verified["verified_player_fixtures"]
    total=verified["requested_player_fixtures"]
    coverage=f"{count} of {total} ({count/total:.1%})" if total else "0 of 0"
    template=Path(__file__).with_name("fable_forward_readme.md").read_text(encoding="utf-8-sig")
    rendered=template.replace("{{first_capture}}",report["first_joined_capture"] or "pending")
    rendered=rendered.replace("{{identity_coverage}}",coverage)
    tmp=folder/("README-"+uuid4().hex+".tmp")
    tmp.write_text(rendered,encoding="utf-8")
    os.replace(tmp,folder/"README.md")


def deliver(args, rows, report, ladder_rows=(), before_publish=None, unchanged=None):
    args.out.mkdir(parents=True,exist_ok=True)
    # closing(): Windows cannot remove or replace a database file that still has an open handle.
    with closing(sqlite3.connect(args.out/"forward.sqlite3")) as db, db:
        added,collision=append(db,rows)
        if unchanged is not None:
            unchanged.record(db,report["as_of"])  # only now: the rows these fingerprints cover are in the ledger
        ladder_added,ladder_conflicts=append_ladder(db,ladder_rows)
        if before_publish:
            before_publish()
        report.update(theo_full_ladder_added=ladder_added,theo_full_ladder_conflicts=ladder_conflicts,
                      stored_theo_full_ladder=db.execute("select count(*) from theo_full_ladder").fetchone()[0],
                      stored_start_histories=db.execute("select count(*) from start_histories").fetchone()[0],
                      stored_contexts=db.execute("select count(*) from contexts").fetchone()[0])
        checking=time.monotonic()
        if db.execute("pragma quick_check").fetchone()!=("ok",):
            raise ValueError("Forward SQLite integrity check failed")
        if "run" in report:  # part of the export stage: shown on its own, as it grows with the ledger and the export no longer does
            report["run"]["integrity_check_seconds"]=round(time.monotonic()-checking,1)
        db.execute("begin immediate")
        return publish_by_date(args,db,report,added,collision)


def observation_groups(db):
    """Yield the stored observations one fixture at a time, in ledger order (date, fixture, captured_at, key).

    Only one fixture's rows are decoded at once, so memory stays flat however large the ledger grows.
    Every pairing (with_theo, Bet365 agreement) is inside one contract, and a contract belongs to one fixture.
    A fixture stored under two dates (rescheduled) is kept together and emitted with its last date."""
    keys=db.execute("select distinct date,fixture from observations order by date,fixture").fetchall()
    dates=Counter(fixture for _,fixture in keys)
    last={fixture:i for i,(_,fixture) in enumerate(keys)}
    held=defaultdict(list)
    ledger=Ledger(db)
    for i,(day,fixture) in enumerate(keys):
        rows=list(ledger.rows("where date=? and fixture=? order by captured_at,key",(day,fixture)))
        if dates[fixture]==1:
            yield rows
            continue
        held[fixture].extend(rows)
        if last[fixture]==i:
            yield held.pop(fixture)


def fixture_dates(db):
    """(fixture, [dates]) in the order observation_groups emits fixtures: a fixture stored under two dates
    (rescheduled) comes once, at its last date."""
    keys=db.execute("select distinct date,fixture from observations order by date,fixture").fetchall()
    dates=defaultdict(list)
    for day,fixture in keys:
        dates[fixture].append(day)
    last={fixture:i for i,(_,fixture) in enumerate(keys)}
    for i,(_,fixture) in enumerate(keys):
        if last[fixture]==i:
            yield fixture,dates[fixture]


def contract_batches(db, fixtures=None):
    """Yield the ledger one contract (fixture, player, market, line, side) at a time, in the order with_theo
    would emit a whole fixture: contracts by first appearance, rows in ledger order. Every pairing
    (T-50, Theo, Bet365 agreement) stays inside one contract, so the export is the same, with one
    contract in memory instead of one fixture (a fixture can hold 150,000 rows).

    fixtures: (fixture, its stored dates) pairs to read; the whole ledger when left out."""
    match=" from observations where date=? and fixture=?"
    ledger=Ledger(db)
    for fixture,days in (fixture_dates(db) if fixtures is None else fixtures):
        first,others=Counter(),set()
        position=0
        for day in days:
            for *c,kind,schema in db.execute("select player_identity_id,market,line,side,kind,"
                                              "json_extract(payload,'$.theo_schema')"+match+" order by captured_at,key",(day,fixture)):
                c=tuple(c)
                if kind=="theo" and schema!=2:
                    others.add(c)  # with_theo leaves these out of the pairing; counted, never exported
                    continue
                if c not in first:
                    first[c]=position
                    position+=1
        order=sorted(first,key=first.get)+sorted(others-first.keys(),key=repr)
        for c in order:
            rows=[]
            for day in days:
                rows.extend(ledger.rows(
                    "where date=? and fixture=? and player_identity_id=? and market=? and line=? and side=? order by captured_at,key",
                    (day,fixture,*c)))
            yield rows


def check_projected(projected):
    assert all(r["book"]!="Theo" and r["price"]>1 and r["offset_minutes"]<0 for r in projected)
    assert all(h["available_at"] and datetime.fromisoformat(h["available_at"])<=datetime.fromisoformat(r["captured_at"])
               and datetime.fromisoformat(h["kickoff"])<=datetime.fromisoformat(r["captured_at"])-timedelta(hours=3)
               for r in projected for h in r["starts_history"])
    for r in projected:
        if r["t50_status"]=="eligible":
            assert all(-60 <= (datetime.fromisoformat(r[k])-datetime.fromisoformat(r["kickoff"])).total_seconds()/60 <= -40
                       for k in ("bet365_t50_captured_at","theo_t50_captured_at"))


def publish(args,all_rows,report,added,collision):
    return publish_groups(args,[all_rows],report,added,collision)


class ExportCounts:
    """What the report says about the exported rows. Counts of separate fixtures add up, so they can be kept
    per date and summed."""

    def __init__(self):
        self.prices=self.theo=self.superseded=self.with_history=0
        self.first_capture=None
        self.by_source,self.t50=Counter(),Counter()
        self.agreement=new_agreement_counts()

    def add(self, rows, projected):
        self.prices+=len(projected)
        self.theo+=sum(r["kind"]=="theo" and r.get("theo_schema")==2 for r in rows)
        self.superseded+=sum(r["kind"]=="theo" and r.get("theo_schema")!=2 for r in rows)
        self.earliest(min((r["captured_at"] for r in rows),default=None))
        add_agreement_counts(projected,self.agreement)
        self.by_source.update(r["source"] for r in projected)
        self.t50.update(r["t50_status"] for r in projected)
        self.with_history+=sum(bool(r["starts_history"]) for r in projected)

    def earliest(self, first):
        if first is not None and (self.first_capture is None or first<self.first_capture):
            self.first_capture=first

    def saved(self):
        total,windows,markets=self.agreement
        return dict(prices=self.prices,theo=self.theo,superseded=self.superseded,with_history=self.with_history,
                    first_capture=self.first_capture,by_source=dict(self.by_source),t50=dict(self.t50),
                    agreement=[dict(total),{k:dict(v) for k,v in windows.items()},{k:dict(v) for k,v in markets.items()}])

    def merge(self, saved):
        self.prices+=saved["prices"]
        self.theo+=saved["theo"]
        self.superseded+=saved["superseded"]
        self.with_history+=saved["with_history"]
        self.earliest(saved["first_capture"])
        self.by_source.update(saved["by_source"])
        self.t50.update(saved["t50"])
        total,windows,markets=saved["agreement"]
        self.agreement[0].update(total)
        for mine,theirs in ((self.agreement[1],windows),(self.agreement[2],markets)):
            for key,counts in theirs.items():
                mine[key].update(counts)

    def into(self, report, added, collision):
        report.update(rows_appended=added,existing_conflicts=collision,stored_prices=self.prices,
                      stored_theo=self.theo,
                      superseded_theo=self.superseded,
                      first_joined_capture=self.first_capture,
                      bet365_source_agreement=agreement_summary(self.agreement),
                      stored_prices_by_source=dict(self.by_source),
                      t50_status=dict(self.t50),
                      covered_prices_with_history=self.with_history)


def export_rows(stream, groups, counts):
    """Write the export rows of these contract groups to a CSV text stream, without a header."""
    writer=csv.DictWriter(stream,fieldnames=DATASET_FIELDS,extrasaction="ignore")
    for rows in groups:
        on_time()
        projected=list(with_theo(rows))
        assert len(projected)==sum(r["kind"]=="price" for r in rows)
        check_projected(projected)
        writer.writerows(dict(r, starts_history=history_csv(r["starts_history"])) for r in projected)
        counts.add(rows,projected)


def export_header():
    stream=io.StringIO(newline="")
    csv.DictWriter(stream,fieldnames=DATASET_FIELDS).writeheader()
    return stream.getvalue()


def write_reports(args, report):
    atomic_json(args.out/("report-"+report["as_of"][:10]+".json"),report)
    atomic_json(args.out/"report.json",report)
    publish_readme(args.out,report)
    return report


def publish_groups(args,groups,report,added,collision):
    """Write quotes.csv.gz and the report from fixture groups, streaming: nothing holds the whole ledger."""
    counts=ExportCounts()
    tmp=args.out/("quotes-"+uuid4().hex+".tmp")
    try:
        with gzip.open(tmp,"wt",encoding="utf-8",newline="") as stream:
            stream.write(export_header())
            export_rows(stream,groups,counts)
        os.replace(tmp,args.out/"quotes.csv.gz")
    finally:
        if tmp.exists():
            tmp.unlink()
    counts.into(report,added,collision)
    return write_reports(args,report)


def publish_by_date(args, db, report, added, collision):
    """Write the export one fixture date at a time, only for dates whose ledger rows changed, then put
    quotes.csv.gz together from the date files (see fable_forward_bydate). Same text and report as publish_groups."""
    store=by_date.DateFiles(args.out)
    everything=getattr(args,"full_export",False)
    saved={} if everything else store.load()
    code=unchanged_fixtures.code_digest()
    header=export_header().encode("utf-8")
    plan=list(by_date.fixture_plan(db))
    marks={day:by_date.signature(parts,code,DATASET_FIELDS) for day,_,parts in plan}
    fixtures={day:named for day,named,_ in plan}
    dates,written={},set()

    def write(day):
        counts=ExportCounts()
        entry=store.write(day,header,lambda stream: export_rows(stream,contract_batches(db,fixtures[day]),counts))
        entry.update(signature=marks[day],counts=counts.saved())
        dates[day]=entry
        written.add(day)
        store.save({**saved,**dates})  # a run stopped later keeps the dates it finished

    for day in marks:
        on_time()
        kept=store.current(saved,day,marks[day])
        if kept is None:
            write(day)
        else:
            dates[day]=kept
    removed=store.prune(dates)
    store.save(dates)
    target=args.out/"quotes.csv.gz"
    damaged=store.assemble(target,header,dates)
    if damaged:  # a kept file no longer matches its recorded hash: make those dates again, once
        for day in damaged:
            write(day)
        store.save(dates)
        if store.assemble(target,header,dates):
            raise ValueError("Forward export: date files do not match their recorded hashes")
    totals=ExportCounts()
    for entry in dates.values():
        totals.merge(entry["counts"])
    totals.into(report,added,collision)
    if "run" in report:
        report["run"]["export"]=dict(dates_written=len(written),dates_kept=len(dates)-len(written),dates_removed=removed,
                                     rebuilt_because="asked" if everything else None)
    return write_reports(args,report)


class JoinedTally:
    """Counts what run() reports about the joined rows while they stream to the scratch table."""

    def __init__(self, store):
        self.store=store
        self.metrics=defaultdict(Counter)
        self.prices=self.theo=self.movi=self.seen=0
        self.price_fixtures,self.any_fixtures,self.movi_fixtures=set(),set(),set()

    def __call__(self, row):
        self.store(row)
        self.count(row,row["fixture"])

    def count(self, row, fixture):
        """Count a row that joins to this fixture. A row of an unchanged fixture is counted without being rebuilt."""
        self.seen+=1
        if self.seen%20000==0:
            on_time()
        self.metrics[row["kind"],canonical_book(row["book"]),row["market"],row.get("source",STATSHUB_SOURCE)]["joined"]+=1
        self.any_fixtures.add(fixture)
        if row["kind"]!="price":
            self.theo+=1
            return
        self.prices+=1
        self.price_fixtures.add(fixture)
        if row.get("source")==MOVIODDS_SOURCE:
            self.movi+=1
            self.movi_fixtures.add(fixture)


def run(args):
    """Join the 14-day window with flat memory: rows go to an on-disk scratch table, never to lists."""
    cutoff=now_utc()
    clock,stages=time.monotonic(),{}

    def stage(name):
        nonlocal clock
        now=time.monotonic()
        stages[name]=round((now-clock)/60,2)
        clock=now

    root=guard.scratch_root()
    if root is not None:
        root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fable-forward-",dir=root) as folder:
        guard.keep_temp_files_in(folder)
        scratch=Scratch(folder)
        try:
            inputs,bad,moviodds=scan_inputs(args,cutoff,scratch.add_raw)
            ladder_rows,ladder_errors=read_ladder(args.value,args.first,args.last,cutoff)
            stage("read_inputs")
            chosen=choose_staged(scratch)
            scratch.drop("raw")
            stage("choose")
            tally=JoinedTally(scratch.add_joined)
            settled=unchanged_fixtures.Unchanged.load(args.out/"forward.sqlite3",cutoff,getattr(args,"full",False),
                                                      getattr(args,"full_every_days",unchanged_fixtures.FULL_EVERY_DAYS))
            _,coverage,reasons,missed,known,checked,errors=resolve(args,scratch.chosen(),cutoff,emit=tally,
                                                                    unchanged=settled,counted=tally.count)
            scratch.drop("chosen")
            stage("resolve")
            metrics=tally.metrics
            for (kind,book,market,source,reason),n in reasons.items():
                metrics[kind,book,market,source][reason]+=n
            for b,players in missed.items():
                metrics[b]["unmatched_players"]=len(players)
            all_books=[dict(kind=k[0],book=k[1],market=k[2],source=k[3],**m) for k,m in sorted(metrics.items())]
            moviodds.update(joined_prices=tally.movi,joined_fixtures=len(tally.movi_fixtures))
            revision=args.archive/"revision.txt"
            archive_revision=revision.read_text(encoding="ascii").strip() if revision.is_file() else None
            report=dict(as_of=cutoff,archive_revision=archive_revision,first_fixture_date=args.first,last_fixture_date=args.last,
                 leagues=list(LEAGUES.values()),fixtures_seen=len(known),fixtures_with_prices_joined=len(tally.price_fixtures),
                 fixtures_with_any_row_joined=len(tally.any_fixtures),prices_joined=tally.prices,
                 theo_quotes_joined=tally.theo, pricing_inputs=len(inputs), input_errors={**bad,**ladder_errors},
                 observed_prices=chosen["observed_prices"],first_saved_capture=chosen["first_saved_capture"],
                 quote_conflicts=chosen["quote_conflicts"],at_or_after_kickoff=chosen["at_or_after_kickoff"],
                 identity=coverage[STATSHUB_SOURCE],
                 identity_by_source=coverage,moviodds_archive=moviodds,
                 fixtures_by_check=dict(Counter(checked.values())),held_body_errors=errors,by_book_and_market=all_books)
            run_stats=dict(scratch_rows=scratch.raw_rows,joined_rows=scratch.joined_rows,minutes_by_stage=stages,
                           start_history_rule=HISTORY_RULE,unchanged_fixtures=settled.summary(),
                           memory_cap_mb=getattr(args,"memory_cap_mb",None),memory_cap_applied=getattr(args,"memory_cap_applied",False),
                           preflight=getattr(args,"preflight",None))
            report["run"]=run_stats
            result=deliver(args,scratch.joined(),report,ladder_rows,before_publish=lambda: stage("append"),unchanged=settled)
            stage("export")
            run_stats["peak_memory_mb"]=guard.peak_memory_mb()
            atomic_json(args.out/("report-"+report["as_of"][:10]+".json"),report)
            atomic_json(args.out/"report.json",report)
            return result
        finally:
            scratch.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    today=date.today()
    p.add_argument("--first",type=date.fromisoformat,default=today-timedelta(days=14))
    p.add_argument("--last",type=date.fromisoformat,default=today)
    p.add_argument("--props",type=Path,default=DEFAULT_ROOT/"benchmark/statshub-props")
    p.add_argument("--value",type=Path,default=DEFAULT_ROOT/"benchmark/statshub")
    p.add_argument("--warehouse",type=Path,default=DEFAULT_ROOT/"private-archive/football-warehouse/football.sqlite3")
    p.add_argument("--out",type=Path,default=DEFAULT_ROOT/"benchmark/fable-shots/forward")
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--golden",type=Path,required=True)
    p.add_argument("--feed",default="bsd")
    p.add_argument("--memory-cap-mb",type=int,default=2048,help="per-process memory limit on Windows; 0 turns it off")
    p.add_argument("--min-free-gb",type=float,default=10,help="refuse to start with less free space on the output or scratch drive")
    p.add_argument("--min-commit-headroom-gb",type=float,default=4,help="refuse to start with less Windows commit headroom")
    p.add_argument("--deadline-minutes",type=float,default=225,
                   help="stop cleanly after this long (keep it under the scheduled task's limit); 0 turns it off")
    p.add_argument("--full",action="store_true",help="rebuild every fixture, also those with nothing changed")
    p.add_argument("--full-every-days",type=float,default=unchanged_fixtures.FULL_EVERY_DAYS,
                   help="rebuild every fixture when the last full run is this old; 0: only with --full")
    p.add_argument("--full-export",action="store_true",help="write every date file of the export again")
    p.add_argument("--stale-scratch-hours",type=float,default=6,
                   help="at start, remove scratch folders of earlier runs untouched for this long")
    args=p.parse_args()
    if args.first>args.last:
        p.error("--first must be no later than --last")
    args.first,args.last=args.first.isoformat(),args.last.isoformat()
    scratch=guard.scratch_root()
    removed=guard.remove_stale_scratch(scratch,"fable-forward-",args.stale_scratch_hours)
    if removed:
        print("Removed old scratch left by an interrupted run: "+", ".join(removed),file=sys.stderr)
    try:
        args.preflight=guard.preflight([args.out]+([scratch] if scratch else []),args.min_free_gb,args.min_commit_headroom_gb)
    except guard.StartRefused as refused:
        print(str(refused),file=sys.stderr)
        sys.exit(3)
    args.memory_cap_applied=guard.apply_memory_cap(args.memory_cap_mb)
    set_deadline(args.deadline_minutes)
    try:
        print(json.dumps(run(args),indent=2,ensure_ascii=False))
    except DeadlineReached:
        print(f"Stopped: the forward join reached its {args.deadline_minutes:g}-minute limit. Any append in progress was "
              "rolled back; the previous export was kept.",file=sys.stderr)
        sys.exit(5)
    except MemoryError:
        print(f"Stopped: the forward join reached its {args.memory_cap_mb} MB memory cap. Any append in progress was rolled back.",file=sys.stderr)
        sys.exit(4)


if __name__=="__main__":
    main()
