#!/usr/bin/env python3
"""Weekly encrypted backup of the PC's irreplaceable Il Margine files to MEGA.

restic (encrypted, versioned, only uploads changes) writes to MEGA through rclone.
Live SQLite databases are copied with SQLite's own backup API first, so a file
that is mid-write is never uploaded half-done.

Modes:
  init          ask for the backup password (typed by Simone), store it with
                Windows DPAPI, create the restic repository on MEGA
  dry-run       report what would be uploaded and its size; uploads nothing
  run           the weekly job: stage databases, back up, apply 8 weekly +
                12 monthly retention, spot-check 1% of data, report to Telegram
  restore-test  restore one database and one file into a scratch folder,
                verify them, report size and time

No key or password is ever printed or written to the log.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "pc-backup.json"
SNAPSHOT_SUFFIX = ".snapshot"
STALE_LOCK_HOURS = 12
GB = 1024 ** 3

Runner = Callable[[list[str], dict[str, str]], "CmdResult"]


@dataclass
class CmdResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass
class StagedDb:
    source: str
    staged: str = ""
    size: int = 0
    sha256: str = ""
    quick_check: str = ""
    skipped: str = ""


@dataclass
class RunReport:
    mode: str
    ok: bool = False
    started: str = ""
    seconds: float = 0.0
    data_added: int = 0
    data_added_packed: int = 0
    files_new: int = 0
    files_changed: int = 0
    bytes_processed: int = 0
    repo_bytes: int | None = None
    quota: str = ""
    quota_pct: float = 0.0
    snapshot_id: str = ""
    staged: list[StagedDb] = field(default_factory=list)
    unstaged_sqlite: list[tuple[str, int]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    restore_detail: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- utilities

def now_text() -> str:
    """Real local clock time (UK on the PC)."""
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def expand(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(path))


def load_config(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("staging_dir", "log_file", "lock_file", "restore_dir", "password_blob"):
        cfg[key] = expand(cfg[key])
    cfg["include"] = [expand(p) for p in cfg["include"]]
    cfg["databases"] = [expand(p) for p in cfg["databases"]]
    return cfg


_SECRET_PATTERNS = [
    re.compile(r"bot\d{6,}:[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b\d{6,13}:AA[A-Za-z0-9_-]{25,}\b"),
    re.compile(r"(?i)(password|passwd|pass|token|secret|key)\s*[=:]\s*\S+"),
]


def redact(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


def gb(n: int | None) -> str:
    return "?" if n is None else f"{n / GB:.2f} GB"


def sha256_file(path: Path, chunk: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def staged_name(source: str) -> str:
    """Stable, collision-safe name: last three path parts joined with '__'."""
    parts = [p for p in re.split(r"[\\/]+", source) if p and not p.endswith(":")]
    return "__".join(parts[-3:]) + SNAPSHOT_SUFFIX


# ---------------------------------------------------------------- lock

def acquire_lock(path: str, stale_hours: float = STALE_LOCK_HOURS) -> bool:
    lock = Path(path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists() and time.time() - lock.stat().st_mtime > stale_hours * 3600:
        lock.unlink()
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as fh:
        fh.write(f"{os.getpid()} {now_text()}\n")
    return True


def release_lock(path: str) -> None:
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------- sqlite staging

def snapshot_sqlite(source: Path, dest: Path) -> tuple[int, str, str]:
    """Consistent copy via SQLite's online backup API; source opened read-only."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    if tmp.exists():
        tmp.unlink()
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=120)
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst, pages=4096)
        finally:
            dst.close()
    finally:
        src.close()
    check = sqlite3.connect(f"file:{tmp.as_posix()}?mode=ro", uri=True)
    try:
        result = check.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        check.close()
    os.replace(tmp, dest)
    return dest.stat().st_size, sha256_file(dest), str(result)


