# Private Odds Drop Desk

`/ops/odds-drop-desk` checks the existing full-board admin session before any read, including React Server Component requests. Anonymous visitors go to `/admin`. The page itself holds no odds. It asks one private route, `/api/ops/odds-drop-desk`, which checks the same session and answers 404 without it. There is no public projection, job, alert or wager integration.

## How the page loads

- The route opens the collector's file once per scan and keeps it in memory (`opener.ts`, `source.ts`). It asks storage for the file's label first and downloads only when that has changed. List and graphs share one route so they share one opened file.
- The list is upcoming matches only. "All 24h" is loaded when it is picked. The page asks again after each scan and gets an empty answer when nothing is new.
- The answer to a list request carries a Server-Timing header: how long opening the file and building the list took.
- A graph is loaded when its match is clicked, complete, and again after each scan while it stays open.
- `buildRow` in `rows.ts` is the only place a row is worked out. To add a field such as a verdict, add it to `DeskRow`, set it in `buildRow` and draw it in `Board.tsx`. The transport carries any field as it is.

## Paper verdict

Consensus moves carry Bet, Watch or Skip. It is paper only and not proven. The page shows rule v3 only, frozen in `docs/research/odds-drop-verdict-v1.md` on main (section "Rule v3") and judged by the private lab, never by this page.

- `verdict.ts` is a port of `fair`, `last_scan`, `standing`, `market_at`, `opportunity` and `verdict` in `scripts/odds_drop_lab.py` and of the wave rule in `scripts/odds_drop_steam.py`, at commit 2c86745. Do not change it without a new registered version.
- A book counts, as best book or in the fair odds, only if it was received on that line at the match's latest scan at or before the judged moment. The 420 seconds stay as an outer limit. Scans come from every line of the match in the desk's file. The file keeps the times where a run of odds starts or ends, so the latest scan is exact and an earlier one is known when anything in the match started or ended there. An earlier scan where nothing changed is not in the file, as in the lab.
- A Bet needs the best odds 2% or more above the fair odds, and the minimum odds to take are 1.02 times fair. From 1% under to 2% above is Watch. Rule v2 asked for 1%. The rest is the same.
- The paper record keeps every v2 Bet and marks the ones v3 also calls.
- Two Bets that backed opposite teams of one match are tagged there: "Turn" for the later one, "Turned" for the earlier one. The lab works this out. The lab saves the feed's own league and market names, and `record.ts` turns them into the desk's names.
- `verdict-cases.json` holds made-up inputs and the Python answers. `verdict.test.mjs` must repeat every one. [How the cases were made](odds-drop-verdict-cases.md).
- The lab judges a move 60 seconds after it is first seen. The desk judges it on the odds at the last scan, so an older move usually turns to Skip.
- The desk's file only holds a book on a line where it changed its odds in the last 24 hours. The lab sees every book. A book that never moved can therefore be missing here, and the panel names the ones left out.
- Between scans the page applies two clock rules only: Skip in the last two minutes, and no verdict once the last scan is more than 420 seconds old.
- Steam lists consensus moves by the same collector rule, so each one has its verdict.
- The label on the row is green for Bet, amber for Watch and grey for Skip. Best, fair and minimum odds, the edge and the reason sit under it.
- The counts at the top are one per selection, its latest consensus move, on the odds of the last scan and with the league, market, period and search filters. A click shows exactly those moves, whatever view is open. A second click goes back.
- "Bets in 24h" lists every consensus move that was a Bet 60 seconds after it was first seen, the moment the lab judges, started matches included. Each row says how long that book kept the odds at or above the minimum, and its odds now or before kick-off. Times are as the scans saw them. It holds no results: the record is the lab's. "Not seen again" means that book was there at the last scan before the Bet was judged and missing at the next one.

## Live collector

