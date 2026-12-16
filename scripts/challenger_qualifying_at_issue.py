"""Keep original odds evidence and start the registered comparison on verified forecasts."""
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
import errno
from pathlib import Path
import subprocess
import sys
import time

from challenger_qualifying_source import (
    REL, atomic, digest, fname, identities, issued_rows, paired_quote,
    player_index, qualify_prices, read, utc,
)
from tennis_hardcourt_scout import locked


@contextmanager
def wait_for_worker(folder, seconds):
    until = time.monotonic() + seconds
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(locked(folder))
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN) or time.monotonic() >= until:
                    raise
                time.sleep(0.25)
        yield


def observe(root, clock):
    folder = root / REL
    registration = read(folder / "registration.json")
    if not registration:
        return None
    tours, active = identities(root)
    chosen = issued_rows(root, clock, registration, active, tours, Counter())
    if not chosen:
        return None
    pool = qualify_prices(root, clock)
    index = player_index(root / "data/oncourt/players_atp.csv") if pool else {}
    observations = []
    for key, (issued, path, packet, row) in sorted(chosen.items()):
        trace = packet.get("input_trace_sha256")
        if not trace or (folder / "decisions" / fname(key)).exists():
            continue
        price, reason = (paired_quote(root, row, pool, index) if pool
                         else (None, "no_fresh_qualifying_odds"))
        observations.append({
            "key": key, "issued_at": issued.isoformat(), "packet": path.name,
            "input_trace_sha256": trace, "odds": price, "gap": reason,
        })
    if not observations:
        return None
    # Evidence only. The registered observer makes a separate decision using odds
    # still fresh when both forecasts exist. An early price never becomes a late bet.
    evidence = folder / "issue-odds"
    evidence.mkdir(exist_ok=True)
    packet_id = digest(observations)
    path = evidence / (packet_id + ".json")
    with wait_for_worker(evidence, 2):
        if not path.exists():
            atomic(path, {"observed_at": clock.isoformat(), "fixtures": observations})
    return path


def launch(root):
    evidence = observe(root, datetime.now(timezone.utc))
    if evidence is None:
        return "no open qualifying forecasts"
    args = [sys.executable, str(Path(__file__).resolve()), str(evidence)]
    # Separate from signal delivery. The worker itself limits both child processes.
    subprocess.Popen(args, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return "saved odds evidence and started the paper check"


def work(root, evidence):
    folder = root / REL
    worker = folder / "issue-odds-worker"
    receipt = worker / (evidence.stem + ".json")
    try:
        with wait_for_worker(worker, 370):
            clock = datetime.now(timezone.utc)
            open_rows = [r for r in read(evidence)["fixtures"]
                         if timedelta(0) <= clock - utc(r["issued_at"]) <= timedelta(hours=12)
                         and not (folder / "decisions" / fname(r["key"])).exists()]
            if not open_rows:
                return
            def run(script, *args, timeout):
                subprocess.run([sys.executable, str(root / "scripts" / script), *args],
                               cwd=root, check=True, timeout=timeout)

            # Prepare both versions promptly, including forecasts initially without odds.
            # Later half-hour polls already attach the first eligible fresh price.
            missing = [r for r in open_rows if not (
                folder / "forecasts" / (fname(r["key"])[:-5] + "-" + r["input_trace_sha256"] + ".json")
            ).exists()]
            atomic(receipt, {"state":"RUNNING", "started_at":clock.isoformat()})
            if missing:
                source = read(root / "data/tennis-elo-source/native-adult-v1/status.json")
                verified = read(root / "data/tennis-input-health/forecast-freshness.json")
                games_hash = verified.get("source_hashes", {}).get("games_atp.csv")
                if (source.get("state") != "VALIDATED_RESEARCH_SOURCE"
                    or source.get("as_of_exclusive") != clock.date().isoformat() or not games_hash
                    or source.get("source_hashes", {}).get("data/oncourt/games_atp.csv") != games_hash):
                    run("tennis_elo_native_source.py", timeout=180)
                run("challenger_qualifying_source.py", timeout=180)
            else:
                run("challenger_qualifying_source.py", "--prices-only", timeout=45)
            capture = read(folder / "capture.json")
            atomic(receipt, {"state":capture.get("state"), "error":capture.get("error"),
                             "reasons":capture.get("reasons"), "price_health":capture.get("price_health"),
                             "finished_at":datetime.now(timezone.utc).isoformat()})
    except Exception as exc:
        atomic(receipt, {"state":"FAILED", "reason":type(exc).__name__,
                         "finished_at":datetime.now(timezone.utc).isoformat()})
        raise


if __name__ == "__main__":
    work(Path(__file__).resolve().parents[1], Path(sys.argv[1]))
