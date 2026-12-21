"""The export kept one file per fixture date, so a night writes only the dates whose ledger rows changed.

The export used to read the whole ledger and write the whole of quotes.csv.gz every night, so its time grew
with every day stored. A fixture's export rows are made from that fixture's ledger rows and nothing else, and
the ledger only ever gains rows, so:
  - quotes-by-date/YYYY-MM-DD.csv.gz holds the rows of the fixtures whose last stored date is that day (a moved
    fixture is exported once, under its last date, as before);
  - a date is written again only when its mark changes: the number of ledger rows and the newest row of each of
    its fixtures, read from the index alone, plus the export code;
  - quotes.csv.gz is put together from the date files by copying bytes. Unzipped it is the same text as before.

Each date file is two gzip parts: the header line, then the rows. A gzip file may hold several parts, so every
date file opens as a normal CSV with its header, and the rows part can be copied on its own into the whole file.
The files are written without clock times, so the same rows always give the same bytes.

index.json lists each date's mark, size, hash and saved counts for the report. Everything here can be deleted:
the next run makes it again from the ledger.
"""
import gzip
import hashlib
import io
import json
import os
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

FOLDER = "quotes-by-date"
INDEX = "index.json"
FORMAT = 1
BLOCK = 1 << 20
# One pass over the observation_day index: no table row is read.
PLAN_QUERY = "select date,fixture,count(*),max(rowid) from observations group by date,fixture order by date,fixture"


def member(data):
    """One gzip part holding these bytes, with no clock time inside."""
    return gzip.compress(data,mtime=0)


def fixture_plan(db):
    """Yield (date, [(fixture, its stored dates)], mark parts) in export order.

    The order is the one the export has always used: fixtures by (date, fixture), a fixture stored under two
    dates coming once, at its last one."""
    keys = db.execute(PLAN_QUERY).fetchall()
    dates,marks = defaultdict(list),defaultdict(list)
    for day,fixture,count,newest in keys:
        dates[fixture].append(day)
        marks[fixture].append([day,count,newest])
    last = {fixture:i for i,(_,fixture,_,_) in enumerate(keys)}
    held = {}
    for i,(day,fixture,_,_) in enumerate(keys):
        if last[fixture] == i:
            held.setdefault(day,[]).append(fixture)
    for day,fixtures in held.items():
        yield day,[(f,dates[f]) for f in fixtures],[[f,marks[f]] for f in fixtures]


def signature(parts, code, fields):
    text = json.dumps([FORMAT,code,list(fields),parts],sort_keys=True,ensure_ascii=False,separators=(",",":"))
    return hashlib.sha256(text.encode()).hexdigest()


class DateFiles:
    def __init__(self, out):
        self.out = Path(out)
        self.folder = self.out/FOLDER

    def path(self, day):
        return self.folder/(day+".csv.gz")

    def load(self):
        """The saved index, or nothing if it is missing, unreadable or from another format."""
        try:
            saved = json.loads((self.folder/INDEX).read_text(encoding="utf-8"))
        except (OSError,ValueError):
            return {}
        if not isinstance(saved,dict) or saved.get("format") != FORMAT or not isinstance(saved.get("dates"),dict):
            return {}
        return saved["dates"]

    def save(self, dates):
        self.folder.mkdir(parents=True,exist_ok=True)
        tmp = self.folder/(INDEX+"."+uuid4().hex+".tmp")
        try:
            tmp.write_text(json.dumps(dict(format=FORMAT,dates=dates),ensure_ascii=False)+"\n",encoding="utf-8")
            os.replace(tmp,self.folder/INDEX)
        finally:
            if tmp.exists():
                tmp.unlink()

    def current(self, index, day, mark):
        """The saved entry for this date if its mark is the same and its file is there at the recorded size."""
        entry = index.get(day)
        if not isinstance(entry,dict) or entry.get("signature") != mark:
            return None
        try:
            return entry if self.path(day).stat().st_size == entry.get("bytes") else None
        except OSError:
            return None

    def write(self, day, header, write_rows):
        """Write one date file: the header part, then the rows part from write_rows(text stream)."""
        self.folder.mkdir(parents=True,exist_ok=True)
        tmp = self.folder/(day+"-"+uuid4().hex+".tmp")
        try:
            with open(tmp,"wb") as raw:
                raw.write(member(header))
                rows_at = raw.tell()
                with gzip.GzipFile(filename="",fileobj=raw,mode="wb",mtime=0) as packed, \
                     io.TextIOWrapper(packed,encoding="utf-8",newline="") as text:
                    write_rows(text)
            digest,size = hashlib.sha256(),0
            with open(tmp,"rb") as raw:
                for block in iter(lambda: raw.read(BLOCK),b""):
                    digest.update(block)
                    size += len(block)
            os.replace(tmp,self.path(day))
        finally:
            if tmp.exists():
                tmp.unlink()
        return dict(rows_at=rows_at,bytes=size,sha256=digest.hexdigest())

    def prune(self, keep):
        """Remove date files that no fixture belongs to any more, and files left by a stopped run."""
        removed = 0
        if self.folder.is_dir():
            for path in self.folder.iterdir():
                if path.name.endswith(".csv.gz") and path.name[:-7] not in keep:
                    path.unlink()
                    removed += 1
                elif path.name.endswith(".tmp"):
                    path.unlink()
        return removed

    def assemble(self, target, header, dates):
        """Write the whole export from the date files. dates: {day: entry} in export order.

        Every file is checked against its recorded hash while it is copied. Returns the dates that failed the
        check; if there are any, the target is left as it was."""
        tmp = self.out/("quotes-"+uuid4().hex+".tmp")
        bad = []
        try:
            with open(tmp,"wb") as whole:
                whole.write(member(header))
                for day,entry in dates.items():
                    digest,left = hashlib.sha256(),entry["rows_at"]
                    try:
                        with open(self.path(day),"rb") as part:
                            while left:
                                block = part.read(min(left,BLOCK))
                                if not block:
                                    break
                                digest.update(block)
                                left -= len(block)
                            for block in iter(lambda: part.read(BLOCK),b""):
                                digest.update(block)
                                whole.write(block)
                    except OSError:
                        bad.append(day)
                        continue
                    if left or digest.hexdigest() != entry["sha256"]:
                        bad.append(day)
            if not bad:
                os.replace(tmp,target)
        finally:
            if tmp.exists():
                tmp.unlink()
        return bad