def stage_databases(
    cfg: dict[str, Any],
    staging: Path,
    free_bytes: Callable[[str], int] = lambda p: shutil.disk_usage(p).free,
) -> list[StagedDb]:
    out: list[StagedDb] = []
    db_dir = staging / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    reserve = int(cfg.get("min_free_after_staging_bytes", 0))
    for source in cfg["databases"]:
        item = StagedDb(source=source)
        src = Path(source)
        if not src.is_file():
            item.skipped = "missing"
            out.append(item)
            continue
        need = src.stat().st_size + reserve
        if free_bytes(str(db_dir)) < need:
            item.skipped = f"not enough free space to copy safely (needs {gb(need)})"
            out.append(item)
            continue
        dest = db_dir / staged_name(source)
        try:
            item.size, item.sha256, item.quick_check = snapshot_sqlite(src, dest)
            item.staged = str(dest)
            if item.quick_check != "ok":
                item.skipped = f"copy failed quick_check: {item.quick_check[:80]}"
        except sqlite3.Error as exc:
            journal = Path(source + "-journal")
            if journal.is_file() and journal.stat().st_size > 0:
                # read-only open refuses a hot journal (interrupted write) instead of reading half-written data
                item.skipped = ("INTERRUPTED WRITE (hot journal), not copied. Do NOT delete the -journal file; "
                                "copy both files first, then repair on a copy")
            else:
                item.skipped = f"sqlite error: {exc}"
            for leftover in db_dir.glob(dest.name + ".part*"):
                leftover.unlink()
        out.append(item)
    return out


def find_unstaged_sqlite(cfg: dict[str, Any]) -> list[tuple[str, int]]:
    """SQLite files inside backed-up folders that are excluded and not staged."""
    staged = {os.path.normcase(os.path.abspath(p)) for p in cfg["databases"]}
    skip_dirs = {"node_modules", ".next", ".venv", "venv", "__pycache__", ".git",
                 ".worktrees", ".codex-worktrees", "runtime-backup-clone", "restore-test", "staging"}
    found: list[tuple[str, int]] = []
    for root in cfg["include"]:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for name in filenames:
                if name.endswith(".sqlite3"):
                    full = os.path.join(dirpath, name)
                    if os.path.normcase(os.path.abspath(full)) not in staged:
                        try:
                            found.append((full, os.path.getsize(full)))
                        except OSError:
                            pass
    return sorted(found, key=lambda x: -x[1])


def write_manifest(staging: Path, staged: list[StagedDb]) -> Path:
    manifest = staging / "manifest.json"
    manifest.write_text(json.dumps({
        "written": now_text(),
        "host": socket.gethostname(),
        "databases": [s.__dict__ for s in staged],
    }, indent=2), encoding="utf-8")
    return manifest


def export_tasks(staging: Path, runner: Runner) -> str:
    """Export Il Margine Windows scheduled tasks as XML (no passwords in them)."""
    out = staging / "scheduled-tasks"
    out.mkdir(parents=True, exist_ok=True)
    target = str(out).replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop';"
        "Get-ScheduledTask | Where-Object { $_.TaskName -like 'IlMargine*' -or $_.TaskName -like 'Il Margine*' } | "
        "ForEach-Object { $n = ($_.TaskName -replace '[^A-Za-z0-9._-]','_'); "
        f"Export-ScheduledTask -TaskName $_.TaskName -TaskPath $_.TaskPath | Out-File -Encoding utf8 -FilePath (Join-Path '{target}' ($n + '.xml')) }}"
    )
    res = runner(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], dict(os.environ))
    if res.returncode != 0:
        return "task export failed"
    return ""


def disabled_tasks(runner: Runner) -> list[str]:
    """Il Margine scheduled tasks that are switched off (so a paused job is never forgotten)."""
    ps = ("Get-ScheduledTask | Where-Object { ($_.TaskName -like 'IlMargine*' -or $_.TaskName -like 'Il Margine*') "
          "-and $_.State -eq 'Disabled' } | ForEach-Object { $_.TaskName }")
    res = runner(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], dict(os.environ))
    if res.returncode != 0:
        return []
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def cleanup_staging(staging: Path) -> None:
    db_dir = staging / "db"
    if db_dir.is_dir():
        for f in db_dir.iterdir():
            if f.name.endswith(SNAPSHOT_SUFFIX) or ".snapshot.part" in f.name:
                f.unlink()


# ---------------------------------------------------------------- restic

def restic_env(cfg: dict[str, Any], password: str) -> dict[str, str]:
    env = dict(os.environ)
    env["RESTIC_REPOSITORY"] = cfg["repository"]
    env["RESTIC_PASSWORD"] = password
    env.setdefault("RESTIC_COMPRESSION", "max")
    return env


def write_exclude_file(cfg: dict[str, Any], staging: Path) -> Path:
    path = staging / "restic-excludes.txt"
    path.write_text("\n".join(cfg["exclude"]) + "\n", encoding="utf-8")
    return path


