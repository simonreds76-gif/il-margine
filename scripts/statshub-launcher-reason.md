# StatsHub launcher: log why a run stopped (PC patch)

On 22 Dec 2026 the 11:00 Value Bets and many match captures ended with `VISIBLE_LAUNCHER_ERROR` and nothing else, so the cause could not be proved. This patch adds one short reason and the script line number to that log entry. Debugger and web addresses are removed. No capture behaviour changes.

Install: back up Run-Capture.ps1, `git apply --check` then apply `scripts/statshub-launcher-reason.patch` in the collector folder, and run `scripts/tests/statshub-launcher-reason/reason.test.ps1 -Collector <collector path>`. Any alert check that matches the whole old line must match the `VISIBLE_LAUNCHER_ERROR` prefix instead. Rollback: restore the backup.
