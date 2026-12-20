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

Each snapshot covers the prior 24 hours at export. Each tab opens on All leagues. The selector lists every scheduled competition with priced and scheduled fixture counts and keeps earlier moves accessible. A priced fixture has a complete open decimal market at a supported book, even if too old for detection. An eligible fixture has at least one line passing the time and validity checks. Reload after collection. The last receipt and counts describe the latest recorded event poll in each sport. A row is a bookmaker market line, potentially with several sides. Only an explicit provider stale flag counts toward the provider warning percentage, weighted by market lines. Age exclusions are counted separately in priority order (provider flag, invalid clock or missing flag, old snapshot, old individual quote). An unchanged price alone does not cause an exclusion. An old quote may still be posted. Its continued availability is unknown. Source timestamps are checked separately from the 90-second cache interval. Reject stale blocks, clocks outside the last five minutes, closed or incomplete prices, duplicate lines and older observations. The first observation and the first after a gap over five minutes establish a baseline. A known live flag or reaching kickoff closes the event. Re-discovery requires scheduled status on every sweep. Provider delays can still hide an early start.

Compare decimal prices with the same sport, provider event, kickoff, book, market, period, line and side. A change from 2.00 to 1.85 is 7.5% shorter. The provider handicap is the home line. The away display reverses its sign. A shift needs an explicit, unique main marker. The current schema provides none. The optional cached opening helper is provider first seen context only and cannot trigger detection.

Feed order groups any shortening on the same selection across books within ten minutes of the first poll. Same-poll leaders tie. The lag measures receipt to first later confirmation. Changes remain visible without confirmation. This measures local detection only.

Only exact, unambiguous football fixture matches, including reviewed whole-name aliases, are eligible for local comparison. The earliest subsequent pre-kickoff UK display on the exact market, side and line comes from the saved 1X2 and goals CSVs. Missing or unsupported matches remain unknown. Basketball stays provider-only pending explicit overtime terms. A display cannot establish stake or execution.

## Checks

```powershell
python -m unittest discover -s scripts/tests -p test_odds_drop.py
npm run build
```