def backup_cmd(cfg: dict[str, Any], exclude_file: Path, dry_run: bool) -> list[str]:
    cmd = ["restic", "backup", "--json", "--host", cfg["host"], "--tag", "weekly",
           "--exclude-file", str(exclude_file), "--exclude-caches"]
    if dry_run:
        cmd.append("--dry-run")
    cmd += [p for p in cfg["include"] if os.path.exists(p)]
    return cmd


def forget_cmd(cfg: dict[str, Any]) -> list[str]:
    r = cfg["retention"]
    return ["restic", "forget", "--host", cfg["host"], "--keep-weekly", str(r["keep_weekly"]),
            "--keep-monthly", str(r["keep_monthly"]), "--prune", "--max-repack-size", "500M"]


def check_cmd(cfg: dict[str, Any]) -> list[str]:
    return ["restic", "check", f"--read-data-subset={cfg['check_subset']}"]


def stats_cmd() -> list[str]:
    return ["restic", "stats", "--mode", "raw-data", "--json"]


def parse_backup_summary(stdout: str) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("message_type") == "summary":
            summary = obj
    return summary


def parse_stats(stdout: str) -> int | None:
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                return int(json.loads(line)["total_size"])
            except (KeyError, ValueError, json.JSONDecodeError):
                continue
    return None


def quota_status(repo_bytes: int | None, cfg: dict[str, Any]) -> tuple[str, float]:
    if repo_bytes is None:
        return "unknown", 0.0
    pct = 100.0 * repo_bytes / cfg["quota_bytes"]
    if pct >= 95:
        return "full", pct
    if pct >= 100 * cfg["warn_fraction"]:
        return "warn", pct
    return "ok", pct


def find_node_path(ls_stdout: str, staged_or_source: str) -> str | None:
    """Find a file's path inside a snapshot listing, whatever the drive format."""
    want = staged_or_source.replace("\\", "/").rstrip("/")
    want_tail = want.split(":", 1)[-1].lower()
    for line in ls_stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            node = json.loads(line)
        except json.JSONDecodeError:
            continue
        if node.get("struct_type") != "node" or node.get("type") != "file":
            continue
        path = str(node.get("path", ""))
        if path.replace("\\", "/").lower().endswith(want_tail):
            return path
    return None


# ---------------------------------------------------------------- password (Windows DPAPI)

