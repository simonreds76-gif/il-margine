"""Resumable pull of OddsPapi's free price histories into the private archive, one gzip file per fixture.

Order: ATP main tour, then football (top five leagues and the Champions League), then Challenger.
Fixture lists are metered: they are read once, saved, and never read again; the Atlas reserve is kept.
Histories are free but must be 3 s apart and take at most 3 books per call. A fixture that already has
its file is skipped, so a stopped run carries on where it left off. Only pre-match records are kept
(before the true start); in-play records are counted, not saved. Football keeps the shots, corners and
bookings markets only. Prints counts only, never the key, a name or a URL.
"""
import argparse
import csv
import gzip
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

BASE = "https://api.oddspapi.io/v4"
KEEP = 45               # the weekly Atlas job protects 35; leave a margin above it
GAP_HISTORY = 3.2       # provider minimum is 3 s between history calls
GAP_LIST = 2.2          # provider cooldown on lists is 2 s
RETRY_WAIT = 10.0       # seconds, times the attempt number, after a 429, 5xx or dropped connection
START = date(2026, 1, 1)
TENNIS_SPORT, FOOTBALL_SPORT = 12, 10
BATCHES = ("atp", "football", "challenger", "wta", "wta-125")
TENNIS_BOOKS = (("pinnacle", "sbobet", "bet365"), ("sisal.it", "snai.it"))
FOOTBALL_BOOKS = (("bet365", "paddypower", "ladbrokes"), ("sisal.it", "snai.it", "goldbet.it"))
# Tournament ids and the slugs they must carry in the provider's own list. A league whose id and slug do
# not agree there is held and listed, never searched for by name.
FOOTBALL_LEAGUES = {
    "premier-league": (17, ("premier-league",)),
    "serie-a": (23, ("serie-a",)),
    "laliga": (8, ("laliga", "la-liga")),
    "bundesliga": (35, ("bundesliga",)),
    "ligue-1": (34, ("ligue-1",)),
    "champions-league": (7, ("uefa-champions-league", "champions-league")),
}
FOOTBALL_WORDS = ("shot", "corner", "booking", "card")
FOOTBALL_INPUTS = ("1x2", "totals")   # match result and goals over/under: inputs of the frozen shots and corners models
SLAMS = ("australian open", "roland garros", "french open", "wimbledon", "us open")
NOT_MEN = ("wta", "women", "ladies", "girls", "boys", "junior", "wheelchair", "legends", "mixed", "doubles")


README = """# OddsPapi price history backfill (private)

Free OddsPapi v4 historical-odds for settled fixtures from 1 January 2026 to the date in lists/end-date.txt.
Pulled in this order: ATP main tour, football, Challenger, WTA singles (slams included), WTA 125 singles. Newest fixtures first within each batch.

- raw/<batch>/<YYYY-MM>/<fixtureId>.json.gz: the provider's own records, unchanged, for each book asked.
  Tennis books: Pinnacle, SBO, Bet365, Sisal, Snai (all markets). Football books: Bet365, Paddy Power,
  Ladbrokes, Sisal, Snai, Goldbet (team and match shots, corners and bookings, plus match result and
  goals totals, which the frozen shots and corners models read).
  Only records before the cutoff are kept. The cutoff is the provider's true start time; football falls back
  to the scheduled kick-off, tennis without a true start keeps every record (cutoff_source says which).
  counts gives kept and dropped in-play records per book. A book with no markets returned nothing; it is
  not a zero price. no_history_groups lists book groups the provider had nothing for (HTTP 404).
  Records include inactive and suspended updates; check active before using a price.
- fixtures/<batch>.csv: every listed fixture with the provider's ids (fixture, tournament, participants,
  Pinnacle, Betradar, Sofascore, Flashscore), status pulled, pending or failed, and the file.
- fixtures/held.csv: fixtures not pulled because the provider's labels do not settle whether they are in scope.
- lists/: the provider's fixture lists, tournament list and market catalogues (markets-10 football,
  markets-12 tennis) as read (metered; read once).
- index/<batch>.jsonl: one line per pull attempt.
- progress.json: counts per batch at the last save.

Nothing here is joined to our own fixtures or players by name. Joins to our identity map are done by id
in a separate step. Keep the data private.
"""


