# StatsHub opening props capture

This opt-in PC patch extends the existing fixture capture inside its #735 guarded tab. It adds no Windows task. It reads shots, shots on target, fouls committed and fouls won for the top five leagues and the three UEFA club competitions. The domestic discovery uses the existing fixture calendar. One separate calendar request per UEFA competition every six hours preserves its identity even when StatsHub only returns the current stage ID.

The twenty six-hour slots start at T−168h and end at T−54h. The opening collector stops at T−48h. On wake, it reads each eligible fixture's current slot at the first existing fixture-task tick and records the actual response time. Expired slots have no invented observations. Busy runs process the fixtures closest to the T−48h handoff first.

The market filter uses the StatsHub screener's published frontend parameter, `statTypes`. It checks fixture ID, market, page count and advertised row count before marking a filtered market complete. If the filter returns mixed markets, fails validation, needs more than one page or silently returns empty results while the paged read has quotes, the collector switches to paged unfiltered reads. It keeps the four target markets from those pages. Each request finishes before the next starts, with a 1.5 second pause between requests. The opening batch stops on sign-in, 403 or 429 and persists its next allowed retry. Failed filtered markets can resume in the same slot without re-reading successful ones.

A signed-in Espanyol–Celta Vigo probe on 12 December returned 275 shots, 169 shots on target, 240 fouls committed and 245 fouls won on one page each. The same fixture's unfiltered read advertised 1,685 rows over two pages. The filtered requests returned overs for that fixture. An explicit shots-under query returned zero rows. The collector keeps any side supplied by the provider.

## Installing after merge approval

1. Install the #735 tab guard if it is absent and make sure the Theo hook is present. Copy `statshub-opening-props.cjs` next to the PC's `fixture-props.js`.
2. From the collector directory, run `git apply --check <path-to>/statshub-opening-props-hook.patch` before applying it. Back up `fixture-props.js` before applying.
3. Enable the hook for the existing fixture task with `STATSHUB_OPENING_PROPS_DIR=D:\IlMargine\benchmark\statshub-props\opening`. Remove the variable to disable the hook.

## Output and first-week report

Each fixture and kickoff has its own gzip under `fixtures/`. Every observed book quote keeps its response time, side, line, price and player, plus `first_seen_at` and `first_seen_price` for that fixture/book/player/market/line/side. Repeated observations are kept. The opening price means the earliest price captured by this job.

Run the report seven days after activation using the activation timestamp with a timezone offset.

```powershell
node statshub-opening-props.cjs --report 'D:\IlMargine\benchmark\statshub-props\opening' '2026-12-12T12:00:00Z'
```

The timestamp in the example is illustrative. The report counts all attempted HTTP reads by UK date, fixtures with an opening price, book-lines with an opening price and coverage by book and market. A day with four full slots uses up to 16 filtered reads per active fixture, plus three European discovery reads per six hours. Unfiltered runs count the actual number of pages requested.
