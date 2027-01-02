"""Meter this process's provider calls against a shared UTC budget."""

import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import OpenerDirector, Request, urlopen


@dataclass(frozen=True)
class Budget:
    daily: int
    gk: int
    scorer: int
    burst: int
    interval: int
    gk_burst: int
    scorer_burst: int = 0
    board: int = 0
    props: int = 0  # like board, and never more than this
    shares: tuple = ()  # (job group, calls a day kept for it); used instead of gk and scorer above


# MoviOdds has a 5,000/month Free allowance, so 160/day fits a 31-day month.
# For MoviOdds the scorer share is reserved for T-50 and T-10 only. GK stays first.
# Up to 24 tennis board reads a day come out of the scorer share, so football keeps the 16 calls outside both shares.
# Up to 20 more a day read Bet365 double faults and aces one tennis match at a time; that job gets no calls beyond them.
# December 2026: at most 22 scorer-share calls and 81 calls in all on one day. The daily total is unchanged.
# Odds-API.io Free allows 500 per UTC day and 100 per hour.
POLICIES = {
    "moviodds": Budget(daily=160, gk=72, scorer=72, burst=30, interval=60, gk_burst=9, scorer_burst=12, board=24, props=20),
    "odds-api-io": Budget(daily=500, gk=40, scorer=195, burst=100, interval=3600, gk_burst=5, scorer_burst=15),
}
# From 5 January 2027 the free key allows 100 a day (their email, 31 Dec 2026). Five stay spare for retries.
# Team shots, corners, keeper saves and Bet365 tennis props start from this provider's fixture list, so their
# calls are kept first. Scorer odds stay valid for 36 hours, so they need few reads.
ODDS_API_100_FROM = datetime(2027, 1, 5, tzinfo=timezone.utc)
ODDS_API_100 = Budget(daily=95, gk=16, scorer=40, burst=95, interval=3600, gk_burst=0,
                      shares=(("gk", 16), ("counts", 26), ("tennis_props", 4), ("scorer", 40)))
SHARES_END_HOUR = 22  # UTC, after the last scheduled read: what is left goes to the history download
HOSTS = {"moviodds.com": "moviodds", "api.odds-api.io": "odds-api-io"}


def policy_for(provider, at=None):
    if provider == "odds-api-io" and at and at >= ODDS_API_100_FROM:
        return ODDS_API_100
    return POLICIES[provider]


def shares_headroom(policy, tier, tiers, at):
    if at.hour >= SHARES_END_HOUR:
        return 0
    return sum(max(0, count - tiers.get(name, 0)) for name, count in policy.shares if name != tier)


def provider_for(url):
    parsed = urlsplit(url)
    return HOSTS.get(parsed.hostname) if parsed.scheme == "https" else None


class Denied(RuntimeError):
    def __init__(self, provider, reason, *, hard=False):
        super().__init__(f"{provider}: {reason}")
        self.hard = hard
        self.deferred_by_budget = not hard


class StoreFailure(RuntimeError):
    pass


class SnapshotStore:
    """Compare and swap the revision in an existing private snapshot row."""

    def __init__(self, origin, key, request=urlopen, *, timeout=12):
        if not origin or not key or urlsplit(origin).scheme != "https":
            raise StoreFailure("provider budget store is not configured")
        self.endpoint = origin.rstrip("/") + "/rest/v1/goalscorer_live_snapshot"
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        self.request = request
        self.timeout = timeout

    def _call(self, verb, filters, row=None, prefer=None):
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        query = "?" + urlencode(filters) if filters else ""
        request = Request(self.endpoint + query, method=verb, headers=headers,
                          data=json.dumps(row).encode() if row is not None else None)
        try:
            with self.request(request, timeout=self.timeout) as result:
                return json.load(result)
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            raise StoreFailure(f"provider budget store request failed ({type(exc).__name__})") from None

    def read(self, key):
        data = self._call("GET", {"snapshot_key": f"eq.{key}", "select": "payload"})
        return data[0]["payload"] if data else None

    def write(self, key, old, new):
        fields = {"payload": new, "updated_at": datetime.now(timezone.utc).isoformat()}
        if old is None:
            data = self._call("POST", {"on_conflict": "snapshot_key"},
                              {"snapshot_key": key, **fields},
                              "resolution=ignore-duplicates,return=representation")
        else:
            data = self._call("PATCH", {"snapshot_key": f"eq.{key}", "payload->>revision": f"eq.{old['revision']}"},
                              fields, "return=representation")
        return len(data) == 1


