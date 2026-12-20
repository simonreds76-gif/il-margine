# Private Odds Drop Desk

`/ops/odds-drop-desk` checks the existing full-board admin session before any read, including React Server Component requests. Anonymous visitors go to `/admin`. There is no public projection, API route, job, alert or wager integration.

## One bounded collection

Use Python 3.11+ with requests installed. Set `ODDS_DROP_DIRECTORY` to one persistent, access-restricted absolute directory outside every checkout and web root. Use the same directory for every invocation and both sports. From the site checkout in PowerShell run

```powershell
python scripts/odds_drop.py --directory "$env:ODDS_DROP_DIRECTORY" --polls 3
```

One sweep is the default. The CLI accepts up to ten, waits 91 seconds after each completed sweep, and defaults to the remaining scheduled events today plus tomorrow in UTC across **all** football and basketball leagues. Use `--day YYYY-MM-DD` to select just one UTC date. Discovery follows every page without a league filter. Reviewed competition IDs only control local fixture mapping and display names. An unknown league remains visible under its provider label. `--threshold 5` sets the starting review percentage. `--export-only` rebuilds the snapshots from the saved database and local capture files with zero provider calls.

- With `INFERSPORTS_API_KEY` set in the process environment the collector uses batches of up to 20. [The batch endpoint requires a key](https://api.infersports.dev/openapi.json). Without one it checks each selected event individually. Both paths interleave the sports. A large slate can exceed the keyless budget. The board reports unpolled fixtures separately. Both paths use the [six Free books](https://infersports.dev/coverage).
- The shared SQLite ledger reserves each attempt before sending, including failures, discovery pages and optional spot checks. It caps this collector at 48 per rolling minute and 180 keyless or 4,500 keyed per rolling 24 hours. This leaves headroom under [Free limits](https://infersports.dev/pricing). Separate applications using the same IP or key are outside this ledger. A separate SQLite exclusive lock prevents overlapping invocations. A 429 or Retry-After stops the run and stores the earliest retry time. There are no automatic retries.
- Keep `pilot.sqlite3`, sidecars, locks and snapshots private. The local Next server reads only the derived football.json or basketball.json from the configured directory. With no directory configured, a hosted server reads the corresponding file from an existing Supabase bucket named `odds-drop-private` through the server admin client, after verifying the bucket is private. Deny anonymous and ordinary authenticated storage access. No bucket creation or upload runs automatically. Only those two derived files belong there, never SQLite or raw responses. Follow the [use policy](https://infersports.dev/aup).

## Reading the board

The desk shows 24 hours of moves through the last export. Reload after collection. Each tab opens on All leagues. A priced fixture has a complete open market at a supported book. Recent quotes pass the snapshot and individual timestamp checks. An older open quote can still be a baseline. The latest poll's counts describe market lines, each of which can have multiple sides.

### Price continuity

Each open line has two clocks. The provider timestamp records when the source last updated it. The receipt time records when this collector last saw that exact price set open. An unchanged price can renew the receipt time indefinitely across consecutive polls, even if the provider timestamp stays fixed. We keep the original observation intact across restarts.

- A valid open line establishes a baseline even if its source clock is older than five minutes. It creates no move by itself.
- A change requires the previous poll to have returned the same line open, no more than five minutes between receipts, and an advancing quote timestamp. A jump of hours between provider timestamps is allowed. The incoming change must have both snapshot and quote times within five minutes of receipt. Delayed changes establish a new baseline without generating retrospective alerts.
- Provider stale flags, invalid or future clocks, clock regressions, contradictory prices at an identical timestamp, suspended or incomplete quotes, missing lines and skipped sweeps break continuity. The next valid appearance starts over. The first poll after upgrading establishes the new continuity records.
- The desk reports explicit provider warnings separately. The age counters describe incoming rows and can overlap the retained baseline count. A repeated price establishes only what this feed showed. It cannot verify a bookmaker's availability or stake.
- Detection ends at kickoff or a known live flag. Every sweep re-discovers scheduled events. Source delays can still conceal an early start.

Compare decimal prices with the same sport, provider event, kickoff, book, market, period, line and side. A change from 2.00 to 1.85 is 7.5% shorter. The provider handicap is the home line. The away display reverses its sign. A shift needs an explicit, unique main marker. The current schema provides none. The optional cached opening helper is provider first seen context only and cannot trigger detection.

Feed order groups any shortening on the same selection across books within ten minutes of the first poll. Same-poll leaders tie. The lag measures receipt to first later confirmation. Changes remain visible without confirmation. This measures local detection only.

Only exact, unambiguous football fixture matches, including reviewed whole-name aliases, are eligible for local comparison. The earliest subsequent pre-kickoff UK display on the exact market, side and line comes from the saved 1X2 and goals CSVs. Missing or unsupported matches remain unknown. Basketball stays provider-only pending explicit overtime terms. A display cannot establish stake or execution.

## Checks

```powershell
python -m unittest discover -s scripts/tests -p test_odds_drop.py
npm run build
```
