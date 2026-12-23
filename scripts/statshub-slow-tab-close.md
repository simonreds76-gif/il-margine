# StatsHub: a slow tab must not fail a saved capture (PC patch)

Between 17 and 23 Dec 2026, five complete sweeps (four Props, one Value Bets) were saved and then marked failed about five seconds later. The capture tab took longer than five seconds to close, so the collector reported `PREFLIGHT_FAILED / COLLECTOR_FAILED`, wrote an empty PARTIAL file and exited 1. After a Props run that also skipped the Team Screener.

- `statshub-tab-guard.cjs`: a slow or failed tab close no longer throws. Capture and navigation errors still do. The launcher's finish check closes the leftover tab and recounts, as it already did.
- `statshub-slow-tab-close.patch` (Run-Capture.ps1): if the finish check itself fails, it logs `TAB_GUARD_RETRY phase=finish`, waits 15 seconds and tries once more. Two failures still alert and still fail the run.

Install when no capture is running, on top of the launcher-reason patch: back up `Run-Capture.ps1` and `statshub-tab-guard.cjs`, `git apply --check` then apply `scripts/statshub-slow-tab-close.patch` in the collector folder, copy `scripts/statshub-tab-guard.cjs` there, and run `scripts/tests/statshub-slow-tab-close/finish.test.ps1 -Collector <collector path>`. Rollback: restore both backups.
