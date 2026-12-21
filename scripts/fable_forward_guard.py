"""Memory and disk guards for the forward join.

On Windows the run puts itself in a job object with a per-process memory limit, so a fault ends
the run with MemoryError instead of exhausting the PC's commit limit. Standard library only.
"""
import ctypes
import os
import shutil
import sys
from pathlib import Path

GIB = 1024 ** 3
MIB = 1024 ** 2
_JOB = None  # keep the job handle open for the life of the process


class StartRefused(RuntimeError):
    """The PC does not have the room this run needs; nothing has been read or written."""


def _windows():
    return sys.platform == "win32"


def commit_headroom_bytes():
    """Commit limit minus committed memory (Windows), or None where it cannot be read."""
    if not _windows():
        return None
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.ullAvailPageFile)


def free_bytes(path):
    path = Path(path)
    while not path.exists() and path.parent != path:
        path = path.parent
    return shutil.disk_usage(path).free


def preflight(paths, min_free_gb, min_commit_headroom_gb, headroom=commit_headroom_bytes, free=free_bytes):
    """Refuse to start unless every drive has the free space and Windows has the commit headroom."""
    checks = {}
    for path in paths:
        have = free(path)
        checks["free_gb:" + str(path)] = round(have / GIB, 2)
        if have < min_free_gb * GIB:
            raise StartRefused(f"Not started: {path} has {have / GIB:.1f} GB free, needs {min_free_gb} GB.")
    room = headroom()
    checks["commit_headroom_gb"] = None if room is None else round(room / GIB, 2)
    if room is not None and room < min_commit_headroom_gb * GIB:
        raise StartRefused(f"Not started: commit headroom is {room / GIB:.1f} GB, needs {min_commit_headroom_gb} GB.")
    return checks


def apply_memory_cap(cap_mb):
    """Limit this process's committed memory (Windows job object). Returns True when the cap is in force."""
    global _JOB
    if not _windows() or not cap_mb:
        return False
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in
                    ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                     "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return False
    info = EXTENDED()
    info.BasicLimitInformation.LimitFlags = 0x00000100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    info.ProcessMemoryLimit = int(cap_mb) * MIB
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        return False
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        return False
    _JOB = job
    return True


def peak_memory_mb():
    """Peak memory of this process in MB: committed bytes on Windows, max resident size elsewhere."""
    if _windows():
        from ctypes import wintypes

        class COUNTERS(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
        counters = COUNTERS()
        counters.cb = ctypes.sizeof(COUNTERS)
        if kernel32.K32GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return round(max(counters.PeakPagefileUsage, counters.PeakWorkingSetSize) / MIB, 1)
        return None
    try:
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except (ImportError, OSError):
        return None


def scratch_root():
    """Where the run's scratch files go: ILMARGINE_SCRATCH, else D:/IlMargine/tmp on Windows, else the temp dir."""
    configured = os.environ.get("ILMARGINE_SCRATCH")
    if configured:
        return Path(configured)
    return Path("D:/IlMargine/tmp") if _windows() else None


SCRATCH_MARKER = "fable-forward-scratch.marker"
# Files a scratch folder may hold: the stage databases, the PR 1 single file, and SQLite's own temp files.
SCRATCH_FILES = {"raw.sqlite3", "chosen.sqlite3", "joined.sqlite3", "forward-scratch.sqlite3", SCRATCH_MARKER}


def is_scratch_folder(folder):
    """Only folders a forward-join run made for scratch: they carry the marker, or (runs before the marker)
    hold nothing but the scratch database and SQLite temp files. Release, repair or replay folders never qualify."""
    try:
        names = {f.name for f in folder.iterdir()}
        if any(f.is_dir() for f in folder.iterdir()):
            return False
    except OSError:
        return False
    extra = {n for n in names - SCRATCH_FILES if not n.startswith("etilqs_")}
    if extra:
        return False
    return SCRATCH_MARKER in names or "forward-scratch.sqlite3" in names


def remove_stale_scratch(root, prefix, older_than_hours, now=None):
    """Remove scratch folders that an interrupted run left behind (Task Scheduler's time limit, a reboot).

    Only scratch folders (see is_scratch_folder) named prefix* directly under root, and only when nothing in
    them changed for older_than_hours, so a run in progress is never touched. Returns the names removed."""
    if root is None or not Path(root).is_dir() or not older_than_hours:
        return []
    import time
    now = time.time() if now is None else now
    removed = []
    for folder in sorted(Path(root).glob(prefix + "*")):
        if not folder.is_dir() or folder.is_symlink() or not is_scratch_folder(folder):
            continue
        try:
            newest = max([folder.stat().st_mtime] + [f.stat().st_mtime for f in folder.iterdir()])
        except OSError:
            continue
        if now - newest >= older_than_hours * 3600:
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                removed.append(folder.name)
    return removed


def keep_temp_files_in(folder):
    """Send SQLite and Python temp files to the scratch folder (on Windows SQLite reads TMP/TEMP)."""
    for name in ("TMP", "TEMP", "TMPDIR", "SQLITE_TMPDIR"):
        os.environ[name] = str(folder)
