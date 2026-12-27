"""Private pre-match corner and card pairs. No raw feed dumps or public price output."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
import urllib.request
import urllib.error


def stamp(t):
    if t.tzinfo is None:
        raise ValueError("Timezone required")
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def number(value):
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def available(obj):
    return (isinstance(obj, dict) and not obj.get("suspended") and not obj.get("is_suspended")
            and str(obj.get("status", "open")).lower() in {"o", "open", "1", "pending", "scheduled"})


# Side markets come as entries of their own, with the label after both team names.
SIDES = {"Corners": "total_corners", "Bookings": "total_cards"}


def fixture_key(event, observed):
    """(market, match) of an entry. The market is None for the match itself."""
    if (not available(event) or event.get("event_type") != "prematch"
            or str(event.get("sport_id")) != "1" or event.get("is_live")
            or not re.fullmatch("[1-9][0-9]*", str(event.get("event_id")))):
        return None
    try:
        kickoff = datetime.fromisoformat(event["starts"].replace("Z", "+00:00"))
        if kickoff.tzinfo is None or kickoff <= observed:
            return None
    except (KeyError, ValueError, AttributeError, TypeError):
        return None
    fields = [event.get(k) for k in ("league_name", "home", "away")]
    if not all(isinstance(s, str) and s.strip() for s in fields):
        return None
    league, home, away = (s.strip() for s in fields)
    market = None
    for label in SIDES:
        suffix = f" ({label})"
        if home.endswith(suffix) and away.endswith(suffix):
            market = SIDES[label]
            league = re.sub(rf" (?:{label}|\({label}\))$", "", league)
            home, away = home[:-len(suffix)], away[:-len(suffix)]
            break
        if any(s.endswith(suffix) for s in (home, away)):
            return None
    if market is None and event.get("parent_id") not in (0, "0", None, ""):
        return None
    if not home or not away or home == away:
        return None
    return market, (league, home, away, stamp(kickoff))


def pairs(child):
    periods = child.get("periods")
    period = periods.get("num_0") if isinstance(periods, dict) else None
    if (child.get("is_have_odds") is not True or not available(period)
            or str(period.get("number", 0)) != "0" or not isinstance(period.get("totals"), dict)):
        return []
    # Cards carry no maximum on the line itself, only one for all totals of the period.
    meta = period.get("meta")
    whole = number(meta.get("max_total")) if isinstance(meta, dict) else None
    result = defaultdict(list)
    for raw, offer in period["totals"].items():
        if not available(offer):
            continue
        points, over, under = (number(offer.get(k)) for k in ("points", "over", "under"))
        if (points is None or points <= 0 or number(raw) != points or not (points * 4).is_integer()
                or over is None or over <= 1 or under is None or under <= 1):
            continue
        pair = dict(line=points, over=over, under=under)
        limit = number(offer.get("max"))
        if limit is not None and limit >= 0:
            pair["max"] = limit
            if re.fullmatch("[A-Z]{3}", str(offer.get("currency", ""))):
                pair["currency"] = offer["currency"]
        elif whole is not None and whole > 0:
            pair["max"] = whole
        result[points].append(pair)
    return [items[0] for items in result.values() if len(items) == 1]


def field_names(events):
    """Names of the fields on card lines and their period, never values: shows where the feed keeps the maximum."""
    names = set()
    for event in events:
        periods = event.get("periods")
        period = periods.get("num_0") if isinstance(periods, dict) else None
        period = period if isinstance(period, dict) else {}
        totals = period.get("totals")
        for part in [period.get("meta"), *(totals.values() if isinstance(totals, dict) else ())]:
            if isinstance(part, dict):
                names.update(str(k)[:40] for k in part)
    return sorted(names)[:40]


def extract(board, observed):
    if (not isinstance(board, dict) or str(board.get("sport_id")) != "1"
            or not isinstance(board.get("events"), list)):
        raise ValueError("Unexpected football board")
    parents, children = defaultdict(list), defaultdict(list)
    ids = Counter(str(e.get("event_id")) for e in board["events"] if isinstance(e, dict))
    for event in board["events"]:
        parsed = fixture_key(event, observed)
        if parsed:
            market, key = parsed
            if market:
                children[market, key].append(event)
            else:
                parents[key].append(event)
    found, counts = {market: [] for market in SIDES.values()}, Counter()
    for (market, key), events in children.items():
        if len(events) != 1 or len(parents[key]) != 1:
            counts["ambiguous_or_missing"] += 1
            continue
        parent, child = parents[key][0], events[0]
        pid, eid = str(parent["event_id"]), str(child["event_id"])
        if (ids[pid] != 1 or ids[eid] != 1 or pid == eid
                or str(child.get("parent_id") or "") not in ("", "0", pid)):
            counts["id_conflict"] += 1
            continue
        quotes = pairs(child)
        if not quotes:
            counts["no_open_pair"] += 1
            continue
        league, home, away, kickoff = key
        for offer in quotes:
            found[market].append(dict(parent_id=pid, event_id=eid, league=league, home=home, away=away,
                                      kickoff=kickoff, market=market, period=0, **offer))
    events = {m: sum(len(v) for (kind, _), v in children.items() if kind == m) for m in found}
    return dict(schema=1, observed_at=stamp(observed), corner_events=events["total_corners"],
                card_events=events["total_cards"], exclusions=dict(counts),
                card_fields=field_names([e for (m, _), v in children.items() if m == "total_cards" for e in v]),
                lines=found["total_corners"], cards=found["total_cards"])


def verified(path):
    return (path.with_suffix(".sha256").read_text().strip()
            == hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name)


def store(folder, snapshot):
    at = datetime.fromisoformat(snapshot["observed_at"].replace("Z", "+00:00"))
    path = folder / at.strftime("%Y-%m-%d/%H%M%S-%f.json.gz")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = gzip.compress(json.dumps(snapshot, allow_nan=False, sort_keys=True).encode(), mtime=0)
    with path.open("xb") as out:
        out.write(data)
    with path.with_suffix(".sha256").open("x", encoding="ascii") as out:
        out.write(hashlib.sha256(data).hexdigest() + "  " + path.name + "\n")
    if not verified(path) or json.loads(gzip.decompress(path.read_bytes())) != snapshot:
        raise ValueError("Archive verification failed")
    return path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def remaining(headers, body):
    """Store numbers only. Ignore arbitrary fields inside events."""
    found = []
    def add(value):
        if re.fullmatch(r"[0-9]{1,12}", str(value).strip()):
            found.append(int(value))
    for name, value in headers.items():
        name = re.sub("[^a-z]", "", name.lower())
        if name.endswith(("ratelimitremaining", "ratelimitremainingday", "dailyremainingrequests", "remainingrequests", "requestsremaining",
                          "remainingcalls", "callsremaining", "quotaremaining",
                          "remainingdaily", "dailyremaining", "remainingcredits", "remainingquota", "requestsleft")):
            add(value)
        if name in ("ratelimit", "xratelimit"):
            for n in re.findall(r"(?:^|[;, ])r=([0-9]+)", value):
                add(n)
    def walk(obj, depth=0):
        if not isinstance(obj, dict) or depth > 3:
            return
        for field, value in obj.items():
            name = re.sub("[^a-z]", "", field.lower())
            if name in ("remaining", "callsremaining", "remainingcalls", "requestsremaining",
                        "remainingrequests", "dailyremaining", "remainingtoday", "quotaremaining",
                        "requestsleft", "callsleft", "dailyrequestsremaining", "ratelimitremaining"):
                add(value)
            elif name in ("meta", "usage", "limits", "quota", "ratelimit", "daily", "plan"):
                walk(value, depth+1)
    walk(body)
    return min(found, default=None)


def refusal_reason(body):
    # Only documented categories. Never keep arbitrary upstream strings.
    known = {"missing_key", "invalid_key", "unauthorized", "forbidden",
             "plan_lacks_sse", "plan_lacks_ws", "rate_limited",
             "internal", "prematch_disabled", "payload_too_large"}
    if isinstance(body, dict):
        error = body.get("error")
        for value in (body.get("code"), body.get("error_code"),
                      error.get("code") if isinstance(error, dict) else error):
            if isinstance(value, str) and value.lower() in known:
                return value.lower()
    return "unclassified"


def read_sharp(info=None):
    if info is None:
        info = {}
    origin = os.environ["FEED_URL"].rstrip("/")
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query
            or parsed.fragment or parsed.username or parsed.password or not os.environ["FEED_ACCESS"]):
        raise ValueError("Invalid private connection")
    # Match the Desk's supported client and request options. The sport differs.
    import requests
    response = requests.get(origin + "/kit/v1/prematch/fixtures", params={"sport_id": 1},
                            headers={"x-portal-apikey": os.environ["FEED_ACCESS"]},
                            timeout=25, allow_redirects=False)
    observed = now()
    code = response.status_code
    media = response.headers.get("Content-Type", "").partition(";")[0].lower().strip()
    kind = "html" if media == "text/html" else "json" if media.endswith("json") else "other"
    info.update(status=f"http_{code}", remaining=remaining(response.headers, {}),
                response_type=kind)
    try:
        board = response.json()
    except ValueError:
        board = None
    info["remaining"] = remaining(response.headers, board)
    if code != 200:
        info["reason"] = refusal_reason(board)
        raise ValueError("Feed unavailable")
    if not isinstance(board, dict):
        info["reason"] = "invalid_board"
        raise ValueError("Unexpected board")
    return extract(board, observed)


TARGET_BOOK_ID = 5
READER_SHA = "9d500d1e11678f4e292c8472c47947756d01886905b5ef4448f6c3d2477f5174"


def now():
    return datetime.now(timezone.utc)


def parse(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (ValueError, AttributeError, TypeError):
        return None


def finished(day):
    return {json.loads(gzip.decompress(r.read_bytes())).get("window") for r in day.glob("*.json.gz")}


def window(t, folder):
    """A name for this reading when now is one of today's best times before kick-offs, else None."""
    from corner_times import due

    day = folder / str(t.date())
    for receipt in day.glob("*.json.gz"):
        if not verified(receipt):
            raise ValueError("Invalid private receipt")
    # An unfinished attempt may have used its call. The allowance blocks the rest of the day too.
    if {p.stem for p in (day / "attempts").glob("*.json")} - finished(day):
        return None
    return f"{t.date()}-{t.hour * 60 + t.minute}" if due(folder, t) else None


