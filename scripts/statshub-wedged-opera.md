# StatsHub dedicated Opera: restart after a wedged debugger (PC patch)

On 21 Dec 2026 the PC woke from sleep at 09:36 UK. From then on every StatsHub capture failed with DEBUG_ATTACH_TIMEOUT (about 60 an hour, plus the 10:00 props sweep and 11:00 Value Bets). The dedicated Opera had one tab and still answered /json/version, so the launcher kept reusing it, and nothing restarted it.

Fix, in two files on the PC collector (outside this repo):
- `statshub-debug-probe.cjs` (copy from scripts/ here). Before each capture, after the launcher has verified the local endpoint, it does a real Playwright attach (8 s limit) and disconnects. Exit 0 ok, 10 failed (this run is skipped quickly instead of hanging), 20 failed 3 runs in a row. The count lives in `debug-probe-state.json`.
- `Run-Capture.ps1` (apply `statshub-wedged-opera.patch`). On exit 20 it writes `OPERA_WEDGED_RESTART` to launcher.log and ops-alerts.jsonl, asks the dedicated Opera to close, force-stops only processes matching the dedicated profile and pinned executable (Get-Dedicated) if they don't exit within 10 s, clears the count and ends the run. The next due run starts Opera again through the existing start-up path. Simone's personal Opera is never matched.

This differs from the idle-close patch (#902), which is graceful only and runs when idle. A wedged browser may not answer a graceful close, so this path can force-stop it. Both patches apply together.

## Install (Dot)
1. Back up Run-Capture.ps1 with the date. Copy scripts/statshub-debug-probe.cjs into the collector folder.
2. From the collector: `git apply --check <repo>/scripts/statshub-wedged-opera.patch`, then apply it.
3. Offline tests: `node --test <repo>/scripts/tests/statshub-debug-probe/probe.test.cjs` and `powershell -NoProfile -File <repo>/scripts/tests/statshub-wedged-opera/restart.test.ps1 -Collector <collector path>`.
4. Watch the next few fixture runs: launcher.log should show no DEBUG_PROBE_FAILED while Opera is healthy. The probe adds about one second per run.
Rollback: restore the backed-up Run-Capture.ps1 (the probe file alone does nothing).