class Stop(Exception):
    """The provider refused the key or the allowance; nothing more should be asked this run."""


def utc_now():
    return datetime.now(timezone.utc)


def when(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None


def as_rows(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("data", "fixtures", "tournaments", "markets"):
            if isinstance(body.get(key), list):
                return body[key]
    return []


def tennis_windows(start, end):
    """Day ranges under the 10-day limit on sport-wide fixture lists, covering start..end without gaps."""
    out, a = [], start
    while a < end:
        b = min(a + timedelta(days=9), end)
        out.append((a, b))
        a = b
    return out


def tennis_class(row):
    """atp, challenger, wta (slams included), wta-125, held (a slam whose men's draw cannot be told apart by the
    provider's labels) or other. Women's matches go by the provider's own category only."""
    if row.get("statusId") != 2:
        return "other"
    tour = str(row.get("tournamentName") or "").lower()
    cat = (str(row.get("categoryName") or "") + " " + str(row.get("categorySlug") or "")).lower()
    names = str(row.get("participant1Name") or "") + str(row.get("participant2Name") or "")
    slug = str(row.get("categorySlug") or "").lower()
    if slug in ("wta", "wta-125k") and "/" not in names and not any(w in tour for w in ("doubles", "mixed")):
        return "wta" if slug == "wta" else "wta-125"
    if "/" in names or any(w in tour or w in cat for w in NOT_MEN):
        return "other"
    if "challenger" in tour or "challenger" in cat:
        return "challenger"
    if "itf" in tour or "itf" in cat:
        return "other"
    if "atp" in cat.split() or "atp" in cat.replace("-", " ").split() or tour.startswith("atp "):
        return "atp"
    if any(s in tour for s in SLAMS):
        return "atp" if " men" in " " + tour.replace(",", " ") else "held"
    return "other"


def order(rows):
    """One row per fixture, newest first."""
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: str(r.get("startTime") or ""), reverse=True):
        if r.get("fixtureId") and r["fixtureId"] not in seen:
            seen.add(r["fixtureId"])
            out.append(r)
    return out


def football_scope(catalogue):
    """Team and match shots, corners and bookings, plus match result and goals totals; no player markets."""
    def wanted(kind):
        return kind in FOOTBALL_INPUTS or any(w in kind for w in FOOTBALL_WORDS)
    return {str(r["marketId"]) for r in catalogue if isinstance(r, dict) and r.get("marketId") is not None
            and not r.get("playerProp") and wanted(str(r.get("marketType") or "").lower())}


def trim(raw, true_start, scope):
    """Keep pre-match records (before the true start) for the markets in scope; count what was dropped."""
    cut = when(true_start)
    kept, stats = {"fixtureId": (raw or {}).get("fixtureId"), "bookmakers": {}}, {}
    for book, body in ((raw or {}).get("bookmakers") or {}).items():
        n = dropped = 0
        markets = {}
        for mid, market in ((body or {}).get("markets") or {}).items():
            if scope is not None and str(mid) not in scope:
                continue
            outcomes = {}
            for oid, outcome in ((market or {}).get("outcomes") or {}).items():
                players = {}
                for pid, entries in ((outcome or {}).get("players") or {}).items():
                    entries = entries if isinstance(entries, list) else [entries]
                    good = []
                    for e in entries:
                        stamp = when(e.get("createdAt")) if isinstance(e, dict) else None
                        if cut is not None and (stamp is None or stamp >= cut):
                            dropped += 1
                        else:
                            good.append(e)
                    n += len(good)
                    if good:
                        players[pid] = good
                if players:
                    outcomes[oid] = {"players": players}
            if outcomes:
                markets[mid] = {"outcomes": outcomes}
        kept["bookmakers"][book] = {"markets": markets}
        stats[book] = {"kept": n, "in_play_dropped": dropped}
    return kept, stats


def allowance(account):
    subs = [s for s in (account or {}).get("subscriptions", []) if s.get("is_active")
            and {FOOTBALL_SPORT, TENNIS_SPORT} <= set(s.get("sport_ids") or [])]
    if len(subs) != 1:
        raise Stop("Football and tennis entitlement not found on the account")
    return int(subs[0]["request_limit"]) - int(subs[0]["request_count"])


def can_spend(left, calls):
    return left - calls > KEEP


class Client:
    def __init__(self, key):
        self._key, self._last = key, {}

    def get(self, path, gap, **params):
        """(status, body). Never raises with the key in a message; 401/403/429-after-retry stop the run."""
        for attempt in range(3):
            wait = gap - (time.monotonic() - self._last.get(gap, -1e9))
            if wait > 0:
                time.sleep(wait)
            try:
                r = requests.get(BASE + path, params={**params, "apiKey": self._key}, timeout=120, allow_redirects=False)
                status = r.status_code
            except requests.RequestException:
                status, r = "no_status", None
            finally:
                self._last[gap] = time.monotonic()
            if status in (401, 403):
                raise Stop(f"Provider refused the key (HTTP {status})")
            if status == 429 or status == "no_status" or (isinstance(status, int) and status >= 500):
                time.sleep(RETRY_WAIT * (attempt + 1))
                continue
            break
        if status == 429:
            raise Stop("Provider rate limit held after retries")
        if status != 200:
            return status, None
        try:
            return 200, r.json()
        except ValueError:
            return "bad_json", None


def write_gz(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 9, mtime=0))
    tmp.replace(path)