def utc_now():
    return datetime.now(timezone.utc)


class Meter:
    def __init__(self, store, *, clock=utc_now, warn=print):
        self.store = store
        self.clock = clock
        self.warn = warn

    def _warn(self, provider, record, daily):
        usage = ", ".join(f"{name}={count}" for name, count in sorted(record["users"].items()))
        self.warn(f"::warning::{provider} daily budget {record['used']}/{daily} attempted calls ({usage})")

    def _update(self, provider, at, change):
        key = f"provider-budget-{provider}-{at.date().isoformat()}"
        for tries in range(8):
            old = self.store.read(key)
            record = dict(old or {})
            if not change(record):
                return
            record["revision"] = (old or {}).get("revision", 0) + 1
            daily = policy_for(provider, at).daily
            reached = record["used"] * 5 >= daily * 4 and not record.get("warned")
            record["warned"] = bool(record.get("warned") or reached)
            if self.store.write(key, old, record):
                if reached:
                    self._warn(provider, record, daily)
                return
            time.sleep(0.05 * (tries + 1))
        raise StoreFailure("provider budget changed during every update attempt")

    def import_history(self, actor, legacy, at, *, marker="imported"):
        """Carry over pre-cutover requests once per day, in the same provider row."""
        if not legacy:
            return

        def import_day(record):
            history = dict(record.get("history", {}))
            if history.get(marker):
                return False
            count = legacy["used"]
            record["used"] = record.get("used", 0) + count
            for field, name in (("users", actor), ("tiers", "research")):
                counts = dict(record.get(field, {}))
                counts[name] = counts.get(name, 0) + count
                record[field] = counts
            for bucket in (record, history):
                hours = dict(bucket.get("hours", {}))
                for hour, calls in legacy["hours"].items():
                    hours[hour] = hours.get(hour, 0) + calls
                bucket["hours"] = hours
            record["recent"] = record.get("recent", []) + legacy["recent"]
            history["used"] = history.get("used", 0) + count
            history[marker] = True
            history["balance"] = history.get("balance") or legacy["balance"]
            history["rate_limited"] = history.get("rate_limited") or legacy["rate_limited"]
            record["history"] = history
            return True

        self._update("odds-api-io", at, import_day)

    def import_crosschecks(self, starts, at):
        from prop_history_budget import CROSSCHECK_CAP, CROSSCHECK_DAY, moment

        if at.date().isoformat() != CROSSCHECK_DAY:
            return 0
        dispatches = set()
        for value in starts:
            started = moment(value)
            if started is None or started.date() != at.date() or started > at:
                raise ValueError("Invalid cross-check reservation time")
            dispatches.add(started)
        for started in sorted(dispatches):
            self.import_history("History cross-check (reserved)", {
                "used": CROSSCHECK_CAP,
                "hours": {started.strftime("%H"): CROSSCHECK_CAP},
                "recent": [[int(started.timestamp()), "research"]] * CROSSCHECK_CAP,
                "balance": None,
                "rate_limited": False,
            }, at, marker=f"crosscheck:{started.isoformat()}")
        return CROSSCHECK_CAP * len(dispatches)

    def observe_history(self, at, status, headers):
        from prop_history_budget import balance

        def note(record):
            history = dict(record["history"])
            previous = history.get("balance") or {}
            if previous.get("at", "") <= at.isoformat():
                history["balance"] = {"at": at.isoformat(), **balance(headers)}
            history["rate_limited"] = bool(history.get("rate_limited") or status == 429)
            record["history"] = history
            return True

        self._update("odds-api-io", at, note)

    def take(self, provider, tier, actor, policy=None, *, history_options=None, window_claim=None):
        fixed, group = policy, tier
        for tries in range(8):
            at = self.clock().astimezone(timezone.utc)
            policy = fixed or policy_for(provider, at)
            tier = "research" if group in ("counts", "tennis_props") and not policy.shares else group
            key = f"provider-budget-{provider}-{at.date().isoformat()}"
            old = self.store.read(key)
            snapshot = old or {}
            if window_claim and window_claim in snapshot.get("movi_window_attempts", []):
                duplicate = Denied(provider, "window already attempted")
                duplicate.already_attempted = True
                raise duplicate
            used = snapshot.get("used", 0)
            users = dict(snapshot.get("users", {}))
            tiers = dict(snapshot.get("tiers", {}))
            keeper = tier == "gk"
            if used >= policy.daily and not keeper:
                raise Denied(provider, "daily cap", hard=True)
            headroom = max(0, policy.gk - tiers.get("gk", 0)) if tier != "gk" else 0
            lent = {"board": policy.board, "props": policy.props}  # calls a day lent out of the scorer share
            shared = tiers.get(tier, 0) < lent.get(tier, 0)
            if tier == "props" and not shared:
                raise Denied(provider, "daily share used")
            if tier in ("research", "board") and not shared:
                headroom += max(0, policy.scorer - tiers.get("scorer", 0) - sum(min(tiers.get(name, 0), calls) for name, calls in lent.items()))
            if policy.shares and not keeper:
                headroom = shares_headroom(policy, tier, tiers, at)
            if used + headroom >= policy.daily and not keeper:
                raise Denied(provider, "daily priority headroom")
            timestamp = int(at.timestamp())
            cutoff = timestamp - policy.interval
            recent = [entry for entry in snapshot.get("recent", []) if entry[0] > cutoff]
            prior = {}
            previous = []
            if timestamp % 86400 < policy.interval:
                day = (at - timedelta(days=1)).date().isoformat()
                prior = self.store.read(f"provider-budget-{provider}-{day}") or {}
                previous = [entry for entry in prior.get("recent", []) if entry[0] > cutoff]
            window = recent + previous
            if len(window) >= policy.burst and not keeper:
                raise Denied(provider, "rate cap", hard=True)
            reserved = max(0, policy.gk_burst - sum(t == "gk" for _, t in window)) if tier != "gk" else 0
            if tier in ("research", "board", "props"):
                reserved += max(0, policy.scorer_burst - sum(t == "scorer" for _, t in window))
            if len(window) + reserved >= policy.burst and not keeper:
                raise Denied(provider, "rate headroom")
            if history_options is not None:
                from prop_history_budget import history_stop
                if reason := history_stop(at, snapshot, *history_options, previous_day=prior.get("history")):
                    raise Denied(provider, reason)
            used += 1
            reached = used * 5 >= policy.daily * 4 and not snapshot.get("warned")
            users[actor] = users.get(actor, 0) + 1
            tiers[tier] = tiers.get(tier, 0) + 1
            recent.append([timestamp, tier])
            hour = at.strftime("%H")
            hours = dict(snapshot.get("hours", {}))
            hours[hour] = hours.get(hour, 0) + 1
            new = {**snapshot, "revision": snapshot.get("revision", 0) + 1, "used": used, "users": users, "tiers": tiers,
                   "hours": hours, "recent": recent, "warned": bool(reached or snapshot.get("warned"))}
            if window_claim:
                new["movi_window_attempts"] = [*snapshot.get("movi_window_attempts", []), window_claim]
            if history_options is not None:
                history = dict(snapshot.get("history", {}))
                history_hours = dict(history.get("hours", {}))
                history_hours[hour] = history_hours.get(hour, 0) + 1
                new["history"] = {**history, "used": history.get("used", 0) + 1, "hours": history_hours}
            if self.store.write(key, old, new):
                if reached:
                    self._warn(provider, new, policy.daily)
                return at
            time.sleep(0.05 * (tries + 1))
        raise StoreFailure("provider budget changed during every reservation attempt")


