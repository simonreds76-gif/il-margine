# StatsHub dedicated Opera idle close (opt-in PC patch)

The Windows collector is outside this repo. Its launcher deliberately reuses the browser and leaves the saved-profile Prop Screener tab open. The tab guard closes job tabs, not the process. When the browser is absent, the next due capture starts it again off-screen with the same profile.

This patch adds a shutdown opportunity to an existing *no work due* FixtureProps tick, not to a scoring run or a new scheduled task. It is off unless the local collector contains the file `idle-opera-close.enabled`. After eight minutes without launcher activity, it takes both capture locks and the startup lock without waiting for them. A bounded local calendar read must be fresh and clear of all in-scope T-60 to T-40 and T-10 scoring windows, plus at least five minutes before either window. It does not use StatsHub or modify the fixture calendar. Smoke runs and diagnostic hold skip it.

The close request is graceful and non-blocking. It requires exactly one browser with the existing dedicated profile and executable match, the automated off-screen launch flags, sole ownership of the loopback debugger, and a window that is still physically off-screen. If any check is uncertain it leaves Opera alone. The ordinary profile and a sign-in window brought on-screen are not closed. `OPERA_IDLE_CLOSE close_requested` means Windows accepted a close request, not that all processes have exited. A local marker records the dedicated browser PID and start time before the request. It is written to a sibling temp file and moved into place only when complete; a leftover temp file does not block startup. Under the startup lock, the next capture waits up to 10 seconds for that exact process to exit before using the debugger. If it is still alive, startup keeps the marker rather than opening a second browser or attaching to one that may be closing. After two minutes, it releases the marker and logs OPERA_IDLE_CLOSE aborted only if the original PID and start time still match, Opera is responding, and that same pinned browser solely owns the loopback port 9222. The normal debugger check still runs before capture. If any check fails, the marker stays in place. No forced kill.

## Review and rollout

Do not apply to the PC or add the flag before approval. After merge, first back up the two collector files and test on scratch copies. Run `git apply --check` from the scratch collector before applying the patch. Keep the flag absent until a quiet window. Confirm the dedicated PID and helpers actually exit, then allow a normal due capture to restart with the same saved profile, prove StatsHub is still signed in and verify real T-50 and T-10 captures. Compare Windows system committed bytes and commit limit at comparable idle points before and after actual exit; keep free disk space separate. Do not treat mocked tests as proof of persistent authentication or live restart latency. If sign-in does not survive or a timed capture is delayed, remove the opt-in flag to stop new close requests. An existing shutdown marker still protects the next startup. If a hold persists, do not clear it blindly. In a capture-free window, confirm independently that the old dedicated process is no longer in the middle of shutting down before restoring both backed-up collector files. Do not force-close Opera or clear profile data.

## Offline tests (Windows)

After patching a scratch collector:
```powershell
$env:STATSHUB_IDLE_COLLECTOR = '<scratch collector path>'
node --test scripts/tests/statshub-idle-opera/timing.test.cjs
powershell.exe -NoProfile -NonInteractive -File scripts/tests/statshub-idle-opera/locks.test.ps1 -Collector $env:STATSHUB_IDLE_COLLECTOR
```
Also run the scratch collector's existing fixture props and fixture Value Bets tests. These checks do not connect to or close any browser.
