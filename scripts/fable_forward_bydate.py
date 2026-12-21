"""The export kept one file per fixture date, so a night writes only the dates whose ledger rows changed.

The export used to read the whole ledger and write the whole of quotes.csv.gz every night, so its time grew
with every day stored. A fixture's export rows are made from that fixture's ledger rows and nothing else, and
the ledger only ever gains rows, so:
  - quotes-by-date/YYYY-MM-DD.csv.gz holds the rows of the fixtures whose last stored date is that day (a moved
    fixture is exported once, under its last date, as before);
  - a date is written again only when its mark changes: the number of ledger rows and the newest row of each of
    its fixtures, read from the index alone, plus the export code;
  - quotes.csv.gz is put together from the date files by copying bytes. Unzipped it is the same text as before.

Every file is one plain gzip part, so any reader opens it (a file of several gzip parts joined end to end is
read only as far as the first part by some readers, Windows PowerShell 5.1 among them). Inside a date file the
header line and the rows are packed as two runs that each end on a full flush: a run then stands on its own,
with no reference into the bytes before it, so the packed rows can be copied as they are into the whole file.
The whole file's checksum is worked out from the dates' checksums, without reading the rows again.
The files are written without clock times, so the same rows always give the same bytes.

index.json lists each date's mark, size, hash and saved counts for the report. Everything here can be deleted:
the next run makes it again from the ledger.
"""
import hashlib
import io
import json
import os
import zlib
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

FOLDER = "quotes-by-date"
INDEX = "index.json"
FORMAT = 2  # 1 joined several gzip parts; never merged
BLOCK = 1 << 20
# One pass over the observation_day index: no table row is read.
PLAN_QUERY = "select date,fixture,count(*),max(rowid) from observations group by date,fixture order by date,fixture"


GZIP_START = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"  # deflate, no name, no clock time, best compression, any system
LAST_BLOCK = b"\x03\x00"  # an empty final deflate block: closes a stream made of flushed runs


def _times(matrix, vector):
    total,i = 0,0
    while vector:
        if vector & 1:
            total ^= matrix[i]
        vector >>= 1
        i += 1
    return total


def _square(matrix):
    return [_times(matrix,row) for row in matrix]


def crc32_combine(first, second, second_length):
    """The CRC-32 of two byte strings joined, from the CRC of each and the length of the second (as zlib's C
    function of the same name; Python's zlib does not offer it)."""
    if second_length <= 0:
        return first
    odd = [0xedb88320]+[1<<n for n in range(31)]  # the operator for one zero bit
    even = _square(odd)                              # two zero bits
    odd = _square(even)                              # four
    while True:
        even = _square(odd)                          # first time round: one zero byte
        if second_length & 1:
            first = _times(even,first)
        second_length >>= 1
        if not second_length:
            break
        odd = _square(even)
        if second_length & 1:
            first = _times(odd,first)
        second_length >>= 1
        if not second_length:
            break
    return first ^ second


def packed_run(data):
    """These bytes packed as a run that stands on its own and can be followed by another."""
    packer = zlib.compressobj(9,zlib.DEFLATED,-15)
    return packer.compress(data)+packer.flush(zlib.Z_FULL_FLUSH)


def gzip_end(crc, size):
    return LAST_BLOCK+crc.to_bytes(4,"little")+(size & 0xffffffff).to_bytes(4,"little")


class RowsRun(io.RawIOBase):
    """Packs what is written to it into one run in a file, keeping the checksum and length of what went in."""

    def __init__(self, raw):
        self.raw = raw
        self.packer = zlib.compressobj(9,zlib.DEFLATED,-15)
        self.crc,self.size,self.packed = 0,0,0

    def writable(self):
        return True

    def write(self, data):
        data = bytes(data)
        self.crc = zlib.crc32(data,self.crc)
        self.size += len(data)
        self.packed += self.raw.write(self.packer.compress(data))
        return len(data)

    def finish(self):
        self.packed += self.raw.write(self.packer.flush(zlib.Z_FULL_FLUSH))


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
        """Write one date file: the header line, then the rows from write_rows(text stream)."""
        self.folder.mkdir(parents=True,exist_ok=True)
        tmp = self.folder/(day+"-"+uuid4().hex+".tmp")
        try:
            with open(tmp,"wb") as raw:
                raw.write(GZIP_START+packed_run(header))
                rows_at = raw.tell()
                run = RowsRun(raw)
                text = io.TextIOWrapper(io.BufferedWriter(run,BLOCK),encoding="utf-8",newline="")
                write_rows(text)
                text.flush()
                run.finish()
                text.detach()
                raw.write(gzip_end(crc32_combine(zlib.crc32(header),run.crc,run.size),len(header)+run.size))
            digest,size = hashlib.sha256(),0
            with open(tmp,"rb") as raw:
                for block in iter(lambda: raw.read(BLOCK),b""):
                    digest.update(block)
                    size += len(block)
            os.replace(tmp,self.path(day))
        finally:
            if tmp.exists():
                tmp.unlink()
        return dict(rows_at=rows_at,rows_bytes=run.packed,rows_crc=run.crc,rows_size=run.size,bytes=size,
                    sha256=digest.hexdigest())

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

        Each date's packed rows are copied as they are. Every file is checked against its recorded hash while
        it is read. Returns the dates that failed the check; if there are any, the target is left as it was."""
        tmp = self.out/("quotes-"+uuid4().hex+".tmp")
        bad = []
        crc,size = zlib.crc32(header),len(header)
        try:
            with open(tmp,"wb") as whole:
                whole.write(GZIP_START+packed_run(header))
                for day,entry in dates.items():
                    digest,position = hashlib.sha256(),0
                    first,last = entry["rows_at"],entry["rows_at"]+entry["rows_bytes"]
                    try:
                        with open(self.path(day),"rb") as part:
                            for block in iter(lambda: part.read(BLOCK),b""):
                                digest.update(block)
                                wanted = block[max(first-position,0):max(last-position,0)]
                                if wanted:
                                    whole.write(wanted)
                                position += len(block)
                    except OSError:
                        bad.append(day)
                        continue
                    if position != entry["bytes"] or digest.hexdigest() != entry["sha256"]:
                        bad.append(day)
                    crc = crc32_combine(crc,entry["rows_crc"],entry["rows_size"])
                    size += entry["rows_size"]
                whole.write(gzip_end(crc,size))
            if not bad:
                os.replace(tmp,target)
        finally:
            if tmp.exists():
                tmp.unlink()
        return bad