def actor_for(script):
    return re.sub(r"[^A-Za-z0-9 ./_-]", "_", " / ".join(
        (os.environ.get("GITHUB_WORKFLOW") or "local", script.stem),
    ))[:150]


def tier_for(script):
    if script.stem == "goalkeeper-saves-capture":
        return "gk"
    if script.stem in {"moviodds_scorer_prices", "goalscorer-live-hosted",
                       "run-goalscorer-pipeline", "odds-api-scrape-goalscorer"}:
        return "scorer"
    if script.stem == "team-shots-scrape-odds":
        return "counts"
    if script.stem in {"tennis-props-scrape-bet365", "tennis_match_props_reads"}:
        return "tennis_props"
    if script.stem == "tennis_softbook_capture":
        return "board"
    return "research"


def summary(text):
    print(text)
    if target := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def report_run(path):
    totals = Counter({provider: 0 for provider in POLICIES})
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            for row in handle:
                totals.update(json.loads(row))
    workflow = os.environ.get("GITHUB_WORKFLOW", "this run")
    summary(f"Provider calls for {workflow}: " + ", ".join(f"{name}={n}" for name, n in sorted(totals.items())))


class RedactedStream:
    def __init__(self, stream):
        self.stream = stream
        self.secrets = {
            os.environ[name] for name in (
                "MOVIODDS_API_KEY", "ODDS_API_KEY", "ODDS_API_IO_KEY",
                "PROVIDER_ALLOWANCE_KEY", "SUPABASE_SERVICE_ROLE_KEY",
            ) if os.environ.get(name)
        }

    def write(self, text):
        for key in self.secrets:
            text = text.replace(key, "[redacted]")
        text = re.sub(r"(?i)(api[_-]?key=)[^&\s'\"]+", r"\1[redacted]", text)
        return self.stream.write(text)

    def __getattr__(self, name):
        return getattr(self.stream, name)