def held(slot, t):
    """The name given by the check a few minutes ago, still good for this run."""
    found = re.fullmatch(r"(\d{4}-\d\d-\d\d)-(\d{1,4})", slot or "")
    if not found or found[1] != str(t.date()) or not 0 <= t.hour * 60 + t.minute - int(found[2]) <= 15:
        raise ValueError("Expired window")
    return slot


def pair_direct(rows, at):
    groups = defaultdict(list)
    for r in rows:
        kickoff = parse(r["kickoff_iso"])
        line = number(r["line"])
        price = number(r["odds_decimal"])
        if (kickoff and kickoff > at and line and line > 0 and price and price > 1
                and r["side"] in ("over", "under")):
            groups[r["league"], r["home_team"], r["away_team"], stamp(kickoff), line].append((r["side"],price))
    return [dict(league=k[0], home=k[1], away=k[2], kickoff=k[3], line=k[4],
                 observed_at=stamp(at), **dict(sides))
            for k, sides in groups.items() if len(sides) == 2 and len(dict(sides)) == 2]


def direct(reader):
    # Use the reviewed, hash-pinned parser. Its default command and CSV writer never run.
    import contextlib
    import importlib.util
    import io
    import socket
    if hashlib.sha256(reader.read_bytes()).hexdigest() != READER_SHA:
        raise ValueError("Direct reader changed")
    spec = importlib.util.spec_from_file_location("direct_reader", reader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    records, audit = [], []
    started = now()
    # The original reader catches per-match errors. Retain only safe codes.
    original = module._get
    blocked = False
    calls = 0

    def get(path):
        nonlocal blocked, calls
        if blocked or calls >= 180 or (now()-started).total_seconds() >= 180:
            raise RuntimeError("Direct read stopped")
        calls += 1
        try:
            return original(path, retries=1)
        except Exception as exc:
            status = "request_error"
            if isinstance(exc, urllib.error.HTTPError):
                status = f"http_{exc.code}"
            elif isinstance(exc, (TimeoutError, socket.timeout)):
                status = "timeout"
            elif isinstance(exc, urllib.error.URLError):
                status = "connection"
            elif isinstance(exc, RuntimeError):
                status = "http_429"  # sole retry exhaustion path in the pinned reader
            elif isinstance(exc, ValueError):
                status = "invalid_response"
            blocked = status in ("http_401", "http_403", "http_429")
            audit.append(dict(at=stamp(now()), league=league, status=status,
                              stage="list" if path.startswith("leagues/") else "market"))
            raise

    module._get = get
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        for league, lid in module.LEAGUES.items():
            if blocked:
                break
            if calls >= 180 or (now()-started).total_seconds() >= 180:
                audit.append(dict(at=stamp(now()), status="limit"))
                break
            try:
                batch = module._scrape_league(league, lid, stamp(now()), False)
                records.extend(pair_direct(batch, now()))
            except Exception:
                audit.append(dict(at=stamp(now()), league=league, status="parse_failure"))
    audit.append(dict(at=stamp(now()), started_at=stamp(started), calls=calls,
                      status="ok" if records else "no_pairs"))
    return records, audit


def private_lines(root, at):
    # Never manufacture a pair across captures. A newer one-sided change
    # invalidates both sides of the older pair. Keep the native fixture id.
    groups = defaultdict(list)
    for day in {at.date(), (at - timedelta(minutes=60)).date()}:
        for path in (root / str(day)).glob("*.jsonl.gz"):
            captured = parse(f"{day}T{path.name.split('.')[0]}Z")
            if not captured or not timedelta(0) <= at-captured <= timedelta(minutes=60):
                continue
            with gzip.open(path) as f:
                for line in f:
                    row = json.loads(line)
                    if (row.get("bookmaker_id") != TARGET_BOOK_ID
                            or not row.get("bookmaker_slug")
                            or row.get("bookmaker_slug") != str(row.get("bookmaker_name")).casefold()
                            or row.get("market") != "total_corners" or row.get("is_live") is not False):
                        continue
                    seen = parse(row.get("observed_at"))
                    updated = parse(row.get("updated_at"))
                    points = number(row.get("line"))
                    eid = str(row.get("event_id"))
                    if (not seen or not updated or not (captured <= seen <= at)
                            or at-seen > timedelta(minutes=30) or not points or points <= 0
                            or not eid.isdigit() or not int(eid)):
                        continue
                    groups[eid, points].append((seen, path.name, row, updated))
    result = []
    for (eid, points), rows in groups.items():
        latest = max((when, file) for when, file, _, _ in rows)
        pair = [(r, up) for when, file, r, up in rows if (when, file) == latest]
        if len(pair) != 2 or {r["outcome"] for r, _ in pair} != {"over", "under"}:
            continue
        if any(not (timedelta(0) <= at-up <= timedelta(minutes=30) and up <= latest[0]) for _, up in pair):
            continue
        prices = {r["outcome"]: number(r.get("decimal_odds")) for r, _ in pair}
        if all(p and p > 1 for p in prices.values()):
            result.append(dict(event_id=eid, bookmaker_id=TARGET_BOOK_ID,
                               line=points, observed_at=stamp(latest[0]),
                               source_file=latest[1], updated_at={r["outcome"]:stamp(up) for r,up in pair},
                               **prices))
    return result


def routed(rows, route):
    return [dict(row, route=route, market="total_corners", period=0) for row in rows]


def choose(primary, secondary, budget):
    """Lines from the direct source when it answers. The sharp feed is read in every window that has room, because it
    is the only one with cards and has every match. The private feed's few pairs stay as `spare` until then."""
    lines, audit = primary()
    snapshot = {"direct": audit, "private_status": "unused", "lines": routed(lines, "direct"), "spare": [],
                "cards": [], "private_reads": 0}  # archive reuse only, never touch the shared daily allowance
    if not lines:
        try:
            snapshot["spare"] = routed(secondary(), "private football feed")
            snapshot["private_status"] = "ok" if snapshot["spare"] else "no_recent_pair"
        except (OSError, ValueError, KeyError, TypeError, EOFError):
            snapshot["private_status"] = "invalid_archive"
    snapshot["sharp"] = dict(attempted=False, budget=budget())
    return snapshot


def settle(snapshot, corners=(), cards=()):
    """The final receipt: direct lines first, then the sharp feed's, then the private feed's."""
    spare = snapshot.pop("spare", [])
    corners = [dict(r, route="sharp feed") for r in corners]
    snapshot["cards"] = [dict(r, route="sharp feed") for r in cards]
    if snapshot["lines"]:
        snapshot["all_corners"] = corners
    else:
        snapshot["lines"] = corners or spare
    return snapshot


def review_slot(at):
    # One private reservation across all manual dispatches for the UK day.
    day = at.astimezone(ZoneInfo("Europe/London")).date()
    if day != at.date():
        raise ValueError("Wait for matching quota day")
    return f"{day}-0"


def can_use_sharp(root, at, reservation=None, *, review=False):
    from corner_allowance import spare
    try:
        return spare(root, at, reservation, review=review)
    except Exception:
        return dict(spare=0, reason="usage_unavailable")


def emit(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        print(f"{name}={value}", file=f)


def plan(root, reader, start, slot, *, review=False):
    def consider():
        return can_use_sharp(root, now(), review=review)

    if review:
        budget = consider()
        if slot != review_slot(start) or not budget["spare"]:
            raise ValueError("No eligible refusal or call allowance")
        snapshot = dict(review_of=budget["review_of"], lines=[], sharp=dict(attempted=False, budget=budget),
                        direct=[], private_status="prior_run", private_reads=0)
    else:
        snapshot = choose(lambda: direct(reader),
                          lambda: private_lines(root / "prices/football-books", now()), consider)
    snapshot.update(schema=1, window=slot, observed_at=stamp(start))
    if snapshot["sharp"].get("budget", {}).get("spare", 0):
        # Persist a reservation BEFORE the request. Unresolved reservations
        # block any later sharp call, even after a runner or storage outage.
        attempt = root/"prices/football-corners"/str(start.date())/"attempts"/(slot+".json")
        attempt.parent.mkdir(parents=True, exist_ok=True)
        with attempt.open("x", encoding="utf-8") as f:
            json.dump(snapshot, f, allow_nan=False)
        emit("reserved", slot)
        return None
    return settle(snapshot)


def complete(root, reservation, at, *, review=False):
    from corner_allowance import STOP
    folder = root / "prices/football-corners"
    expected = review_slot(at) if review else held(reservation, at)
    done = not review and reservation in finished(folder / str(at.date()))
    if not reservation or expected != reservation or done:
        raise ValueError("Expired window")
    attempt = folder / str(at.date()) / "attempts" / (reservation+".json")
    snapshot = json.loads(attempt.read_bytes())
    allowed = ("prior_run",) if review else ("unused", "ok", "no_recent_pair", "invalid_archive")
    if (snapshot["window"] != reservation or snapshot["private_status"] not in allowed
            or bool(snapshot["lines"]) != (snapshot["private_status"] == "unused")):
        raise ValueError("Invalid reservation")
    budget = can_use_sharp(root, at, reservation, review=review)
    if review and budget["spare"] and snapshot["review_of"] != budget["review_of"]:
        raise ValueError("Refusal changed during reservation")
    info = snapshot["sharp"] = dict(attempted=False, budget=budget)
    corners, cards = [], []
    if budget["spare"] > 0:
        info.update(attempted=True, started_at=stamp(at))
        try:
            result = read_sharp(info)
            info.update({k:v for k,v in result.items() if k not in ("lines", "cards")})
            corners, cards = ([dict(r, observed_at=result["observed_at"]) for r in result.get(k, [])]
                              for k in ("lines", "cards"))
        except Exception:
            info.setdefault("status", "read_failed")
        if info.get("status") in STOP:
            emit("alert", info["status"])
    return settle(snapshot, corners, cards)


def alert(code):
    from corner_allowance import STOP
    from urllib.parse import urlencode
    if code not in STOP:
        raise ValueError("Unexpected alert")
    text = ("Corners: sharp feed HTTP " + code[-3:]
            + ". Paused that route until UK midnight. No change to the Desk.")
    data = urlencode({"chat_id":os.environ["OPS_CHAT"], "text":text}).encode()
    url = "https://api.telegram.org/bot" + os.environ["OPS_BOT"] + "/sendMessage"
    with urllib.request.build_opener(NoRedirect).open(url, data=data, timeout=15) as response:
        if not json.load(response).get("ok"):
            raise ValueError("Alert not accepted")



def reason_codes(snapshot):
    """Why a window had no prices, as status codes only (never URLs, keys or payloads)."""
    direct = []
    for d in snapshot.get("direct") or []:
        code = str(d.get("status", ""))
        if code and code not in direct:
            direct.append(code)
    sharp = snapshot.get("sharp") or {}
    sharp_code = sharp.get("status") or (sharp.get("budget") or {}).get("reason") or "not_used"
    return "direct %s; private feed %s; sharp feed %s" % (", ".join(direct) or "not_tried",
                                                          snapshot.get("private_status") or "not_tried", sharp_code)


def empty_note(folder, snapshot):
    """Return the reason for the first empty window of the day; None for later ones or a window with prices."""
    if snapshot["lines"]:
        return None
    day = folder / snapshot["observed_at"][:10]
    empties = 0
    for receipt in day.glob("*.json.gz"):
        if verified(receipt):
            other = json.loads(gzip.decompress(receipt.read_bytes()))
            if not other.get("lines") and other.get("observed_at", "") <= snapshot["observed_at"]:
                empties += 1
    return reason_codes(snapshot) if empties == 1 else None


def note_text(reason, observed_at):
    if not re.fullmatch(r"[a-z0-9_ ,;]+", reason or ""):
        raise ValueError("Unexpected reason")
    at = parse(observed_at).astimezone(ZoneInfo("Europe/London"))
    return ("Corners: no prices in the %s UK window (%s). Later empty windows today stay quiet; "
            "reasons are saved privately." % (at.strftime("%H:%M"), reason))


def send_note(text):
    from urllib.parse import urlencode
    data = urlencode({"chat_id": os.environ["OPS_CHAT"], "text": text}).encode()
    url = "https://api.telegram.org/bot" + os.environ["OPS_BOT"] + "/sendMessage"
    with urllib.request.build_opener(NoRedirect).open(url, data=data, timeout=15) as response:
        if not json.load(response).get("ok"):
            raise ValueError("Alert not accepted")

def main(args):
    if args[0] == "alert":
        return alert(args[1])
    if args[0] == "empty-note":
        return send_note(note_text(os.environ.get("EMPTY_REASON", ""), os.environ.get("EMPTY_AT", "")))
    root = Path(args[1])
    folder = root/"prices/football-corners"
    start = now()
    review = os.getenv("REVIEW_CORNER_REFUSAL") == "true"
    if args[0] == "complete":
        snapshot = complete(root, args[2], start, review=review)
    else:
        if review:
            slot = review_slot(start)
        else:
            slot = held(os.environ.get("SLOT"), start) if args[0] == "plan" else window(start, folder)
        if not slot:
            return
        if args[0] == "check":
            emit("due", "yes")
            emit("slot", slot)
            return
        if args[0] != "plan":
            raise ValueError("Unknown command")
        snapshot = plan(root, Path(args[2]), start, slot, review=review)
        if snapshot is None:
            return
    snapshot["finished_at"] = stamp(now())
    store(folder, snapshot)
    emit("save", "yes")
    reason = empty_note(folder, snapshot)
    if reason:
        emit("empty_note", reason)
        emit("empty_at", snapshot["observed_at"])


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        sys.exit("Private capture failed (%s)" % type(exc).__name__)
