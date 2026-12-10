"""Reconcile outfield starter lists against the saved SQLite prices and verified native sheets."""
import csv
import gzip
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from football_prop_projection import archive_fixtures


def document(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes())


def verify(folder,archive):
    db=sqlite3.connect((folder/"shots.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)
    books=defaultdict(set)
    for fixture,club,player,market,rule,effective in db.execute("""
        select distinct fixture,club,native_player,market,rule,(qualified_at<=kickoff)
        from offer_audit where source='paddy-power' and quote_status='pre-match'
        and market in ('shots','shots_on_target')
        and status in ('confirmed','probable') and rule in ('verified-sheet','repeated-near-match')"""):
        key=(fixture,club,player)
        books[key,"all"].add(market)
        if rule=="verified-sheet":
            books[key,"exact"].add(market)
        if rule=="verified-sheet" or effective:
            books[key,"kickoff"].add(market)
    clubs=document(archive/"identity/clubs.json")
    native={r["ids"]["feed"]:k for k,r in clubs.items() if "feed" in r["ids"]}
    fixtures={f["id"]:f for f in archive_fixtures(archive,document(folder/"prop-name-evidence.json.gz")["fixtures"],
              native,document(archive/"identity/verified-lineups.json.gz"),document(archive/"identity/review.json"))}
    coverage=document(folder/"starter-coverage.json.gz")
    checked=Counter()
    for row in coverage["fixtures"]:
        if row["status"]!="assessed":
            continue
        missing=[]
        qualified_later=[]
        counts=Counter()
        for club,side in fixtures[row["fixture"]]["starters"].items():
            for player,name,pos in side:
                if pos.strip().upper() in {"G","GK","GOALKEEPER"}:
                    counts["goalkeepers"]+=1
                    continue
                counts["starters"]+=1
                key=row["fixture"],club,player
                markets=books[key,"all"]
                counts["missing_exact_only"]+=int(not books[key,"exact"])
                counts["missing_at_kickoff"]+=int(not books[key,"kickoff"])
                for m in ("shots","shots_on_target"):
                    counts["missing_"+m]+=int(m not in markets)
                if not markets:
                    missing.append((club,player,name))
                elif not books[key,"kickoff"]:
                    qualified_later.append((club,player,name))
        counts["missing"]=len(missing)
        for group,expected in (("missing_players",missing),("qualified_later",qualified_later)):
            assert Counter(expected)==Counter((s["club"],s["native_player"],s["name"]) for s in row[group]),row["fixture"]
        assert all(row[k]==v for k,v in counts.items()),row["fixture"]
        checked.update(counts)
    assert all(coverage["totals"][k]==v for k,v in checked.items())
    print(json.dumps(checked))


if __name__=="__main__":
    verify(*map(Path,sys.argv[1:]))
