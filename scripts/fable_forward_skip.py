"""Do not rebuild a fixture whose inputs are the same as when its rows were last stored.

Each night the join covers 14 days of fixtures. Nearly all of them were joined on an earlier night and nothing
about them has changed, yet every row was built again, given its start history again and compared with the
ledger again. A fixture now gets a fingerprint of everything its joined rows are made from:
  - every chosen quote row that resolves to it (the whole content of each row);
  - the identity decision for each of its player names, and the native player and club ids used;
  - its verified outcome and market checks;
  - for each player, the earlier matches and downloads his start histories can draw on, up to his last capture;
  - the start-history rule and the code (a hash of this folder's modules that the join loads).
When the same fingerprint is already stored beside the ledger, the fixture's rows are in the ledger already, so
they are only counted for the report, not rebuilt. A new capture, a late or corrected result, a changed identity
decision, newly dated evidence or a code change gives a new fingerprint and the fixture is rebuilt.

A fingerprint is stored only after the rows it covers went through the ledger append. A full run rebuilds
everything and reports existing_conflicts for the whole window; one is due every few days (see FULL_EVERY_DAYS).
"""
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

FULL_EVERY_DAYS = 7
ROOT_MODULE = "fable_forward"
MARK_BITS = 128
SCHEMA = """    create table if not exists joined_fixtures (fixture text not null, fingerprint text not null,
      recorded_at text not null, primary key(fixture,fingerprint)) without rowid

    create table if not exists join_runs (at text primary key, mode text not null, fixtures_rebuilt integer not null,
      fixtures_unchanged integer not null) without rowid

    create trigger if not exists retain_joined_fixture_updates before update on joined_fixtures
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_joined_fixture_deletes before delete on joined_fixtures
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_join_run_updates before update on join_runs
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_join_run_deletes before delete on join_runs
      begin select raise(abort, 'Forward records are append-only'); end
"""


def text(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),default=str)


def row_mark(row):
    return int.from_bytes(hashlib.blake2b(text(row).encode(),digest_size=MARK_BITS//8).digest(),"big")


class NameMarks:
    """For each player name of the window: a mark of all its chosen rows and the time of its last capture.

    The mark is a sum, so it does not depend on the order rows arrive in, and a row seen twice counts twice."""

    def __init__(self):
        self.names = {}

    def add(self, key, row):
        mark,captured = row_mark(row),row["captured_at"]
        held = self.names.get(key)
        if held is None:
            self.names[key] = [mark,1,datetime.fromisoformat(captured),captured]
            return
        held[0] = (held[0]+mark) % (1<<MARK_BITS)
        held[1] += 1
        if captured != held[3]:
            at = datetime.fromisoformat(captured)
            if at > held[2]:
                held[2],held[3] = at,captured

    def __contains__(self, key):
        return key in self.names

    def mark(self, key):
        """(rows mark, number of rows)"""
        total,count,_,_ = self.names[key]
        return f"{total:032x}",count

    def last_capture(self, key):
        return self.names[key][3]


def root_module(root=ROOT_MODULE):
    """The join's own module, whether it was imported or started as a script."""
    module = sys.modules.get(root)
    if module is None:
        main = sys.modules.get("__main__")
        if main is not None and Path(getattr(main,"__file__","") or "").stem == root:
            module = main
    if module is None:
        raise RuntimeError(f"{root} is not loaded")
    return module


def local_modules(root=ROOT_MODULE):
    """The modules of this folder that the join loads, found by following what each one imports."""
    start = root_module(root)
    folder = Path(start.__file__).resolve().parent
    loaded = dict(sys.modules)
    loaded[start.__name__] = start
    found,seen,todo = {},set(),[start.__name__]
    while todo:
        name = todo.pop()
        module = loaded.get(name)
        if name in seen or module is None:
            continue
        seen.add(name)
        path = getattr(module,"__file__",None)
        if not path or Path(path).resolve().parent != folder or not Path(path).is_file():
            continue  # not one of this folder's files (a name with no file behind it is not code to hash)
        # Keyed by file name: the job runs fable_forward.py as __main__, the tests import it.
        found[Path(path).stem] = Path(path).resolve()
        for value in vars(module).values():
            owner = value.__name__ if isinstance(value,type(sys)) else getattr(value,"__module__",None)
            if isinstance(owner,str) and owner not in seen:
                todo.append(owner)
    return found


def code_digest(root=ROOT_MODULE, read=Path.read_bytes):
    digest = hashlib.sha256()
    for name,path in sorted(local_modules(root).items()):
        digest.update(name.encode()+b"\0"+hashlib.sha256(read(path)).digest())
    return digest.hexdigest()


def fingerprint(fixture, outcome, names, rule, code):
    """names: one entry per player name of the fixture, each holding everything listed in this module's header."""
    return hashlib.sha256(text([code,rule,fixture,outcome,sorted(names,key=text)]).encode()).hexdigest()


def schema(db):
    for statement in SCHEMA.split("\n\n"):
        db.execute(statement)


class Unchanged:
    """Which fixtures can be left alone this run, and the record of the ones that were rebuilt."""

    def __init__(self, known=None, full=True, last_full=None, reason="asked"):
        self.known = known or {}
        self.full,self.last_full,self.reason = full,last_full,reason
        self.current = {}
        self.skip = set()
        self.rows_not_rebuilt = 0

    @classmethod
    def load(cls, ledger, now, full=False, every_days=FULL_EVERY_DAYS):
        """Read what earlier runs stored. A full run is due when asked for, or when the last one is too old."""
        known,last_full = {},None
        path = Path(ledger)
        if path.is_file():
            db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
            try:
                tables = {name for (name,) in db.execute("select name from sqlite_master where type='table'")}
                if {"joined_fixtures","join_runs"} <= tables:
                    for fixture,mark in db.execute("select fixture,fingerprint from joined_fixtures"):
                        known.setdefault(fixture,set()).add(mark)
                    last_full = db.execute("select max(at) from join_runs where mode='full'").fetchone()[0]
            finally:
                db.close()
        reason = "asked" if full else None
        if not reason and not last_full:
            reason = "no full run recorded"
        if not reason and every_days and datetime.fromisoformat(now)-datetime.fromisoformat(last_full) >= timedelta(days=every_days):
            reason = f"last full run is {every_days:g} days old or more"
        return cls(known,bool(reason),last_full,reason)

    def same(self, fixture, mark):
        """Note this run's fingerprint for the fixture. True when its rows need not be rebuilt."""
        self.current[fixture] = mark
        self.skip.discard(fixture)
        if not self.full and mark in self.known.get(fixture,()):
            self.skip.add(fixture)
            return True
        return False

    def summary(self):
        return dict(mode="full" if self.full else "skip-unchanged",full_because=self.reason,last_full_run=self.last_full,
                    fixtures_unchanged=len(self.skip),fixtures_rebuilt=len(self.current)-len(self.skip),
                    rows_not_rebuilt=self.rows_not_rebuilt)

    def record(self, db, at):
        """Call only after this run's rebuilt rows went through the ledger append."""
        db.execute("begin immediate")
        try:
            schema(db)
            for fixture,mark in self.current.items():
                if fixture not in self.skip:
                    db.execute("insert or ignore into joined_fixtures values(?,?,?)",(fixture,mark,at))
            db.execute("insert or ignore into join_runs values(?,?,?,?)",
                       (at,"full" if self.full else "skip-unchanged",len(self.current)-len(self.skip),len(self.skip)))
            db.commit()
        except Exception:
            db.rollback()
            raise