def run(script, args):
    import requests

    original = requests.sessions.Session.send
    open_url = OpenerDirector.open
    popen = subprocess.Popen
    stdout, stderr = sys.stdout, sys.stderr
    previous_argv, previous_path = sys.argv, list(sys.path)
    actor, tier = actor_for(script), tier_for(script)
    attempts, errors, held, stopped, bypassed = {}, set(), set(), set(), set()
    meter = None
    history_options = None

    def get_meter():
        nonlocal meter
        if meter is None:
            meter = Meter(SnapshotStore(
                os.environ.get("PROVIDER_ALLOWANCE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL"),
                os.environ.get("PROVIDER_ALLOWANCE_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY"),
                timeout=3 if tier == "gk" else 12,
            ))
        return meter

    def configure_history(out, daily_budget, reserve):
        nonlocal history_options
        from prop_history_budget import crosscheck_starts, legacy_usage
        history_options = (daily_budget, reserve)
        now = utc_now()
        get_meter().import_history(actor, legacy_usage(out, now), now)
        return get_meter().import_crosschecks(crosscheck_starts(now), now)

    # Only the scorer capture may classify a request as an in-window read.
    # The transport still reserves every attempt, including lists and retries.
    movi_kickoff = movi_fixture = None

    def moviodds_request(kickoff, fetch, *args):
        nonlocal movi_kickoff, movi_fixture
        movi_kickoff = kickoff
        if len(args) == 2 and args[0] == "/quotes":
            movi_fixture = args[1].get("fi")
        try:
            return fetch(*args)
        finally:
            movi_kickoff = movi_fixture = None

    def charge(provider, url=""):
        if provider in stopped and tier != "gk":
            raise Denied(provider, "provider refused earlier in this run", hard=True)
        at = None
        if provider not in bypassed:
            try:
                options = history_options if provider == "odds-api-io" else None
                priority = "research" if tier == "board" else tier
                if tier == "tennis_props" and not urlsplit(url).path.endswith("/events"):
                    priority = "research"  # only the fixture list is kept for this job
                claim = None
                if provider == "moviodds" and tier != "gk":
                    priority = {"board": "board", "tennis_props": "props"}.get(tier, "research")
                    if movi_kickoff is not None:
                        minutes = (movi_kickoff - utc_now()).total_seconds() / 60
                        if 40 <= minutes <= 60 or 0 < minutes <= 20:
                            priority = "scorer"
                            if movi_fixture:
                                slot = "T50" if minutes >= 40 else "T10"
                                identity = f"{movi_fixture}:{int(movi_kickoff.timestamp())}:{slot}"
                                claim = hashlib.sha256(identity.encode()).hexdigest()
                extra = {"window_claim": claim} if claim else {}
                at = get_meter().take(provider, priority, actor, history_options=options, **extra)
            except Exception as exc:
                if tier == "gk":
                    bypassed.add(provider)
                    print(f"::warning::Keeper budget reservation unavailable for {provider}; continuing capture ({type(exc).__name__}).")
                else:
                    if isinstance(exc, Denied):
                        (errors if exc.hard else held).add(str(exc))
                    raise
        attempts[provider] = attempts.get(provider, 0) + 1
        return at

    def outcome(provider, status):
        if provider and status in {401, 403, 429}:
            errors.add(f"{provider} HTTP {status}")
        if provider and status in {401, 429}:
            stopped.add(provider)

    def metered(session, request, **kwargs):
        provider = provider_for(request.url)
        at = charge(provider, request.url) if provider else None
        history_request = at and provider == "odds-api-io" and history_options is not None
        try:
            response = original(session, request, **kwargs)
        except requests.RequestException:
            if history_request:
                get_meter().observe_history(at, None, {})
            raise
        outcome(provider, response.status_code)
        if history_request:
            get_meter().observe_history(at, response.status_code, response.headers)
        return response

    def metered_open(opener, request, *args, **kwargs):
        url = request if isinstance(request, str) else request.full_url
        provider = provider_for(url)
        if provider:
            charge(provider, url)
        try:
            reply = open_url(opener, request, *args, **kwargs)
        except HTTPError as exc:
            outcome(provider, exc.code)
            raise
        return reply

    class MeteredChild(popen):
        def __init__(self, args, *popen_args, **kwargs):
            if (isinstance(args, (list, tuple)) and len(args) >= 2
                    and all(isinstance(arg, (str, os.PathLike)) for arg in args[:2])):
                executable = Path(args[0]).stem.casefold()
                child = Path(args[1])
                if executable in {"python", "python3", Path(sys.executable).stem.casefold()} and child.suffix == ".py":
                    args = [args[0], str(Path(__file__).resolve()), *args[1:]]
            super().__init__(args, *popen_args, **kwargs)

    requests.sessions.Session.send = metered
    OpenerDirector.open = metered_open
    subprocess.Popen = MeteredChild
    sys.stdout, sys.stderr = RedactedStream(stdout), RedactedStream(stderr)
    sys.argv = [str(script), *args]
    sys.path.insert(0, str(script.parent.resolve()))
    result = 0
    try:
        options = {"init_globals": {"configure_provider_history": configure_history}} if script.stem == "prop_price_history" else {}
        if script.stem == "moviodds_scorer_prices":
            options = {"init_globals": {"moviodds_request": moviodds_request}}
        runpy.run_path(str(script.resolve()), run_name="__main__", **options)
    except Denied:
        pass
    except SystemExit as exc:
        result = exc.code if isinstance(exc.code, int) or exc.code is None else 1
    finally:
        requests.sessions.Session.send = original
        OpenerDirector.open = open_url
        subprocess.Popen = popen
        sys.stdout, sys.stderr = stdout, stderr
        sys.argv, sys.path[:] = previous_argv, previous_path
        if attempts:
            if counts_path := os.environ.get("PROVIDER_ALLOWANCE_COUNTS"):
                with open(counts_path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(attempts) + "\n")
            summary(f"Provider calls for {actor}: " + ", ".join(f"{name}={n}" for name, n in sorted(attempts.items())))
        if held:
            summary("INSUFFICIENT DATA — " + ", ".join(sorted(held)))
        for error in sorted(errors):
            summary(f"::error::{error}")
    return 1 if errors else result


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--report":
        report_run(Path(sys.argv[2]))
        raise SystemExit(0)
    if len(sys.argv) < 2:
        raise SystemExit("Usage: provider_allowance.py SCRIPT [ARGS...] or --report COUNTS_FILE")
    raise SystemExit(run(Path(sys.argv[1]), sys.argv[2:]))
