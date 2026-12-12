"""Meter this process's provider calls against a shared UTC budget."""

import json
import os
import re
import runpy
import subprocess
import sys
import time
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


# MoviOdds has a 5,000/month Free allowance, so 160/day fits a 31-day month.
# Reserve the GK slot before the scorer and research allowances.
# The Odds-API.io daily envelope is our own budget. Its Free hourly limit is 100.
POLICIES = {
    "moviodds": Budget(daily=160, gk=72, scorer=72, burst=30, interval=60, gk_burst=9, scorer_burst=12),
    "odds-api-io": Budget(daily=250, gk=32, scorer=60, burst=100, interval=3600, gk_burst=4, scorer_burst=8),
}
HOSTS = {"moviodds.com": "moviodds", "api.odds-api.io": "odds-api-io"}


def policy_for(provider):
    return POLICIES[provider]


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

    def __init__(self, origin, key, request=urlopen):
        if not origin or not key or urlsplit(origin).scheme != "https":
            raise StoreFailure("provider budget store is not configured")
        self.endpoint = origin.rstrip("/") + "/rest/v1/goalscorer_live_snapshot"
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        self.request = request

    def _call(self, verb, filters, row=None, prefer=None):
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        query = "?" + urlencode(filters) if filters else ""
        request = Request(self.endpoint + query, method=verb, headers=headers,
                          data=json.dumps(row).encode() if row is not None else None)
        try:
            with self.request(request, timeout=12) as result:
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

    def take(self, provider, tier, actor, policy=None):
        policy = policy or policy_for(provider)
        for tries in range(8):
            at = self.clock().astimezone(timezone.utc)
            key = f"provider-budget-{provider}-{at.date().isoformat()}"
            old = self.store.read(key)
            snapshot = old or {}
            used = snapshot.get("used", 0)
            users = dict(snapshot.get("users", {}))
            tiers = dict(snapshot.get("tiers", {}))
            if used >= policy.daily:
                raise Denied(provider, "daily cap", hard=True)
            headroom = max(0, policy.gk - tiers.get("gk", 0)) if tier != "gk" else 0
            if tier == "research":
                headroom += max(0, policy.scorer - tiers.get("scorer", 0))
            if used + headroom >= policy.daily:
                raise Denied(provider, "daily priority headroom")
            timestamp = int(at.timestamp())
            cutoff = timestamp - policy.interval
            recent = [entry for entry in snapshot.get("recent", []) if entry[0] > cutoff]
            previous = []
            if timestamp % 86400 < policy.interval:
                day = (at - timedelta(days=1)).date().isoformat()
                prior = self.store.read(f"provider-budget-{provider}-{day}") or {}
                previous = [entry for entry in prior.get("recent", []) if entry[0] > cutoff]
            window = recent + previous
            if len(window) >= policy.burst:
                raise Denied(provider, "rate cap", hard=True)
            reserved = max(0, policy.gk_burst - sum(t == "gk" for _, t in window)) if tier != "gk" else 0
            if tier == "research":
                reserved += max(0, policy.scorer_burst - sum(t == "scorer" for _, t in window))
            if len(window) + reserved >= policy.burst:
                raise Denied(provider, "rate headroom")
            used += 1
            reached = used * 5 >= policy.daily * 4 and not snapshot.get("warned")
            users[actor] = users.get(actor, 0) + 1
            tiers[tier] = tiers.get(tier, 0) + 1
            recent.append([timestamp, tier])
            hour = at.strftime("%H")
            hours = dict(snapshot.get("hours", {}))
            hours[hour] = hours.get(hour, 0) + 1
            new = {"revision": snapshot.get("revision", 0) + 1, "used": used, "users": users, "tiers": tiers,
                   "hours": hours, "recent": recent, "warned": bool(reached or snapshot.get("warned"))}
            if self.store.write(key, old, new):
                if reached:
                    usage = ", ".join(f"{name}={count}" for name, count in sorted(users.items()))
                    self.warn(f"::warning::{provider} daily budget {used}/{policy.daily} attempted calls ({usage})")
                return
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
    return "research"


def summary(text):
    print(text)
    if target := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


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
    meter = Meter(SnapshotStore(
        os.environ.get("PROVIDER_ALLOWANCE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL"),
        os.environ.get("PROVIDER_ALLOWANCE_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY"),
    ))
    stdout, stderr = sys.stdout, sys.stderr
    previous_argv, previous_path = sys.argv, list(sys.path)
    actor, tier = actor_for(script), tier_for(script)
    attempts, errors, held, stopped = {}, set(), set(), set()

    def charge(provider):
        if provider in stopped:
            raise Denied(provider, "provider refused earlier in this run", hard=True)
        try:
            meter.take(provider, tier, actor)
        except Denied as exc:
            (errors if exc.hard else held).add(str(exc))
            raise
        except StoreFailure as exc:
            errors.add(str(exc))
            if tier != "gk":
                raise
            # Keeper capture must remain available during a meter outage.
            print("::warning::Keeper budget reservation unavailable; continuing capture.")
        attempts[provider] = attempts.get(provider, 0) + 1
    def outcome(provider, status):
        if provider and status in {401, 403, 429}:
            errors.add(f"{provider} HTTP {status}")
        if provider and status in {401, 429}:
            stopped.add(provider)

    def metered(session, request, **kwargs):
        provider = provider_for(request.url)
        if provider:
            charge(provider)
        response = original(session, request, **kwargs)
        outcome(provider, response.status_code)
        return response

    def metered_open(opener, request, *args, **kwargs):
        provider = provider_for(request if isinstance(request, str) else request.full_url)
        if provider:
            charge(provider)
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
        runpy.run_path(str(script.resolve()), run_name="__main__")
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
            summary(f"Provider calls for {actor}: " + ", ".join(f"{name}={n}" for name, n in sorted(attempts.items())))
        if held:
            summary("INSUFFICIENT DATA — " + ", ".join(sorted(held)))
        for error in sorted(errors):
            summary(f"::error::{error}")
    return 1 if errors else result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: provider_allowance.py SCRIPT [ARGS...]")
    raise SystemExit(run(Path(sys.argv[1]), sys.argv[2:]))