def read_gz(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def raw_path(root, batch, row):
    month = str(row.get("startTime") or "")[:7] or "unknown"
    return root / "raw" / batch / month / f"{row['fixtureId']}.json.gz"


def pull(client, root, batch, row, books, scope):
    """Fetch one fixture's history from every book group; write it only when every call answered."""
    path = raw_path(root, batch, row)
    if path.exists():
        return {"fixture": row["fixtureId"], "status": "already"}
    merged, empty = {"fixtureId": row["fixtureId"], "bookmakers": {}}, []
    for group in books:
        status, body = client.get("/historical-odds", GAP_HISTORY, fixtureId=row["fixtureId"], bookmakers=",".join(group))
        if status == 404:
            empty.append(list(group))      # none of these books priced the match; keep the other groups
            continue
        if status != 200:
            return {"fixture": row["fixtureId"], "status": "failed", "http": str(status)}
        merged["bookmakers"].update((body or {}).get("bookmakers") or {})
    cut = row.get("trueStartTime") or (row.get("startTime") if batch == "football" else None)
    kept, stats = trim(merged, cut, scope)
    doc = {"fixtureId": row["fixtureId"], "fetchedAt": utc_now().isoformat(timespec="seconds"),
           "books_requested": [b for g in books for b in g], "cutoff": cut,
           "cutoff_source": "trueStartTime" if row.get("trueStartTime") else ("startTime" if cut else "none"),
           "no_history_groups": empty, "counts": stats, "bookmakers": kept["bookmakers"]}
    write_gz(path, doc)
    return {"fixture": row["fixtureId"], "status": "pulled",
            "books": sorted(b for b, s in stats.items() if s["kept"]),
            "kept": sum(s["kept"] for s in stats.values()), "in_play_dropped": sum(s["in_play_dropped"] for s in stats.values())}


class Lists:
    """Fixture lists and catalogues, read once from the provider and saved; later runs read the saved copy."""

    def __init__(self, client, root, left):
        self.client, self.root, self.left, self.spent = client, root, left, 0

    def fetch(self, name, path, **params):
        file = self.root / "lists" / name
        if file.exists():
            return read_gz(file)
        tried_file = self.root / "lists" / "failed.json"
        tried = json.loads(tried_file.read_text()) if tried_file.exists() else {}
        if tried.get(name, 0) >= 2 or self.left is None or not can_spend(self.left - self.spent, 1):
            return None
        status, body = self.client.get(path, GAP_LIST, **params)
        self.spent += 1
        if status != 200:
            tried[name] = tried.get(name, 0) + 1
            tried_file.parent.mkdir(parents=True, exist_ok=True)
            tried_file.write_text(json.dumps(tried, indent=1, sort_keys=True))
            return None
        doc = {"fetchedAt": utc_now().isoformat(timespec="seconds"), "params": params, "body": body}
        write_gz(file, doc)
        return doc

    def tennis(self, today):
        rows, missing = [], 0
        for a, b in tennis_windows(START, today):
            doc = self.fetch(f"tennis/{a}_{b}.json.gz", "/fixtures", sportId=TENNIS_SPORT, statusId=2,
                             **{"from": f"{a}T00:00:00Z", "to": f"{b}T00:00:00Z"})
            if doc is None:
                missing += 1
            else:
                rows += as_rows(doc["body"])
        return rows, missing

    def football(self, today):
        held, rows = {}, {}
        tours = self.fetch("football/tournaments.json.gz", "/tournaments", sportId=FOOTBALL_SPORT)
        known = {r.get("tournamentId"): r for r in as_rows((tours or {}).get("body"))}
        for league, (tid, slugs) in FOOTBALL_LEAGUES.items():
            t = known.get(tid)
            if not t or str(t.get("tournamentSlug") or "") not in slugs:
                held[league] = "tournament id and slug do not agree" if t else "tournament id not listed"
                continue
            doc = self.fetch(f"football/{league}.json.gz", "/fixtures", tournamentId=tid, statusId=2,
                             **{"from": f"{START}T00:00:00Z", "to": f"{today}T00:00:00Z"})
            if doc is None:
                held[league] = "fixture list not read yet"
                continue
            rows[league] = [r for r in as_rows(doc["body"]) if r.get("statusId") == 2 and r.get("tournamentId") == tid]
        return rows, held

    def catalogue(self, sport):
        doc = self.fetch(f"markets-{sport}.json.gz", "/markets", sportId=sport)
        return as_rows((doc or {}).get("body"))



def read_catalogues(lists):
    """Read both market catalogues once (saved, reserve kept). Football's sets the pull scope; tennis pulls every
    market, and its catalogue is kept so tennis market ids can be named later."""
    lists.catalogue(TENNIS_SPORT)
    return football_scope(lists.catalogue(FOOTBALL_SPORT))

def retry_allowed(prior):
    """A fixture is tried again unless it failed 3 times for a reason other than 404 (no history for a book group)."""
    return not (prior.get("status") == "failed" and prior.get("attempts", 0) >= 3 and prior.get("http") != "404")


def load_index(root, batch):
    file = root / "index" / f"{batch}.jsonl"
    out = {}
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["fixture"]] = rec
    return out