The [workflow on main](https://github.com/simonreds76-gif/il-margine/actions/workflows/odds-drop-day.yml) owns the shared ledger. It publishes both sports and their price histories in one encrypted snapshot. Keep the existing private state, keys and schedule. Leave `ODDS_DROP_DIRECTORY` unset on the hosted site. Only the collector needs the provider key. See the [worker instructions](https://github.com/simonreds76-gif/il-margine/blob/main/docs/odds-drop-day.md) for the UK daytime budget and recovery. The worker prioritises 09:00–23:00 and uses spare allowance from 07:00. It rediscovers every scheduled competition from today and tomorrow UTC.

## Isolated manual pilot

The commands in this section are for an isolated test environment. Do not run a second collector or publish a test snapshot to the live buckets. The hosted worker has its own timing and stores price histories. The older standalone pilot sends only changes.

Use Python 3.11+ with requests installed. Set `ODDS_DROP_DIRECTORY` to one persistent, access-restricted absolute directory outside every checkout and web root. Use the same directory for every invocation and both sports. From the site checkout in PowerShell run

```powershell
python scripts/odds_drop.py --directory "$env:ODDS_DROP_DIRECTORY" --polls 3
```

One sweep is the default. The CLI accepts up to ten, paces starts using the actual cost of the last sweep, and defaults to the remaining scheduled events today plus tomorrow in UTC across **all** football and basketball leagues. Use `--day YYYY-MM-DD` to select just one UTC date. Discovery follows every page without a league filter. Reviewed competition IDs only control local fixture mapping and display names. An unknown league remains visible under its provider label. `--threshold 5` sets the starting review percentage. `--export-only` rebuilds the snapshots from the saved database and local capture files with zero provider calls.

- With `INFERSPORTS_API_KEY` set in the process environment the collector uses batches of up to 20. [The batch endpoint requires a key](https://api.infersports.dev/openapi.json). Without one it checks each selected event individually. Both paths interleave the sports. A large slate can exceed the keyless budget. After discovery the collector checks that the full slate fits before spending on odds. If it cannot fit, it records unpolled fixtures and stops. It never selects favourite leagues to make the budget fit. Both paths use the [six Free books](https://infersports.dev/coverage).
- The shared SQLite ledger reserves each attempt before sending, including failures, discovery pages and optional spot checks. It caps this collector at 48 per rolling minute and 180 keyless or 4,500 keyed per rolling 24 hours. This leaves headroom under [Free limits](https://infersports.dev/pricing). Separate applications using the same IP or key are outside this ledger. A separate SQLite exclusive lock prevents overlapping invocations. A 429 or Retry-After stops the run and stores the earliest retry time. There are no automatic retries.
- Keep `pilot.sqlite3`, sidecars, locks and snapshots private. The local Next server reads only the derived football.json or basketball.json from the configured directory. Follow the [use policy](https://infersports.dev/aup).

### Manual pilot budget

An authenticated collector targets 4,000 requests per 24 hours. The hard rolling cap is 4,500. Keyless equivalents are 160 and 180. For a complete scan the next start is the later of 90 seconds after finish and the previous start plus `ceil(86400 × requests / target)` seconds. Count all discovery pages and all full or partial batches in both sports, including failed requests. A 27-call sweep takes a slot of 584 seconds (9m 44s), roughly 148 scans per day. A 40-call sweep takes 864 seconds (14m 24s). An individual fixture can change batch position. The interval is a minimum, never a promise to observe every move.

The daily and minute guards, provider resets and Retry-After take precedence. After a stop, respect the reported earliest restart. Silent retries never run. The independent sharp health check can use this same key, so leave headroom and avoid parallel measurement runs. Every desk invocation must reuse the ledger on one persistent volume. A clean ephemeral runner without that ledger cannot enforce the shared rolling cap. There is no scheduler in this PR.

### Configuring a separate test instance

The collector requires Node 20+ and the site's installed dependencies only for delivery. The collector and site must use matching server settings `NEXT_PUBLIC_SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`. Keep provider and service credentials in process secrets. Leave `ODDS_DROP_DIRECTORY` unset on the hosted site. Keep anonymous and ordinary user access to the bucket denied. Do not add storage policies granting access.

After approval for the target environment, initialise once from an existing paced scan. Use a private directory containing real poll records. This command performs no odds requests.

```powershell
python scripts/odds_drop.py --directory "$env:ODDS_DROP_DIRECTORY" --export-only --publish --init-private-bucket
```

This creates `odds-drop-private` only if missing. Existing public buckets are refused. For a bounded collection with delivery after each scan run

```powershell
python scripts/odds_drop.py --directory "$env:ODDS_DROP_DIRECTORY" --polls 2 --publish
```

Each delivery validates that both sports belong to one poll, compresses and encrypts both derived snapshots into a single `desk-v1.bin`, replaces it in one upload and reads it back for comparison. No raw responses, SQLite files or keys are uploaded. The server derives a separate encryption key from the service credential. Republish after rotating that credential. Both writer and reader check bucket privacy. The reader checks the admin session first and sends only the selected sport. An unverified upload exits with an error and leaves the local files available for `--export-only --publish`. Failed discovery publishes an interrupted state. An old upload will show an overdue warning even if delivery fails altogether.

## Reading the board

The desk shows 24 hours of moves through the last export. The page checks for the latest saved scan 30 seconds after its earliest scheduled start. A visible page retries every minute for ten minutes, then every five minutes. It catches up on focus and resume, and shows a late warning one minute after the earliest permitted start. Refresh checks the saved snapshot on demand with a one-minute cooldown. None of these page checks calls InferSports or starts the collector. Each tab opens on All leagues. A priced fixture has a complete open market at a supported book. Recent quotes pass the snapshot and individual timestamp checks. An older open quote can still be a baseline. The latest poll's counts describe market lines, each of which can have multiple sides.

### Identifying a league

The selector, each fixture and the selected comparison show the competition's country or region. Search matches the team, country, display name and original feed code. The display dictionary uses sport, competition ID and known name together. Unrecognised leagues retain their original label and a neutral globe. International tournaments use a regional label, and the NBA shows US and Canadian flags. Flags describe the competition rather than the nationality of either team. These labels never filter discovery or participate in matching.

### Reading drops

Each match has one summary row. The biggest percentage drop among the matching selections leads the match even in Newest, which orders matches by the latest qualifying scan. Starting soonest limits the list to future kickoffs. Review requires at least one matching drop at or above the minimum. Expand it to include smaller drops on all matching markets and books. All drops also includes matches with only small drops. All price changes includes drifts. Main lines stays separate.

Select a move to view its book, market, exact handicap or total, and side. Use the chart selector or match timeline to switch among moving lines. Price history uses the tennis desk's scale functions for decimal odds, implied percentage and the full 0–100% range. Use the all, six-hour and one-hour views, the selected move control or the arrow keys. A shorter price is mint and a drift is amber. Shading separates readings where continuity is unknown.

Chart time is the UK receipt time for the stored price. An unchanged run contributes its first and last receipts. Earlier pilot observations can be isolated points. The first value is the first recorded in the rolling window. No opening price, inter-scan movement, overnight history or final closing value is inferred. The chart ends with the last receipt before kick-off. Data remains limited to the six tracked Free books and the markets supplied for the fixture.

Select any row for its bookmaker comparison. The selected move is highlighted. The complete match timeline below it includes other markets, both directions and UK comparison evidence. Provider quote time is the timestamp attached to the odds. Spotted time is our receipt of the response. Both are UK time to the second. The comparison sorts qualifying moves by provider quote time, showing the gap to the earliest observed quote, including ties. The provider timestamps the whole line, which can change when just one side moves. The spotted row separately describes detection order and the delay from the first receipt. Neither verifies the instant a bookmaker changed the price.

The comparison uses all recorded shortenings, including books and amounts filtered out of the list. It requires the same sport, event, kickoff, period, market, exact line and side. A fixed ten-minute window starts with the initial detection scan. Books in that first scan tie even when their provider clocks differ. The first drop by a different book in a later scan confirms. A repeated drop by an existing book is shown separately. Each delay is measured from the first scan’s receipt. An interval over ten minutes begins a new group. The first visible group can include earlier evidence outside the 24-hour view without adding it to the displayed totals.

### Price continuity

Each open line has two clocks. The provider timestamp records when the source last updated it. The receipt time records when this collector last saw that exact price set open. An unchanged price can renew the receipt time indefinitely across consecutive polls, even if the provider timestamp stays fixed. We keep the original observation intact across restarts.

- A valid open line establishes a baseline even if its source clock is older than five minutes. It creates no move by itself.
- A change requires the previous poll to have returned the same line open and an advancing quote timestamp. The normal receipt gap is five minutes. A longer planned interval is allowed only for consecutive polls following a completed scan. The next start and the receipt gap must both fit the recorded interval plus 60 seconds of tolerance. Both sports record their attempt before either discovery request, so a failure or crash cannot silently skip the missing scan. A jump of hours between provider timestamps is allowed. The incoming change must have both snapshot and quote times within five minutes of receipt. Delayed changes establish a new baseline without generating retrospective alerts.
- Provider stale flags, invalid or future clocks, clock regressions, contradictory prices at an identical timestamp, suspended or incomplete quotes, missing lines and skipped sweeps break continuity. The next valid appearance starts over. The first poll after upgrading establishes the new continuity records.
- The desk reports explicit provider warnings separately. The age counters describe incoming rows and can overlap the retained baseline count. A repeated price establishes only what this feed showed. It cannot verify a bookmaker's availability or stake.
- Detection ends at kickoff or a known live flag. Every sweep re-discovers scheduled events. Source delays can still conceal an early start.

Compare decimal prices with the same sport, provider event, kickoff, book, market, period, line and side. A change from 2.00 to 1.85 is 7.5% shorter. The provider handicap is the home line. The away display reverses its sign. A shift needs an explicit, unique main marker. The current schema provides none. The optional cached opening helper is provider first seen context only and cannot trigger detection.

Only exact, unambiguous football fixture matches, including reviewed whole-name aliases, are eligible for local comparison. The earliest subsequent pre-kickoff UK display on the exact market, side and line comes from the saved 1X2 and goals CSVs. Missing or unsupported matches remain unknown. Basketball stays provider-only pending explicit overtime terms. A display cannot establish stake or execution.

## Checks

```powershell
python -m unittest discover -s scripts/tests -p test_odds_drop.py
node --test scripts/tests/odds-drop-store.test.mjs src/app/ops/odds-drop-desk/*.test.mjs
npm run build
```
