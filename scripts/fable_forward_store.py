"""How forward rows are kept on disk: each row holds its own quote, and the parts many rows share are stored once.

A stored row used to carry everything in its JSON payload, so a player's start history and his match facts were
written again for every book, line and capture: tens of GB a day once histories are complete. Now:
  - start_histories: one row per distinct start history, named by a hash of its content;
  - contexts: one row per distinct set of facts that many quotes share, named the same way: the player in the
    fixture (names as the source spelled them, identity decision, minutes, position, started, the match stat
    values) and the capture the quote came from (kind, label, status, planned offset);
  - observations.payload: only what belongs to that one quote, plus the two names.
Fields already held in the table's own columns are not repeated in the payload when the column returns them exactly.

Nothing is lost: Ledger puts every row back exactly as it was written, value for value and type for type.
Rows written before this change keep their full payload and are read as they are. Every table is append-only.
"""
import hashlib
import json

COLUMNS = ("key","date","fixture","kind","book","market","side","line","price","captured_at",
           "player_identity_id","native_player","native_club","outcome_value","offset_minutes")
# What each column gives back unchanged. A value of another type stays in the payload instead.
COLUMN_TYPES = dict(key=str,date=str,fixture=str,kind=str,book=str,market=str,side=str,line=float,price=float,
                    captured_at=str,player_identity_id=str,native_player=int,native_club=int,outcome_value=int,
                    offset_minutes=float)
CONTEXT_FIELDS = ("kickoff","scope","source","source_event","source_player","name","club_text","home_text","away_text",
                  "identity_rule","identity_status","minutes","position","started",
                  "shots","shots_on_target","fouls_committed","fouls_won","tackles",
                  "capture_kind","capture_label","capture_status","scheduled_offset_minutes")
CONTEXT_REF, HISTORY_REF = "context_id", "starts_history_id"
SHARED = frozenset((*CONTEXT_FIELDS, "starts_history"))
REMEMBERED = 4096


def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"))


def content_id(body):
    return hashlib.sha256(body.encode()).hexdigest()[:32]


class History(list):
    """A start history that knows its stored text and its name, so neither is worked out once per row.

    Treat it as fixed once made. It compares and serialises as a plain list."""

    def __init__(self, entries=(), body=None):
        super().__init__(entries)
        self.body = canonical(list(self)) if body is None else body
        self.ref = content_id(self.body)
        self._csv = None

    @classmethod
    def stored(cls, body):
        return cls(json.loads(body), body)

    @property
    def csv(self):
        """The text the export writes for this history: the same expression as before, worked out once."""
        if self._csv is None:
            self._csv = json.dumps(self,separators=(",",":"))
        return self._csv


def as_history(value):
    return value if isinstance(value,History) else History(value)


def history_csv(value):
    """The export's text for a start history. A row written the old way carries a plain list: no name is worked out for it."""
    return value.csv if isinstance(value,History) else json.dumps(value,separators=(",",":"))


def schema(db):
    """Create what is missing. Plain statements, so it is safe inside an open transaction."""
    for statement in SCHEMA.split("\n\n"):
        db.execute(statement)
    install_view(db)


SCHEMA = """    create table if not exists observations (
      key text primary key,date text not null,fixture text not null,kind text not null,book text not null,
      market text not null,side text not null,line real not null,price real not null,captured_at text not null,
      player_identity_id text not null,native_player integer not null,native_club integer not null,
      outcome_value integer not null,offset_minutes real not null,payload text not null)

    create index if not exists observation_day on observations(date,fixture,player_identity_id,market,line,side)

    create table if not exists start_histories (id text primary key, body text not null)

    create table if not exists contexts (id text primary key, body text not null)

    create trigger if not exists retain_forward_updates before update on observations
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_forward_deletes before delete on observations
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_history_updates before update on start_histories
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_history_deletes before delete on start_histories
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_context_updates before update on contexts
      begin select raise(abort, 'Forward records are append-only'); end

    create trigger if not exists retain_context_deletes before delete on contexts
      begin select raise(abort, 'Forward records are append-only'); end
"""


def _whole_payload():
    """SQL for a stored row's payload with the shared parts put back. Fields that were null are left out."""
    # 17 significant digits give a real column back exactly; SQLite's own JSON text keeps 15.
    columns = ",".join(f"'{c}',json(printf('%!.17g',o.{c}))" if COLUMN_TYPES[c] is float else f"'{c}',o.{c}" for c in COLUMNS)
    row = (f"json_patch(json_patch(json_object({columns}),c.body),"
           f"json_remove(o.payload,'$.{CONTEXT_REF}','$.{HISTORY_REF}'))")
    return (f"case when json_extract(o.payload,'$.{CONTEXT_REF}') is null then o.payload "
            f"when h.body is null then {row} else json_set({row},'$.starts_history',json(h.body)) end")