def append_index(root, batch, rec):
    file = root / "index" / f"{batch}.jsonl"
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, separators=(",", ":")) + "\n")


FIELDS = ("fixtureId", "tournamentId", "tournamentName", "categoryName", "seasonId", "startTime", "trueStartTime",
          "trueEndTime", "participant1Id", "participant1Name", "participant2Id", "participant2Name")


def fixture_row(batch, group, r):
    ext = r.get("externalProviders") or {}
    return {"batch": batch, "group": group, **{k: r.get(k) for k in FIELDS},
            **{k: ext.get(k) for k in ("pinnacleId", "betradarId", "sofascoreId", "flashscoreId")}}


def build_queue(lists, today):
    """{batch: [(group, row)]} newest first, plus held items and list health."""
    queue, held, health = {b: [] for b in BATCHES}, [], {}
    t_rows, t_missing = lists.tennis(today)
    health["tennis_windows_missing"] = t_missing
    health["tennis_rows"] = len(t_rows)
    for r in order(t_rows):
        c = tennis_class(r)
        if c in queue:
            queue[c].append((str(r.get("tournamentName") or ""), r))
        elif c == "held":
            held.append(fixture_row("atp", "slam draw unclear", r))
    f_rows, f_held = lists.football(today)
    health["football_leagues_held"] = f_held
    for league, rows in f_rows.items():
        health[f"football_rows_{league}"] = len(rows)
    queue["football"] = [(lg, r) for lg, rows in f_rows.items() for r in rows]
    queue["football"] = sorted(queue["football"], key=lambda x: str(x[1].get("startTime") or ""), reverse=True)
    return queue, held, health


