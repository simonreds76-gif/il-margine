# Dedicated StatsHub Opera tab guard (opt-in PC patch)

The installed Windows collector is outside this repository. This PR changes neither that installation nor Task Scheduler. The patch is based on the PC copy with the #732 Theo fixture hook already applied; #733 changes a separate helper and is unaffected.

## Behavior

- The launcher first proves that the browser PID for its dedicated Opera profile owns a loopback-only port 9222. Before Playwright attaches, the guard uses the verified browser debugger to list tabs. It keeps a plain Prop Screener anchor and clears duplicate anchors, recognized leftover automation tabs and unattached browser blank or start pages. It leaves other sites and attached tabs alone. The ordinary Opera profile is never enumerated by the Node guard.
- Daily and fixture jobs can still overlap. If the other job's existing lock is held, the guard preserves tabs belonging to that job. If idle, it holds the other lock briefly while cleaning. A passing guard never changes capture timing or makes a StatsHub API call.
- All three capture paths close their own tab in a bounded `finally` block, including navigation timeouts or capture failures. The launcher also checks the tabs after the job exits, while still holding the job lock.
- A re-count above five pages emits `TAB_GUARD_OVER_LIMIT` with counts only to the launcher log, stderr and local `ops-alerts.jsonl`. The capture continues with six to ten pages. Above ten pages the launcher stops at startup or makes an otherwise successful run return nonzero at finish. An unavailable guard fails closed. There is no new Telegram or network notification and no credentials, titles, URLs or debugger endpoints in an alert.

## Install only after review

When no captures are running, back up `Run-Capture.ps1`, `visible-capture.js` and `fixture-props.js` from the dedicated StatsHub collector. From that collector directory, run `git apply --check <path-to>/statshub-tab-guard.patch` before any installation. If it does not match, stop. Place `statshub-tab-guard.cjs` alongside the launcher and apply the patch. Do not change schedules, Opera shortcuts or the Theo helper. Roll back by restoring the three backups and removing the new helper when no capture is running.

## Offline checks

Run `node --test scripts/tests/statshub-tab-guard.test.cjs` from this repository. The opt-in patch was also applied to a scratch copy of the PC scripts on Windows. A mocked debugger verified the launcher at 5, 6, 10 and 11 tabs at both startup and finish. The existing fixture and T−50 Value Bets tests passed. No live browser was opened by these tests.