def view_sql(with_ladder):
    stored = ",".join("o."+c for c in COLUMNS)
    sql = f"""create view research_observations as
      select {stored},{_whole_payload()} as payload,
             coalesce(json_extract(o.payload,'$.capture_kind'),json_extract(c.body,'$.capture_kind')) as capture_kind,
             coalesce(json_extract(o.payload,'$.source_event'),json_extract(c.body,'$.source_event')) as source_event,
             coalesce(json_extract(o.payload,'$.source_player'),json_extract(c.body,'$.source_player')) as source_player,
             null as scanner_horizon, null as scanner_fair_odds, null as theo_fair_odds, null as book_prices
      from observations o
      left join contexts c on c.id=json_extract(o.payload,'$.{CONTEXT_REF}')
      left join start_histories h on h.id=json_extract(o.payload,'$.{HISTORY_REF}')
      where o.kind='price' or (o.kind='theo' and json_extract(o.payload,'$.theo_schema')=2)"""
    if with_ladder:
        sql += """
      union all
        select key,json_extract(payload,'$.date'),null,'theo-ladder','Theo',
               json_extract(payload,'$.market'),json_extract(payload,'$.side'),json_extract(payload,'$.line'),
               null,json_extract(payload,'$.captured_at'),null,null,null,null,
               json_extract(payload,'$.offset_minutes'),payload,
               json_extract(payload,'$.capture_kind'),json_extract(payload,'$.source_event'),
               json_extract(payload,'$.source_player'),json_extract(payload,'$.scannerHorizon'),
               json_extract(payload,'$.scannerFairOdds'),json_extract(payload,'$.theoFairOdds'),
               json_extract(payload,'$.books')
        from theo_full_ladder"""
    return sql


def install_view(db):
    """(Re)create the research view when its definition is out of date. A view holds no data."""
    tables = {name for (name,) in db.execute("select name from sqlite_master where type='table'")}
    if not {"observations","contexts","start_histories"} <= tables:
        return
    wanted = view_sql("theo_full_ladder" in tables)
    current = db.execute("select sql from sqlite_master where type='view' and name='research_observations'").fetchone()
    if not current or current[0] != wanted:
        db.execute("drop view if exists research_observations")
        db.execute(wanted)


def stored_form(row, contexts=None):
    """Split a row for storage: (payload text, context name, context text, history).

    contexts is an optional memo from context values to (name, text), for runs of rows of one player."""
    if CONTEXT_REF in row or HISTORY_REF in row:
        raise ValueError("A forward row may not use a reserved field name")
    history = as_history(row["starts_history"]) if "starts_history" in row else None
    values = tuple(row.get(k,KeyError) for k in CONTEXT_FIELDS)
    values += tuple(map(type,values))  # 1, 1.0 and True are different stored values
    try:
        known = contexts.get(values) if contexts is not None else None
    except TypeError:  # an unhashable value: no memo for this row
        known, contexts = None, None
    if known is None:
        body = canonical({k:row[k] for k in CONTEXT_FIELDS if k in row})
        known = (content_id(body),body)
        if contexts is not None:
            if len(contexts) >= REMEMBERED:
                contexts.clear()
            contexts[values] = known
    slim = {k:v for k,v in row.items() if k not in SHARED and type(v) is not COLUMN_TYPES.get(k)}
    slim[CONTEXT_REF] = known[0]
    if history is not None:
        slim[HISTORY_REF] = history.ref
    return canonical(slim),known[0],known[1],history


def is_shared_form(payload):
    return '"'+CONTEXT_REF+'":"' in payload and CONTEXT_REF in json.loads(payload)


class Ledger:
    """Reads stored rows back whole, whichever way they were written."""

    SELECT = "select "+",".join(COLUMNS)+",payload from observations "

    def __init__(self, db):
        self.db = db
        self.contexts, self.histories = {}, {}

    def _shared(self, table, name, cache, make):
        if name not in cache:
            found = self.db.execute(f"select body from {table} where id=?",(name,)).fetchone()
            if not found:
                raise ValueError(f"Forward ledger is missing {table} {name}")
            if len(cache) >= REMEMBERED:
                cache.clear()
            cache[name] = make(found[0])
        return cache[name]

    def whole(self, record):
        """record: the stored columns followed by the payload."""
        stored = json.loads(record[-1])
        if CONTEXT_REF not in stored:
            return stored  # written before the shared store: the payload is the whole row
        context = self._shared("contexts",stored.pop(CONTEXT_REF),self.contexts,json.loads)
        history = stored.pop(HISTORY_REF,None)
        row = dict(zip(COLUMNS,record))
        row.update(context)
        row.update(stored)  # a column value kept in the payload (another type) wins over the column
        if history is not None:
            row["starts_history"] = self._shared("start_histories",history,self.histories,History.stored)
        return row

    def rows(self, where="", parameters=()):
        for record in self.db.execute(self.SELECT+where,parameters):
            yield self.whole(record)


class Writer:
    """Appends rows inside the caller's transaction. A key already stored is compared, never replaced."""

    def __init__(self, db):
        self.db = db
        self.contexts = {}
        self.saved = {"contexts":set(),"start_histories":set()}
        self.columns = ",".join(COLUMNS[1:])

    def _share(self, table, name, body):
        saved = self.saved[table]
        if name in saved:
            return
        found = self.db.execute(f"select body from {table} where id=?",(name,)).fetchone()
        if found is None:
            self.db.execute(f"insert into {table} values(?,?)",(name,body))
        elif found[0] != body:
            raise ValueError(f"Two different {table} bodies share the name {name}")
        if len(saved) >= 50*REMEMBERED:
            saved.clear()
        saved.add(name)

    def add(self, row):
        """Returns 'added', 'same' or 'conflict'."""
        prior = self.db.execute(f"select payload,{self.columns} from observations where key=?",(row["key"],)).fetchone()
        if prior and not is_shared_form(prior[0]):
            return "same" if prior[0] == canonical(row) else "conflict"
        payload,context,context_body,history = stored_form(row,self.contexts)
        if prior:
            exact = all(type(row[c]) is not COLUMN_TYPES[c] or row[c] == was for c,was in zip(COLUMNS[1:],prior[1:]))
            return "same" if exact and prior[0] == payload else "conflict"
        self._share("contexts",context,context_body)
        if history is not None:
            self._share("start_histories",history.ref,history.body)
        self.db.execute("insert into observations values("+",".join(["?"]*16)+")",[*[row[c] for c in COLUMNS],payload])
        return "added"
