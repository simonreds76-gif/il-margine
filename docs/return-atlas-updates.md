# Return Atlas daily publication

The owner authorised automatic publication after validation on 19 September 2026.

The existing hidden `IlMargine-Daily-AM` task starts at 10:05 local Windows time.
After its successful OnCourt refresh and betting-alert work, it runs the Atlas
publisher. There is no extra scheduled task, visitor polling, Supabase query or
paid odds API request. This desktop must be running with its usual user session;
it is not an always-on cloud scheduler.

Machine config: `D:/IlMargine/return-atlas-automation/config.json`.
Status/error/last successful version: `D:/IlMargine/return-atlas-automation/status.json`.
The AM pipeline also records a failed run if Atlas fails. Config holds only paths.
Git and Vercel use the user's existing authenticated CLI sessions.

1. Require OnCourt player/tournament/result CSVs newer than 30 hours and copy a
   stable snapshot. The morning pipeline completes before this step.
2. Download the current year's paired Pinnacle CSV once per day. Previous years
   remain cached. Annual rollover downloads the new year's archive; unavailable
   or malformed data fails closed. Existing workbook/capture supplements retain
   their distinct price-basis labels.
3. Reconcile ATP main-draw completed singles against OnCourt identities, round,
   tournament, scores, winner and surface. Exclude unpriced/unresolved records.
   OnCourt contains odds, but its local odds table has no closing timestamp and
   bookmaker mapping is not established here; these are not substituted.
4. Build a separate candidate and check all player histories and both betting
   directions. Reject disappearing or altered historical prices/results, changed
   score/event details, future records and backfills larger than 400 matches.
   Such corrections need review; they never silently rewrite published returns.
5. If accepted matches are unchanged, log the check and do not deploy. The page's
   'Data checked' date is the archive-release check, not a daily heartbeat. The
   latest included match date only advances when an eligible priced match exists.
6. Commit only the versioned archive and release manifest from an isolated sparse
   checkout; never force-push. Build a Vercel production candidate without moving
   the public alias, verify its page/index, check the branch has not advanced,
   then promote. A failed build or pre-promotion check leaves the old site live.
   A post-promotion verification failure is reported and needs investigation.

Keep three deployed archive versions, always preserving the candidate, previous
release and current live version. Older static directories are removed only from
the isolated checkout, after path validation, and remain recoverable in Git.
This bounds deployment file growth as daily updates accumulate.

Runtime: Python with openpyxl, Node, Git, Vercel CLI. All child processes use
CREATE_NO_WINDOW; the existing Windows task remains launched by hidden WScript.
The refresh has an OS-owned single-run lock. Run manually with:

```powershell
C:/Python314/python.exe D:/IlMargine/return-atlas-automation/checkout/scripts/refresh-return-atlas.py --config D:/IlMargine/return-atlas-automation/config.json --dry-run
```

Omit `--dry-run` to publish a validated change. A dirty isolated checkout is
preserved for inspection, not reset. Failed pushes are retried on a subsequent
run when the checkout is otherwise clean. Existing source attribution and photo
licence credits remain part of the release.

## Opening odds, expected wins and the luck range (23 December 2026)

`public/return-atlas/opening/` holds opening odds in their own files, so the published
archive is unchanged. `src/data/return-atlas-opening.json` points to the current files.
Rebuild after new matches are published:

```powershell
python scripts/build_opening_odds.py D:/IlMargine/return-atlas-automation/source-cache <today>
```

A match gets an opening price only when its published price equals the source's closing
price for the same players within one day. A saved opening price that changes or
disappears stops the build. The page loads these files with the first player record and
still works without them.

Expected wins use the recorded prices with the margin removed (power method). The luck
range is the ROI the same flat stakes would return at those fair chances, 95 times in 100,
shown from 30 bets.

## Tournaments, rounds and links (23 December 2026)

`context-atp-*.json` and `context-challenger-*.json` in the same folder give each published
match its level, round and tournament. They come from the results archive that settled the
match and must cover every published match exactly once, or the build stops and the last good
files stay. The same command builds them, reading the results export in
`candidate/oncourt` beside the odds cache. The publisher already runs it with each release.
The page loads them when the filters or a player record are first opened.

Links carry only filters that differ from the defaults: `year` (a season or `last12`),
`surface`, `role`, `side=against`, `odds`, `min`, `players`, `sort`, `level`, `round`,
`event`, `vs` (opponent) and `player`. Unknown values are ignored. With `player`, the
filters describe that record and the ranking keeps its own.

## Player pages (23 December 2026)

`/return-atlas/players/<name>` is one plain page for each active player with 30 or more priced ATP
main-draw matches, plus an A to Z index and `/return-atlas/sitemap.xml`. They are written once
when the site builds, from the same archive and sums as the interactive page, so every
publication refreshes them and visits cost no server work. A player gets a page as soon as he
reaches 30 matches. If two players share a name, the one with
more matches keeps the plain address and the other gets his number added.

## Links to the player pages

Pages use the name people search for; `KNOWN_AS` in `src/lib/atlas-player-pages.mjs` maps the archive's longer spellings. Add a line there when a new player's archive name is odd. `scripts/build-atlas-player-links.mjs` runs in `prebuild` and writes `atlas-player-links.json`, `atlas-player-names.json` and `atlas-popular-players.json` in `src/data`; do not edit them by hand. To link a player use `playerReturns(id)` in `src/lib/atlas-player-links.mjs`; for a written name on the server use `tipPlayers()` or `playerIdFor()` in `src/lib/atlas-player-names.mjs`. A name shared by two players returns nothing, on purpose. After changing a slug or the 30-match minimum, run `scripts/tests/atlas-player-links.test.mjs`. `/players` and `/players/<name>` are short addresses that redirect to the full ones.

Only players still on tour have a page: a match on the ATP or Challenger Tour in the last 12 months, and not in
`src/data/tennis-retired-players.json`. Add a line there when a player retires (id, name, month, source). His old
address then sends readers to the A to Z list, and he drops out of the links and the sitemap at the next site build.