def write_tables(root, queue, held, health, spent, left):
    (root / "fixtures").mkdir(parents=True, exist_ok=True)
    summary = {"updatedAt": utc_now().isoformat(timespec="seconds"), "metered_calls_this_run": spent,
               "allowance_left_at_start": left, "lists": health, "batches": {}}
    for batch in BATCHES:
        index = load_index(root, batch)
        cols = ["batch", "group", *FIELDS, "pinnacleId", "betradarId", "sofascoreId", "flashscoreId",
                "status", "file", "books", "kept", "in_play_dropped"]
        counts = {"listed": len(queue[batch]), "pulled": 0, "failed": 0, "pending": 0}
        with (root / "fixtures" / f"{batch}.csv").open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, cols)
            w.writeheader()
            for group, r in queue[batch]:
                rec = index.get(r["fixtureId"]) or {}
                exists = raw_path(root, batch, r).exists()
                status = "pulled" if exists else ("pending" if retry_allowed(rec) else "failed")
                counts[status] += 1
                w.writerow({**fixture_row(batch, group, r), "status": status,
                            "file": str(raw_path(root, batch, r).relative_to(root)) if exists else "",
                            "books": "|".join(rec.get("books") or []), "kept": rec.get("kept", ""),
                            "in_play_dropped": rec.get("in_play_dropped", "")})
        summary["batches"][batch] = counts
    with (root / "fixtures" / "held.csv").open("w", encoding="utf-8", newline="") as fh:
        cols = ["batch", "group", *FIELDS, "pinnacleId", "betradarId", "sofascoreId", "flashscoreId"]
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        for row in held:
            w.writerow(row)
    summary["held"] = len(held)
    (root / "progress.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="the backfill folder inside the private archive checkout")
    ap.add_argument("--minutes", type=float, default=10.0)
    args = ap.parse_args()
    key = os.environ.get("ODDSPAPI_API_KEY", "").strip()
    if not key:
        sys.exit("Missing configuration")
    root = Path(args.out)
    client = Client(key)
    status, account = client.get("/account", GAP_LIST)
    left = allowance(account) if status == 200 else None
    account = None
    lists = Lists(client, root, left)
    today = utc_now().date()
    frozen = root / "lists" / "end-date.txt"
    if frozen.exists():
        today = date.fromisoformat(frozen.read_text().strip())
    else:
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_text(str(today))
    queue, held, health = build_queue(lists, today)
    scope = read_catalogues(lists)
    if not scope:
        health["football_scope"] = "market catalogue not read; football waits"
    deadline = time.monotonic() + args.minutes * 60
    stopped = None
    try:
        for batch in BATCHES:
            if batch == "football" and not scope:
                continue
            index = load_index(root, batch)
            books = FOOTBALL_BOOKS if batch == "football" else TENNIS_BOOKS
            for _, row in queue[batch]:
                if time.monotonic() > deadline:
                    break
                prior = index.get(row["fixtureId"]) or {}
                if raw_path(root, batch, row).exists() or not retry_allowed(prior):
                    continue
                rec = pull(client, root, batch, row, books, scope if batch == "football" else None)
                if rec["status"] == "failed":
                    rec["attempts"] = prior.get("attempts", 0) + 1
                rec["at"] = utc_now().isoformat(timespec="seconds")
                append_index(root, batch, rec)
            if time.monotonic() > deadline:
                break
    except Stop as e:
        stopped = str(e)
    summary = write_tables(root, queue, held, health, lists.spent, left)
    (root / "README.md").write_text(README, encoding="utf-8")
    remaining = sum(v["pending"] for v in summary["batches"].values())
    print(json.dumps({"batches": summary["batches"], "held": summary["held"], "metered": lists.spent,
                      "stopped": stopped, "lists": health}, default=str))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"remaining={remaining}\nstopped={'yes' if stopped else 'no'}\n")
            for b, v in summary["batches"].items():
                fh.write(f"{b}_pending={v['pending']}\n{b}_pulled={v['pulled']}\n")
    if stopped:
        sys.exit(2)


if __name__ == "__main__":
    main()