def _dpapi(data: bytes, protect: bool) -> bytes:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("Windows DPAPI call failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def save_password(blob_path: str, password: str) -> None:  # pragma: no cover - Windows only
    p = Path(blob_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(_dpapi(password.encode("utf-8"), protect=True))


def load_password(blob_path: str) -> str:  # pragma: no cover - Windows only
    return _dpapi(Path(blob_path).read_bytes(), protect=False).decode("utf-8")


# ---------------------------------------------------------------- reporting

def format_report(rep: RunReport) -> str:
    head = {"run": "PC backup", "dry-run": "PC backup DRY RUN", "restore-test": "PC backup RESTORE TEST",
            "init": "PC backup SETUP"}.get(rep.mode, rep.mode)
    not_saved = [Path(s.source).name for s in rep.staged if s.skipped]
    if not rep.ok:
        status = "FAILED"
    elif not_saved and rep.mode == "run":
        status = f"DONE, BUT NOT BACKED UP: {', '.join(not_saved)}"
    else:
        status = "OK"
    lines = [f"{head}: {status}", f"Started {rep.started}, took {rep.seconds / 60:.1f} min"]
    if rep.mode in ("run", "dry-run"):
        verb = "Would upload" if rep.mode == "dry-run" else "Uploaded"
        packed = f", {gb(rep.data_added_packed)} after compression" if rep.data_added_packed else ""
        lines.append(f"{verb} {gb(rep.data_added)} new{packed} ({rep.files_new} new, {rep.files_changed} changed files; "
                     f"{gb(rep.bytes_processed)} scanned)")
        if rep.snapshot_id:
            lines.append(f"Snapshot {rep.snapshot_id[:8]}")
    if rep.repo_bytes is not None:
        lines.append(f"MEGA backup size {gb(rep.repo_bytes)} ({rep.quota_pct:.0f}% of 20 GB): {rep.quota}")
    for s in rep.staged:
        name = Path(s.source).name
        if s.skipped:
            lines.append(f"DB {name}: skipped, {s.skipped}")
        elif rep.mode == "dry-run":
            lines.append(f"DB {name}: would copy {gb(s.size)}")
        else:
            lines.append(f"DB {name}: copied {gb(s.size)}, check {s.quick_check}")
    if rep.unstaged_sqlite:
        total = sum(size for _, size in rep.unstaged_sqlite)
        top = ", ".join("/".join(Path(p).parts[-3:]) + f" {gb(sz)}" for p, sz in rep.unstaged_sqlite[:3])
        lines.append(f"Not backed up: {len(rep.unstaged_sqlite)} other .sqlite3 files ({gb(total)}); largest: {top}")
    for k, v in rep.restore_detail.items():
        lines.append(f"{k}: {v}")
    lines += [f"Warning: {w}" for w in rep.warnings]
    if rep.error:
        lines.append(f"Error: {rep.error}")
    return redact("\n".join(lines))


def load_env_files() -> None:
    for name in (".env.local", "env.local"):
        path = ROOT / name
        if not path.exists():
            continue
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def send_telegram(text: str) -> bool:
    token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return False
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
        return True
    except (urllib.error.URLError, TimeoutError):
        return False


def append_log(cfg: dict[str, Any], text: str) -> None:
    log = Path(cfg["log_file"])
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"=== {now_text()}\n{redact(text)}\n")


def default_runner(cmd: list[str], env: dict[str, str]) -> CmdResult:  # pragma: no cover
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return CmdResult(proc.returncode, proc.stdout, proc.stderr)


def _fail(rep: RunReport, what: str, res: CmdResult) -> RunReport:
    rep.ok = False
    rep.error = f"{what} failed (exit {res.returncode}): {redact(res.stderr.strip()[-300:])}"
    return rep


# ---------------------------------------------------------------- modes

def do_backup(cfg: dict[str, Any], password: str, runner: Runner, dry_run: bool,
              free_bytes: Callable[[str], int] = lambda p: shutil.disk_usage(p).free) -> RunReport:
    rep = RunReport(mode="dry-run" if dry_run else "run", started=now_text())
    t0 = time.monotonic()
    staging = Path(cfg["staging_dir"])
    staging.mkdir(parents=True, exist_ok=True)
    env = restic_env(cfg, password)
    try:
        if dry_run:
            for src in cfg["databases"]:
                p = Path(src)
                rep.staged.append(StagedDb(source=src, size=p.stat().st_size if p.is_file() else 0,
                                           skipped="" if p.is_file() else "missing", quick_check="not copied in dry run"))
        else:
            rep.staged = stage_databases(cfg, staging, free_bytes)
            write_manifest(staging, rep.staged)
            warn = export_tasks(staging, runner)
            if warn:
                rep.warnings.append(warn)
            off = disabled_tasks(runner)
            if off:
                rep.warnings.append("scheduled tasks switched OFF: " + ", ".join(off))
        rep.warnings += [f"DB {Path(s.source).name} {s.skipped}" for s in rep.staged
                         if s.skipped and s.skipped != "missing"]
        rep.unstaged_sqlite = find_unstaged_sqlite(cfg)
        excl = write_exclude_file(cfg, staging)

        res = runner(backup_cmd(cfg, excl, dry_run), env)
        summary = parse_backup_summary(res.stdout)
        if res.returncode not in (0, 3) or not summary:  # 3 = some files unreadable, snapshot still made
            return _fail(rep, "restic backup", res)
        if res.returncode == 3:
            rep.warnings.append("some files could not be read (in use?)")
        rep.data_added = int(summary.get("data_added", 0))
        packed = int(summary.get("data_added_packed", 0) or 0)
        if packed and not dry_run:
            rep.data_added_packed = packed
        rep.files_new = int(summary.get("files_new", 0))
        rep.files_changed = int(summary.get("files_changed", 0))
        rep.bytes_processed = int(summary.get("total_bytes_processed", 0))
        rep.snapshot_id = str(summary.get("snapshot_id", ""))
        if dry_run:
            rep.data_added += sum(s.size for s in rep.staged if not s.skipped)

        if not dry_run:
            res = runner(forget_cmd(cfg), env)
            if res.returncode != 0:
                return _fail(rep, "restic forget/prune", res)
            res = runner(check_cmd(cfg), env)
            if res.returncode != 0:
                return _fail(rep, "restic check", res)
        res = runner(stats_cmd(), env)
        rep.repo_bytes = parse_stats(res.stdout) if res.returncode == 0 else None
        rep.quota, rep.quota_pct = quota_status(rep.repo_bytes, cfg)
        if rep.quota in ("warn", "full"):
            rep.warnings.append(f"MEGA space {rep.quota}: {rep.quota_pct:.0f}% used")
        rep.ok = True
        return rep
    finally:
        if not dry_run:
            cleanup_staging(staging)
        rep.seconds = time.monotonic() - t0


def do_restore_test(cfg: dict[str, Any], password: str, runner: Runner) -> RunReport:
    rep = RunReport(mode="restore-test", started=now_text())
    t0 = time.monotonic()
    env = restic_env(cfg, password)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    scratch = Path(cfg["restore_dir"]) / stamp
    scratch.mkdir(parents=True, exist_ok=True)
    try:
        ls = runner(["restic", "ls", "--json", "--host", cfg["host"], "latest"], env)
        if ls.returncode != 0:
            return _fail(rep, "restic ls", ls)
        db_src = cfg["restore_test"]["database"]
        targets = {
            "database": staged_name(db_src),
            "file": cfg["restore_test"]["file"],
            "manifest": str(Path(cfg["staging_dir"]) / "manifest.json"),
        }
        restored: dict[str, Path] = {}
        total = 0
        for label, want in targets.items():
            node = find_node_path(ls.stdout, want)
            if not node:
                rep.ok = False
                rep.error = f"{label} not found in latest snapshot"
                return rep
            out = scratch / Path(node.replace("\\", "/")).name
            res = runner(["restic", "dump", "--host", cfg["host"], "latest", node, "--target", str(out)], env)
            if res.returncode != 0:
                return _fail(rep, f"restic dump {label}", res)
            restored[label] = out
            total += out.stat().st_size
        manifest = json.loads(restored["manifest"].read_text(encoding="utf-8"))
        expected = next((d for d in manifest["databases"] if d.get("source") == db_src), None)
        got_sha = sha256_file(restored["database"])
        con = sqlite3.connect(f"file:{restored['database'].as_posix()}?mode=ro", uri=True)
        try:
            qc = con.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            con.close()
        sha_ok = bool(expected) and expected.get("sha256") == got_sha
        rep.restore_detail = {
            "Restored": f"{gb(total)} into {scratch}",
            "Database": f"{Path(db_src).name}, hash {'matches' if sha_ok else 'DOES NOT match'}, check {qc}",
            "File": f"{Path(cfg['restore_test']['file']).name}, {restored['file'].stat().st_size} bytes",
        }
        rep.ok = sha_ok and qc == "ok"
        if not rep.ok:
            rep.error = "restored copy did not verify"
        return rep
    finally:
        rep.seconds = time.monotonic() - t0
        if rep.ok:
            shutil.rmtree(scratch, ignore_errors=True)


def do_init(cfg: dict[str, Any], runner: Runner) -> RunReport:  # pragma: no cover - interactive, Windows
    import getpass
    rep = RunReport(mode="init", started=now_text())
    t0 = time.monotonic()
    first = getpass.getpass("Type the new backup password (not shown): ")
    second = getpass.getpass("Type it again: ")
    if not first or first != second or len(first) < 12:
        rep.error = "passwords empty, too short (min 12) or not the same"
        return rep
    save_password(cfg["password_blob"], first)
    res = runner(["restic", "init"], restic_env(cfg, first))
    if res.returncode != 0:
        return _fail(rep, "restic init", res)
    rep.ok = True
    rep.seconds = time.monotonic() - t0
    return rep


def main(argv: Iterable[str] | None = None, runner: Runner = default_runner) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["init", "dry-run", "run", "restore-test"])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--no-telegram", action="store_true")
    args = ap.parse_args(list(argv) if argv is not None else None)
    cfg = load_config(Path(args.config))
    load_env_files()

    if args.mode == "init":
        rep = do_init(cfg, runner)
    else:
        if not acquire_lock(cfg["lock_file"]):
            print("Another backup run is in progress; exiting.")
            return 2
        try:
            try:
                password = load_password(cfg["password_blob"])
            except (OSError, FileNotFoundError):
                rep = RunReport(mode=args.mode, started=now_text(), error="backup password not set up (run init)")
            else:
                if args.mode == "restore-test":
                    rep = do_restore_test(cfg, password, runner)
                else:
                    rep = do_backup(cfg, password, runner, dry_run=args.mode == "dry-run")
        finally:
            release_lock(cfg["lock_file"])

    text = format_report(rep)
    print(text)
    append_log(cfg, text)
    if not args.no_telegram and args.mode != "init":
        send_telegram(text)
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
