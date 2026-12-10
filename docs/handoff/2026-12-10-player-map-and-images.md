# Hand-off for Codex: one map of players and clubs, and the images (10 Dec 2026)

Written by Claude for Simone, 10 Dec 2026, 09:45 UK (GMT). Codex builds from this. Part A says what exists today,
with file paths. Part B is the spec. Part C is the order of work. Part D records Simone's decisions of 10 Dec.

Branches: `main` holds workflows and job tooling. `golden-with-speed-insights` ("golden") holds model code, data
and the site. The private repo `il-margine-match-archive` holds the match archive copy, the image copy and private
prices. In this document "the feed" means the private football data provider. Its name is never written in public
code, file names, commit messages or logs; its address comes from private storage.

Limit of this hand-off: the scheduled run that wrote it could not open the private repo, so the counts for the
private copy below come from the totals the daily jobs print in their run logs (10 Dec), not from reading the files.
Codex should confirm them from inside a workflow before step 1.

## Rules

- Never seed from or merge Codex's earlier FotMob-derived photo archive.
- Never load images from FotMob.
- Images are used only to identify players and clubs (cards, pages, admin), never in ads or social posts, and takedowns are honoured.
- Never name the private football data provider in public code, file names, commit messages or logs (its address comes from private storage).
- Player prop price history never goes into the public repo.
- Registered bets and past records are never changed.
- Tests first for every code change.

Note on the on-demand images: Simone decided on 8 Dec that photos outside the top five leagues and World Cup squads
are fetched on demand from the feed's public image service and cached, not saved in our copy. Simone says the
feed clearly allows this, and he confirmed it in writing on 10 Dec. Claude did not check the feed's terms;
Simone's statement is the basis.

---

## Production releases

Every production deploy needs Simone's OK for that release and must come from `golden-with-speed-insights`.
Before deploying, identify the commit serving `ilmargine.bet` and check that golden has its live data. If the
live commit isn't golden's, dispatch **Live data to golden** on `main` and wait for it to succeed. The workflow
runs `scripts/sync_live_data_to_golden.py` after each successful Football Atlas run and every three hours.
Fetch golden again and verify the fixture board and release data against the live commit before deploying the
checked golden revision. If the workflow couldn't identify the live commit or the live deployment has moved,
repeat the check. On 10 Dec an older golden fixture board emptied the homepage fixtures.

After the player map, prepare a read-only plan for Football Atlas, penalty news and the PC tennis releases to
publish through golden. Bring that plan to Simone before changing any release job.

## Part A. What exists today

### A1. Where player and club names and ids come from

| Source | Ids | Where | Notes |
|---|---|---|---|
| The feed: league list, clubs, squads, World Cup squads | numeric league, club and player ids | private repo `registry/` (`state.json`, `teams.json`, `players.json`, `squads/<club>.json`, `worldcup/<team>.json`), built by `main:scripts/football_squad_registry.py`, workflow `.github/workflows/football-squad-registry.yml` (daily 02:38 UK, 300 requests a run, squads refreshed weekly) | Players carry name, club, position, date of birth, national team id. This is already a master list in all but name: 105 leagues, 3,494 clubs, 73,879 players on 10 Dec. |
| The feed: match archive | same numeric ids, per match | private repo `match-evidence-v1/fixtures/*/current.json` and `bodies/*/*.json` (line-ups and player stats), saved by `main:scripts/match_archive_backup.py` | Gives "player X played for club Y on date D", which is what transfers are built from. |
| PitchAPI | players `p_xxxxxx`, clubs `t_xxxxxx`, position ids | golden `data/goalscorer/pitchapi/<league>/<month>.json.gz` (saved matches), `data/goalscorer/pitchapi/crosswalk.json`, `data/goalscorer/pitchapi-upcoming-lineups.json` (team sheets, from golden `scripts/pitchapi_upcoming_lineups.py`) | The crosswalk links 2,091 PitchAPI players and 96 clubs (top five leagues) to the ids and spellings of the older goalscorer player logs, not to the feed. Built by golden `scripts/pitchapi_player_logs.py` (`build_crosswalk`, `pair_players`, `history_ids`): match by folded name, then shared name word, then same minutes, goals and shots in the same match; conflicts held out (0 today). |
| Bet365 via OddsDirect | names only | `main:scripts/oddsdirect_capture.py` saves to the private copy; golden `scripts/oddsdirect_scorer_prices.py` writes `data/goalscorer/bet365-latest-quotes.json`; MoviOdds reads in golden `scripts/moviodds_scorer_prices.py` | Players and clubs as Bet365 spells them. Club matching in `oddsdirect_scorer_prices.same_club`, which borrows the club words from `shots_fable.py`. |
| Paddy Power | names only | golden `scripts/paddy_headed.py`, `scripts/paddy_keeper_prices.py`, `scripts/paddy_local_bridge.py` | Club match through `football_grosvenor.team_key`. |
| Sisal | names only | golden `scripts/sisal_*.py` | Own name handling per script. |
| Grosvenor | names only | golden `scripts/football_grosvenor.py` (`team_key`, `matches`) | Built on the shared club key. |
| Kambi | names only | golden `scripts/goalkeeper-saves-capture.py`, `scripts/headed_goal_quotes.py`, `scripts/odds-api-scrape-goalscorer.py`, `scripts/odds-api-scrape-assists.py` | Own name handling per script. |
| Fair Odds Lab board | names from the line-up sources | golden `scripts/fair_odds_board.py`, `scripts/goalscorer_v3_board.py`, `scripts/lineup_cross_check.py` | Player match uses `goalscorer_penalty_utils.best_name_match`. |
| Fable tracker ledgers | club names | golden `scripts/shots_fable.py`, `scripts/corners_fable.py`, `scripts/gk_saves_fable.py`; data under `data/football-form/*fable*` and `data/corners-ou/fable-history/` | See the six-club fix below. |
| StatsHub daily capture | StatsHub ids and names | `main:scripts/statshub_daily_contracts.py`, `/admin/statshub-daily` | Another spelling source to collect. |
| Reep (CC0 identity registry) | bridges between several providers' player ids | golden `scripts/football_identity.py`, `data/aerial/identity-registry.json.gz`, `data/football-identity/reep-research.json.gz`, `docs/football-identity.txt`, `config/football-identity-reviewed.json` | 3,671 players: 2,954 linked, 194 needing a name review. Built on FotMob person ids as the starting population, so use it only as an outside cross-check of feed ids, never as a source of FotMob ids. |
| Older FotMob-keyed files (retired feed) | FotMob ids | golden `data/goalscorer/team-logo-map.json`, `data/team-logos/europe.json`, `data/goalscorer/fotmob-player-aliases.json`, `data/goalscorer/penalty-player-portraits.json`, `data/goalscorer/lab-player-portraits.json`, `scripts/config/manager-fotmob-identities.json` | Their spellings may be reused as plain text. Their ids and image addresses may not. |

How the six-club fix worked (golden commit `da186b09`, 8 Dec, "Fable trackers: recognise six clubs the name match
missed"): Bayern Munich, 1. FC Cologne, Espanyol Barcelona, Real Betis Seville, Stade Rennais FC and Inter Milano
were never matched, so Shots Fable 5.2 priced none of their matches. `shots_fable.team_id()` matched by exact text,
then by shared words; when that could not settle it, the fix added a third step using the shared club key
`football_form_team_key` from golden `scripts/football_team_names.py` (a 51-line file with an alias table,
`FORM_TEAM_ALIASES`). Two more fixes of the same kind in the same week: `main` commit `9ec0ef12` (5 Dec) added seven
club spellings (Napoli, Lille, Auxerre, Nice, Malaga, Racing Santander, Deportivo) to
`main:scripts/hosted_match_consumers.py` because line-ups went missing, and golden commit `bdc09c2a` (5 Dec) taught
the goalscorer model ten clubs as the line-up feed spells them (Bayer 04 Leverkusen, 1. FC Union Berlin, 1. FSV
Mainz 05, FC Schalke 04, SV Werder Bremen, RC Lens, Stade Brestois, Hull City, Coventry City, Racing de Santander).
Twenty-three club spellings fixed by hand in four days is the clearest sign that one map is needed.

### A2. How names are matched today, and where it is duplicated

- Clubs: one shared key exists (golden `scripts/football_team_names.py`, `football_form_team_key`) and about 33
  golden scripts import it, but many keep their own word lists or alias tables on top: `shots_fable.py` (stop
  words and `alike`), `settlement_utils.normalize_team_name`, `football_grosvenor.team_key`,
  `main:scripts/hosted_match_consumers.clubs`, `src/lib/team-logos.ts` (`normalizeText`, alias lists),
  `src/lib/football-club-names.ts`, `src/lib/penalty-club-aliases.json`.
- Players: one fold exists in each language (golden `scripts/player_name_matching.py` `fold_name_text`, and
  `src/lib/player-name-matching.ts` `foldNameText`), but matching rules on top of it are repeated: PitchAPI
  crosswalk (`pitchapi_player_logs.py`), `goalscorer_penalty_utils.best_name_match`, `src/lib/local-football-portrait.ts`,
  `src/lib/tip-artwork.ts`, `src/components/fair-odds-lab/board-portraits.ts`.
- Counting golden scripts and site files that define their own fold, normalise or key function for football names
  (tennis left out): about 80. On `main`: 9.
- Nothing records which source spelled a name which way, or when a player changed club. Every fix is a new alias in
  one file, and the other files do not learn it.

### A3. Images today

The saved copy (private repo `images/`):
- Job: `main:scripts/football_image_backup.py`, workflow `.github/workflows/football-image-backup.yml`. Runs daily
  after the 04:30 tick (10 Dec run: 04:38 to 04:42 UK), up to 3,000 requests a run, shares the archive's lock.
- Scope: club badges and league logos for every league; player photos only for the top five leagues and World Cup
  squads, plus players seen in archived line-ups. Every league's photos would be about 2 GB.
- Index: `images/index.json`, keyed by kind (`league`, `team`, `player`) and feed id, with name, file, sha256, date
  saved, or `missing_checked` (missing images are asked again after 7 days).
- Files are named by feed id. They are not read by the site at all today.

What the site actually shows (golden):
- Player photos: `public/players/football/` holds 5,025 webp files (13.7 MB), added by Codex on 2 Dec (commits
  `fa479986`, `4496428f`, `762a9ccd`). Index files: `src/data/football-squad-portraits.json` (166 squads, 5,304
  players, 4,700 with a file), `src/data/football-player-portraits.json`, `src/data/football-portrait-clubs.json`
  (302 per-club indexes the Fair Odds Lab board fetches). The commits do not say where the photos came from. Treat
  this as the earlier Codex photo archive the Rules forbid seeding from.
- Lookup: `src/lib/local-football-portrait.ts` (name plus club, by folded name), `src/lib/tip-artwork.ts`,
  `src/lib/tip-portrait-resolver.ts`, `src/components/fair-odds-lab/board-portraits.ts`,
  `src/components/fair-odds-lab/HitPortrait.tsx`.
- "Saved player portrait indexes" loaded by the goalscorer jobs: `data/goalscorer/penalty-player-portraits.json`
  and `data/goalscorer/lab-player-portraits.json` (name key to FotMob player id), read by `scripts/lab_highlight_portraits.py`
  and the penalty jobs.
- FotMob is still loaded by the site today, against the Rules:
  - `src/lib/tip-artwork.ts` lines 97 and 106 build `images.fotmob.com` player image addresses.
  - `src/lib/club-penalty-takers.ts` line 460 does the same.
  - `src/app/api/penalty-portrait/[league]/[club]/[player]/route.ts` line 20 redirects to FotMob.
  - `src/lib/tip-share-image.tsx` line 16 allows `images.fotmob.com`; it feeds
    `src/app/tips/[slugId]/opengraph-image.tsx` and `src/app/betting-tips/[slugId]/opengraph-image.tsx`, which
    are social share pictures. Player photos in social previews also break the "never in social posts" rule.
  - `next.config.ts` line 96 lists `images.fotmob.com` as an allowed image host.
- Club badges: `public/team-logos/` (1,078 files, including `thumbs-v1/` with a `-64` size and
  `fixture-thumbs-v2/`), mapped by `src/lib/team-logos.ts`, `src/lib/team-logo-thumbnails.json`,
  `src/lib/fixture-crest-thumbnails.json`; drawn by `src/components/fair-odds-lab/ClubCrest.tsx`, which already
  falls back to a letter shield. Several logo maps carry FotMob ids and source addresses
  (`data/goalscorer/team-logo-map.json` has a FotMob `logo_base`, `data/team-logos/europe.json` has
  `fotmob_team_id` and `source_url`).
- League logos: `public/league-logos/` (15 files, top five plus cups).
- Thumbnails: `src/app/api/tip-portrait/[id]/route.ts` already serves 64, 96 and 256 px widths through the Next image
  optimiser.

### A4. What is held now (totals, 10 Dec 2026)

- Master list in the private repo: 105 leagues, 3,494 clubs, 73,879 players.
- Image job scope: 105 leagues, 3,498 clubs, 4,503 players.
- Saved image files in the private copy: 8,412, about 142 MB; 480 new on 10 Dec. Split by kind not visible from the
  logs.
- On the site (golden): 5,025 player photos (the archive above), 1,078 club badge files, 15 league logos.
- PitchAPI crosswalk: 2,091 players, 96 clubs.

### A5. Where names, photos and badges show, or are missing

- `/fair-odds-lab`: player photos on the board and hits (`board-portraits.ts`, `HitPortrait.tsx`), crests on the
  pitch (`ClubCrest.tsx`), abstract shirts when no photo (`AbstractJersey.tsx`). Photos come only from the archive
  above, so any player outside it gets the shirt.
- `/admin/models` and the signals desk (`src/app/admin/models/signals/SignalDesk.tsx` and siblings): no images at
  all in any of the 12 files. Names are plain text with no club badge, so a wrong match is hard to spot.
- `/model-monitor` (`src/app/model-monitor/shared.tsx`): club badges via `data/goalscorer/team-logo-map.json` and
  league logos from `/league-logos/`; no player photos.
- `/admin/penalties` (`PenaltyReviewDesk.tsx`): reviews penalty takers, not identities.
- Tip pages and share pictures: photos through `tip-artwork.ts` (archive, then FotMob), badges through
  `team-logos.ts`.
- What admin needs and does not have: one place that lists names no source could match, matches that are only
  probable, two sources claiming the same player, and players on today's boards with no photo, each shown with
  photo, club, date of birth and where the name came from, with buttons to link, split or ignore.

### A6. Earlier work

- Reuse:
  - `main:scripts/football_squad_registry.py` and the private `registry/`: the backbone of the map (feed ids, names,
    clubs, dates of birth).
  - `main:scripts/football_image_backup.py`: keep as is for the saved copy; its index becomes a column of the map.
  - golden `scripts/pitchapi_player_logs.py` crosswalk logic and `crosswalk.json`: the PitchAPI link, already
    reviewed.
  - golden `scripts/football_team_names.py`, `scripts/player_name_matching.py`, `src/lib/player-name-matching.ts`:
    the fold and club key. Keep one of each and make the map the only alias table.
  - golden `ClubCrest.tsx` (letter shield) and the 64/96/256 thumbnail pattern in `api/tip-portrait`.
  - Reep bridges (`scripts/football_identity.py`): as an outside cross-check only.
  - Spellings (text only) from every alias table above, including the 23 club fixes of 5 to 8 Dec.
- Do not reuse: `codex/football-squad-portraits-20261202`, `codex/football-local-headshots-20261202`,
  `codex/football-portrait-recovery-20261202` (all merged into golden; this is the photo archive),
  `codex/daily-archive-portraits-20261202`, `codex/national-photos-source-20261112`, `codex/national-tip-photos-20261112`,
  `codex/lab-hit-portraits-20261113` and the other `codex/*portrait*` branches: same archive or FotMob ids. Do not
  carry over any FotMob id, address or photo.
- Already merged on `main`, nothing left to take: `claude/image-backup`, `claude/image-backup-lock`,
  `claude/image-scope`, `claude/image-size-report`.
- Look at, do not merge: `codex/football-identity-20261015` (one commit not in golden),
  `codex/gk-provider-aliases-20261018`, `codex/keeper-identity-data-20261104`, `codex/pick-club-spelling-20261120`,
  `claude/archive-club-names`, `claude/model-feed-club-names`: spellings to collect.

---

## Part B. The spec

### B1. What the master map is

One record per player, per club and per league, each with an Il Margine id that never changes and is never reused.
Format: `IMP-000001` players, `IMC-00001` clubs, `IML-0001` leagues. Our own id, not the feed id, so a player who
appears first in another source can still be held, and so the public side never shows feed ids.

Player record:

```json
{
  "id": "IMP-000123",
  "name": "Display name",
  "date_of_birth": "2001-04-02",
  "position": "FW",
  "status": "confirmed",
  "ids": {"feed": 12345, "pitchapi": "p_00DKwH", "logs": "9689", "statshub": "..."},
  "spellings": [
    {"text": "J. Smith", "source": "bet365", "status": "probable", "rule": "name-club-date", "first_seen": "2026-12-01", "last_seen": "2026-12-09"}
  ],
  "clubs": [
    {"club": "IMC-00045", "from": "2025-07-01", "to": "2026-01-31", "how": "line-up"},
    {"club": "IMC-00102", "from": "2026-02-02", "to": null, "how": "squad list"}
  ],
  "national_team": "IMC-03001",
  "image": {"saved": true, "version": "sha256 first 12", "blocked": false},
  "created": "2026-12-11", "updated": "2026-12-11"
}
```

Club record: id, display name, short name, country, current league, `national` flag, `ids` (feed, PitchAPI,
football-data.co.uk code, StatsHub), `spellings` (same shape), `image`. League record: id, name, country, `ids`,
`image`.

`status`: `confirmed` (linked by id, or by an admin decision), `probable` (name and club and date agree and only one
candidate), `review` (held, not used by any model until decided). Keep the status and basis of each cross-source
link, including source ids and spellings. Record whether the link was automatic or decided by admin. Reusing a
source id or following an alias preserves the evidence for the link. A probable spelling of a confirmed player
still resolves through a probable link.

Transfers: a club spell opens on the first date the player is seen for a club (squad list or line-up) and closes
the day before he is first seen for another club. Squad lists can lag a line-up, so a line-up wins on dates. A player
seen for two clubs within 14 days goes to review (loan or error). Spells are never deleted, only closed.

### B2. Where it lives

- Private repo, folder `identity/` (full map, holds feed ids):
  `players.json`, `clubs.json`, `leagues.json`, `review.json` (open items), `decisions.jsonl` (admin decisions,
  append-only, never rewritten), `takedowns.json`.
- Public repo, golden, `data/identity/` (only what is already public): our ids, display names, club spells, PitchAPI
  ids, the older log ids, public spellings (bookmakers, StatsHub, PitchAPI), the status of each exported link,
  image version and a `blocked` flag. No
  feed ids, no feed address, no dates of birth taken from the feed, no prices.
- Private storage (the same store the jobs already use for the feed's connection settings): a small server-only file
  `identity/image-ids.json` mapping our ids to feed ids, which the site's image route reads. Written by the daily
  job.

### B3. How it grows each day

The data does not need to be complete before Codex starts. The map must grow with every daily run.

New job on `main`: `scripts/football_identity_map.py`, workflow `football-identity-map.yml`, daily after the
registry job (02:38) and before the image job (04:30), sharing the archive lock. Each run:

1. Reads `registry/` and the match archive: every feed league, club and player not yet in the map gets a new id,
   status `confirmed`. Updates names, dates of birth and club spells.
2. Reads PitchAPI (`crosswalk.json`, saved matches, team sheets): links by the crosswalk first, then by the
   matching ladder in B4.
3. Collects spellings from the bookmaker captures (Bet365, Paddy Power, Sisal, Grosvenor, Kambi), the Fair Odds Lab
   board, the Fable ledgers and StatsHub. Each new spelling is linked by B4 or added to `review.json`.
4. Applies `decisions.jsonl` last, so an admin decision always wins over the automatic match.
5. Writes the private map, the public export to golden (same way other jobs write golden data), and
   `image-ids.json` to private storage.
6. Prints totals only: new players, new clubs, new spellings linked, items waiting for review, items on today's
   boards waiting for review. Never prints names, ids or addresses.

Never deletes a record; a duplicate is merged by an admin decision that points one id at the other, and the old id
keeps answering.

### B4. Matching ladder

In this order; stop at the first step that gives exactly one answer:

1. Admin decision in `decisions.jsonl`.
2. Same source id already linked.
3. Id bridge: PitchAPI crosswalk; Reep only as a cross-check that must agree, never alone.
4. Club: shared club key plus country plus league. Player: folded name plus the club he is with on that date.
5. Player: surname or shared name word plus same club plus same match line-up plus (where known) date of birth.
6. Anything else, or more than one candidate: `review`. No cross-club guessing, no fuzzy score linking on its own.

A spelling that two different players claim goes to review. Live models may use unique `probable` links as well
as `confirmed` links. Simone decides the doubtful items. Both the Python and TypeScript lookups support
confirmed-only mode. Tests and backtests default to it: the identity and every link used to reach it must be
confirmed. A probable, held or unclassified link returns no match in that mode, including through an alias or a
legacy matcher. Record the chosen mode with each test or backtest result; an explicit comparison run may include
probables. A held link is unavailable in either mode.

### B5. Admin: unmatched and doubtful names

First a report, then a page.

- Report (step 5a): the daily job writes `review.json`; the existing ops alert sends one Telegram line only when an
  item touches a match in the next 48 hours ("3 names on today's boards need a decision").
- Weekly spot-check (step 5a): Codex shows Simone 10 distinct, uniformly sampled active automatic cross-source
  links used or available to models, including probables. Exclude native registrations, manual decisions and
  held items. If fewer than 10 qualify, show all of them and give the count. Keep the map revision and draw so
  retries show the same sample for that week. In the private report show the source spelling, linked player or
  club, our id, club/date context, status and matching rule. Daily job logs still contain totals only.
  If Simone finds an error, hold the disputed link, add a failing regression, tighten the rule that made the
  match and rerun it on the affected automatic links. Preserve registered bets and past records.
- Page (step 5b): `/admin/identity` on golden, behind the existing admin login. Tabs:
  - Unmatched: source spelling, source, how many rows it affects, next match, up to three candidates with photo,
    club, date of birth and the reason each was suggested. Buttons: link, new player, ignore.
  - Doubtful: `probable` links, two sources claiming one player, clubs changed within 14 days.
  - Missing images: players on today's boards with no saved photo and no on-demand photo.
  - Decided: last 100 decisions, with undo (undo is a new decision, the log is never edited).
  - Takedowns: block an image by our id.
- Decisions are written through an admin API to private storage; the daily job copies them into
  `decisions.jsonl`. Sorted by next kick-off, so today's boards come first.
- The signals desk and `/admin/models` get the club badge beside each name and a small "review" tag when the name is
  not `confirmed`.

### B6. Images: one function, three sources

The site reads every image through one function, `src/lib/identity-images.ts`:

```ts
imageFor({ kind: "player" | "club" | "league", id: string, size: number }): { src: string; placeholder: boolean }
```

1. Our saved copy first: if the public export says `image.saved` and not `blocked`, return our site's versioned
   image route. The server reads the thumbnail from the private bucket and serves the bytes.
2. The on-demand cached route second: if not saved, not blocked, and the record has a feed id (known server-side
   only), return `/api/img/{kind}/{id}/{size}?v={version}`.
3. A neutral placeholder last: a plain grey silhouette for players (`public/images/placeholder-player.svg`), the
   existing `ClubCrest` letter shield for clubs, a plain shield for leagues.

Every component (`ClubCrest`, `HitPortrait`, board portraits, tip artwork, model monitor, admin pages) calls this
function. No other code builds an image address.

Step 7 reads eligible originals from the private `images/` copy, makes webp thumbnails and uploads them to a
private Supabase Storage bucket under our ids and image versions. Club badges and league logos qualify across
all leagues. Save player photos only for players in a top-five league or a World Cup squad. Apply that scope
to new writes by the original backup job as well as the thumbnail uploader. An archived line-up appearance alone
does not qualify; an existing out-of-scope original does not qualify for upload. Other players' photos use only
the site's on-demand cache. Publish a manifest entry only when its thumbnails are available in the bucket.

Keep the whole bucket below 5,000,000,000 bytes, counting every size and stored version. Warn Simone at
4,000,000,000 bytes (80%) or when the next upload would cross that warning point. Include usage and headroom.
Serialize the capacity check with writes and account for the full incoming batch, replacements and retries.
Reject a write that would reach or exceed 5,000,000,000 bytes; report the blocked upload. The site can still use
its on-demand route when a thumbnail has not been saved.

Use square thumbnails, preserve transparency and use quality 80:
- players: 96 and 256 px (shown at up to 48 and 128 px);
- clubs: 64 and 128 px (shown at up to 32 and 64 px);
- leagues: 64 and 128 px.

On-demand route for everything else, `src/app/api/img/[kind]/[id]/[size]/route.ts` on golden, Node runtime:
- Accepts only our ids that are in `image-ids.json`, only the sizes above. Anything else: 404.
- Reads the feed's image address from a server-only Vercel setting (for example `FOOTBALL_IMAGE_ORIGIN`, never
  `NEXT_PUBLIC_`), fetches server-side with a 4 second timeout and a 2 MB limit, accepts only png, webp, jpeg.
- Returns the image bytes itself, resized to the size asked. Never a redirect, so the browser never sees the feed's
  address; upstream headers are dropped.
- Cache on success: short in browsers, long on the CDN, so a takedown can actually remove a photo (a browser that
  holds a photo for a year cannot be reached). `Cache-Control: public, max-age=86400` (browsers: one day) and
  `CDN-Cache-Control: public, max-age=31536000` (Vercel's CDN: one year, purged on a takedown). The `?v=` version
  changes the address when a photo changes. The same headers apply to the saved thumbnails.
- A confirmed missing image (the explicit signal recognised by the backup job) gets a placeholder for seven
  days. A timeout, outage or other temporary failure gets a placeholder for one hour. Keep a retry deadline per
  image identity across sizes and requests. The first request at or after the deadline may retry; simultaneous
  requests share that fetch. Limit placeholder CDN caching to the remaining delay, and browser caching to the
  shorter of one hour and that remaining delay.
- Blocked ids (takedowns): the placeholder, always.
- Not saved into our copy (Simone, 8 Dec).
- No daily cap on fetches (Simone, 10 Dec). The route only accepts ids in our map and each photo is fetched about
  once a year thanks to the CDN, so a cap would only hide photos. Instead a safety brake: if more than half of the
  last 50 fetches fail temporarily, the route serves the placeholder for one hour without asking the feed.
  A confirmed missing photo does not count as an outage.

Takedowns: adding an id to the takedown list sets `blocked` in the export, removes the saved thumbnails, bumps the
version, and purges the cached addresses on Vercel's CDN. Browsers drop the photo within a day (the browser cache
above). Codex to confirm the Vercel purge method for one address.

### B7. Tests Codex writes first

Map job (Python, `main`):
- a new feed player gets a new id; a second run changes nothing; ids are never renumbered or reused;
- a new spelling is added with source and first and last seen; a known one only moves last seen;
- a line-up for a new club closes the old spell and opens a new one; two clubs within 14 days goes to review;
- two players with the same name and different dates of birth stay apart;
- a spelling with two candidates goes to review and is not linked;
- an admin decision overrides the automatic match; `decisions.jsonl` is only appended;
- regression: the six clubs of 8 Dec, the seven of 5 Dec and the ten of 5 Dec all resolve to one club each;
- regression, player with a typo: "Fabio Viera" at Hamburger SV (the HSV penalty guide spelling, from a 5 Dec
  editorial override) must not be linked silently and must not be lost: it goes to review with Fábio Vieira (the
  match records' spelling, same club) as the top candidate, and an admin decision links it. Folding accents alone
  does not catch it (Viera is missing an i), which is why review exists;
- every PitchAPI crosswalk entry maps to exactly one player id;
- the weekly draw is distinct and repeatable for the same week, covers only eligible automatic links and
  includes all eligible links when fewer than 10 exist; a disputed link is held and the correction is replayed;
- both lookup modules agree: live mode admits a unique probable, confirmed-only rejects it even through a
  confirmed target or alias, and held links never resolve; a backtest records its mode and defaults to confirmed-only;
- the public export contains no feed id, no feed address, no feed name and no price (scan the output);
- the log prints totals only (scan for names and digits runs that look like ids).

Saved thumbnails (step 7):
- top-five and World Cup players qualify; a player seen only in an out-of-scope line-up creates no saved photo
  or thumbnail, even if an original already exists; badges and league logos retain all-league coverage;
- crossing 4 GB alerts Simone; a batch reaching exactly 5 GB or exceeding it is refused, including concurrent
  writes near the cap; retries do not double-count bytes or publish missing files.

Site (golden):
- `imageFor` returns saved, then route, then placeholder, in that order; blocked always gives the placeholder;
- the route refuses unknown ids and sizes; never redirects; response holds no feed address in headers or body;
  sets the cache headers above; placeholder on a missing image, a timeout, a wrong type, a too-large body;
- with a controlled clock, repeated views and other sizes respect the original seven-day or one-hour deadline;
  the first request when each deadline expires can retry and a takedown always wins;
- a repo-wide test fails if `fotmob` appears in `src/`, `next.config.ts` or any image map used by the site;
- the share pictures (`opengraph-image.tsx`) contain no player photo and no club badge;
- no component builds an image address outside `identity-images.ts` (scan for `/players/football/`,
  `/team-logos/`, `http` in `src` attributes).

Records:
- a test that the map work never writes to the `bets` table, the settled ledgers or any `*-history*` file (hash
  before and after).

---

## Part C. Order of work (small merged steps, tests first in each)

1. Stop loading FotMob on the site: remove the FotMob addresses in `tip-artwork.ts`, `club-penalty-takers.ts`,
   `api/penalty-portrait`, `tip-share-image.tsx` and the `next.config.ts` host; fall back to the club badge. Remove
   all player photos and club badges from the share pictures (our logo and text only). Add the "no fotmob" scan
   test. Keep the earlier photo archive on the site for now (D1).
   Small separate fix, same day: correct "Fabio Viera" to "Fábio Vieira" in the 5 Dec editorial override for the
   HSV penalty guide (the Schalke matchup withholds his taker badge because of it). The spelling only; no line-up
   or penalty order change.
2. `main`: map leagues and clubs from `registry/` into private `identity/leagues.json` and `identity/clubs.json`.
   Run locally with `--dry-run` for counts. The daily private writer requires Simone's approval before setting
   the repository variable `FOOTBALL_IDENTITY_MAP_ENABLED` to `true`.
3. Players and club spells from `registry/` and the archive line-ups.
   The private player writer requires separate approval to set `FOOTBALL_IDENTITY_PLAYERS_ENABLED=true`.
   It writes `identity/players.json`, holds doubtful evidence in `identity/review.json` and keeps dated squad
   sightings in `identity/club-observations/`. Each monthly file retains the first and last observed dates for
   each player, club and source. Single dates appear once. The writer migrates older files on the next run and
   holds uncertain club overlaps for review. A rolling checkpoint carries the closed months' spells and
   the 14-day conflict window into the active month. A month change, a changed historical journal or new
   backdated evidence rebuilds it. Confirmed match sheets still contribute their actual dates.
   To see counts offline, run `python scripts/football_player_map.py --archive <private-checkout> --dry-run`.

   To close a fixed item, run `python scripts/football_player_map.py --archive <private-checkout> --resolve-review <key>`
   using its key from the private review file. Commit the updated `identity/review.json` to the private archive.
   Rerunning the command preserves the resolution date. Resolved items retain their history and drop out of
   `review_items`. Corrected missing player IDs, newly mapped clubs and repaired sheets close automatically.
   A manual resolution acknowledges the review item. It never promotes a disputed model link.

   A bad sheet produces a safe fixture reference and a reason in the job log. Find the reference in
   `identity/review.json` for the private fixture ID. The printed index is one-based in the sorted union of
   fixture directory names with current pointers and the keys in `identity/verified-lineups.json.gz` at that revision.
   The writer retains the last verified sheet for that fixture, or skips a new fixture. If a legacy player map
   has no verified checkpoint yet, a bad sheet prevents publication until repaired. Shared registry, journal
   and storage failures also stop publication.
4. PitchAPI link (crosswalk, then team sheets) and spellings (text only) from the existing alias tables.
   Replay the combined player writer with
   `python scripts/football_player_map.py --archive <private-checkout> --pitchapi-root <golden-checkout> --dry-run`.
   The totals include open reviews by kind and held fixtures. The job reads the registry's per-league club
   lists so a later cup listing still permits a domestic league match. A shared old log ID stays held for
   both claimants even if a later crosswalk drops one, until `--resolve-review` settles it. A manual
   decision is reopened while the crosswalk still shows two claimants; once it sticks, an independent log
   link held for the dispute gets its earlier status back. Spellings from tables and log names keep the
   dates they were first imported, so an unchanged run rewrites nothing. Independent dated evidence can
   still match a PitchAPI player. The existing player-writer variable controls the combined private write.

   For confirmed PitchAPI sheets, require an exact UTC kickoff and both clubs in home/away order.
   Match starters and substitutes only on their own side. One full name, folded for accents and word order,
   plus the shirt number or a known position confirms the link. A unique full name alone is probable.
   A unique shirt plus a compatible surname or consistent initials is also probable. A shirt whose names
   clearly disagree goes to review as `shirt-only`. Conflicting players, duplicate fixtures and competing
   ID claims stay in review. The private link records its supporting fixture, side, names and kit evidence.
   The PC build also supplies confirmed native sheets for covered fixtures without a price board.
5. Bookmaker, Fair Odds Lab, Fable ledger and StatsHub spellings: link or queue.
   The first source is the private Bet365 anytime-scorer snapshot from OddsDirect. Add
   `--bet365-scorers` to the combined dry-run command above and include
   `prices/oddsdirect-bet365/state/scorers.json` in the private checkout. The writer retains the fixture,
   dated club and player spellings in `identity/bet365-scorer-evidence.json.gz` when the snapshot rotates.
   Each probable player spelling needs an explicit team side and a unique folded name at that club on the
   fixture date. Private review records carry the reason, the latest fixture and kickoff, every fixture
   seen and the candidates. A name or club spelling that recurs each week is one record per club (or per
   unknown club spelling); only a missing or conflicting side stays per fixture.
   A wrong snapshot file stops the run. A malformed fixture row or name is skipped and held as a
   `bet365-fixture` review item (reference and reason only), and the saved evidence for that fixture stays. Similar names at
   the dated club can be suggested for review. The player writer variable controls the private write.
   5a. Add `--review-report` to the combined `--bet365-scorers` replay. The gated daily writer saves
   `identity/review-report.json` and the week's private `identity/spot-checks/YYYY-Www.json` with the maps.
   The report counts open decisions by kind. Each decision lists its known future kickoff times under an opaque key.
   The hourly Ops Alert Check checks every attached fixture against the next 48 hours, including the endpoints,
   and rechecks `review.json` for manual resolutions. It sends one aggregate line when a new decision or fixture
   enters the window. Its seven-day delivery receipt contains only fingerprints.

   The first daily write of the London ISO week freezes a uniform draw of up to ten distinct automatic ID or
   spelling links and a SHA-256 revision of the player and club maps that produced them. The Monday 09:00
   spot-check reads the saved rows in order. An absent report means the draw is unavailable. A published empty
   report means no links qualified. When source spelling or club/date context is unavailable, show that explicitly.

   To flag a wrong row in a private checkout, run
   `python scripts/football_player_map.py --archive <private-checkout> --hold-sample YYYY-Www ROW` using the
   saved one-based row number. `--dry-run` previews the hold. Add a failing regression, tighten the relevant rule,
   replay the combined writer with `--review-report`, and verify the disputed and dependent links before committing
   the private map and review changes together. The original weekly draw remains the record of what Simone saw.

   Paddy Power and StatsHub player props use private `identity/prop-name-evidence.json.gz`.
   Its presence enables the combined writer to replay both sources. The PC extract supplies StatsHub
   website snapshot names and historical verified sheets. The job also reads the current Paddy Power
   monthly files in `prices/odds-api-io` and the latest verified archive sheets. The projection carries
   fixture, starter roles, side, source IDs, spelling evidence and shots-market availability. Keep it in the private archive.

   Each successful PC build from merged main runs the delivery, outfield and foul checks. It copies
   changed price-free evidence and its SHA-256 receipt to the private archive's `pc-football-evidence`
   branch. Only the receipt advances when a later build has identical bytes. A change requests the
   hosted player writer on main. The next scheduled writer also checks for pending evidence.
   The writer verifies the checksum under the shared archive lock and commits the file, receipt and
   replayed maps together. If another writer wins the push, it replays from the new archive tip.
   The PC build saves the verified dataset with `evidence_handoff` set to `pending` in `report.json`.
   A successful replay request sets it to `sent`. It becomes `unchanged` when the inbox needs no update.
   A transfer failure leaves the verified build successful and prints the resend command.
   From a clean, freshly fetched main checkout,
   run `python -E -s -B scripts/football_evidence_handoff.py resend <output> --require-main <main SHA>
   --archive <original archive checkout> --warehouse <original database> --native-source <source>`
   to repeat the checks and request the hosted replay.

   Match the ordered clubs and exact UTC kickoff. Search both verified teams, including substitutes,
   for one full accent-folded spelling. A supplied club must agree. With no verified sheet, a unique
   dated squad registration can supply the club. An absent name on a verified sheet increments the source's
   absence count. Other unresolved spellings have one review decision per club and folded name, with the
   source fixtures and reasons attached. Unsided names stay unassigned. Both name-based rules produce probable links. A StatsHub player ID also
   needs a unique owner in both directions. Held evidence is excluded from lookup and weekly sampling.

   For Paddy Power, a spelling absent from the exact sheet can qualify as `repeated-near-match`.
   It needs a single near candidate across both complete teams on at least three distinct native fixtures
   at the same club. Another candidate anywhere in the evidence, a disputed link, or a different linked
   Paddy Power spelling for that player blocks it. Bookmaker selection descriptions cannot qualify.
   A shortened sheet name can also match if it shares a full name component with the quote and the
   identified player's primary map name agrees with the entire quote. Record the supporting fixtures and third kickoff.
   Where a verified sheet omits native IDs, the private extract can restore one from a uniquely agreeing
   name and side on that fixture, corroborated by the native match player list for the same club.

   The private writer saves per-fixture starter coverage in `identity/prop-starter-coverage.json.gz`.
   It counts verified outfield starters missing a usable pre-kickoff Paddy Power shots or shots-on-target price,
   including games where a capture was attempted and yielded no prices. A starter missing both markets
   creates one review per club and folded name. Suggestions come from unlinked Paddy Power shot prices
   in that fixture. Count goalkeepers separately and mark unknown starter positions as unassessed.
   Show exact-only and retrospective repeated-link coverage, and the count with links qualified by kickoff.
   A fixture with conflicting team and player shot totals is listed as excluded.

   Fable's private research backtest admits confirmed links and probable `verified-sheet` links after the
   pre-match and match-total checks. Report `dated-registry` links separately. Public lookups remain
   confirmed-only. A player's recorded link status stays probable when the identity rests on a name.
   Fable can opt into `fable_research_with_repeated` for a sensitivity test. The incremental sample
   `fable_repeated_near` admits qualifying rows from the third supporting kickoff onward.

   5b. `/admin/identity` read-only. 5c. Decisions and undo.
6. Public export to golden, plus one lookup module in each language (golden `scripts/identity_map.py`,
   `src/lib/identity-map.ts`), with confirmed-only lookup for tests and backtests.
   The gated public writer reads a single committed private snapshot and stages only
   `data/identity/map.json.gz` on golden. Enable `FOOTBALL_IDENTITY_PUBLIC_EXPORT_ENABLED`
   after the verified first private write and approval to publish. The export carries canonical IDs,
   display names, dated club spells, spellings without source tags, and the status of each public link.
   Keep spelling provenance in the private map. The public writer compares the projected content
   with golden and allows at least 24 hours between commits that change the map.
   In both languages, load the map once. Query by canonical ID, source and source ID, or spelling.
   Player names require a club and an ISO date. Public entry points enforce confirmed evidence.
   Model lookups can explicitly select live mode. Successful results also carry the mode and
   weakest status on the path used to resolve the player or club.
7. Apply the B6 saving scope to the backup and uploader. Upload eligible thumbnails under our ids to private
   Supabase Storage, with a manifest, a 4 GB warning and a hard limit below 5 GB.
   The backup reads current top-five and World Cup squad files. Its private thumbnail upload runs
   under the same archive lock when Claude enables `FOOTBALL_IDENTITY_THUMBNAILS_ENABLED`.
   It uses the dedicated private bucket `football-identity-thumbnails` and keys
   `<canonical-id>-<version>-<size>.webp`. All writers to this bucket must share that lock.
   After both sizes are available, the job commits `images/thumbnails.json` and the private
   maps’ saved/version fields together. Capacity warnings and blocked uploads go to the ops chat.
   Public export stays unset until a site page uses the lookups and Claude authorizes it.
8. `imageFor`, the placeholder files, then the route with the B6 retry deadlines; switch `ClubCrest`, `HitPortrait`, board portraits, tip
   artwork and the model monitor one at a time.
9. Badges and review tags on `/admin/models` and the signals desk.
10. Retire the earlier photo archive from the site (`public/players/football/`, its three index files) and the
    FotMob-keyed maps, once step 8 shows our images for the same players (Simone, 10 Dec: once covered).
11. Move each matcher onto the map, one per pull request, with a shadow run that shows old and new give the same
    answer on saved data before switching: `shots_fable.team_id`, `corners_fable`, `gk_saves_fable`,
    `oddsdirect_scorer_prices.same_club`, `football_grosvenor.team_key`, `fair_odds_board` and
    `best_name_match`, `hosted_match_consumers.clubs`, `settlement_utils.normalize_team_name`. Past settled records
    stay as they are.
12. Takedown flow end to end.

---

## Part D. Simone's decisions (10 Dec)

1. The earlier photo archive (5,025 photos in `public/players/football/`) stays on the site until our own images
   cover the same players, then goes (step 10). Nothing is seeded from it.
2. Use a private Supabase Storage bucket for saved thumbnails. Simone's existing Pro plan includes 100 GB of
   file storage, so the expected additional storage charge is £0 while the project stays within that allowance.
   Warn at 4 GB and keep the bucket under 5 GB. Player photos outside the top five leagues and World Cup squads
   are cached by the site only (B6).
3. Retry a confirmed missing photo on the first request after seven days and a temporary failure on the first
   request after one hour (B6).
4. Share pictures for tips: no player photos and no club badges, only our logo and text. Claude's recommendation,
   because the Rules say images are never used in social posts and a share picture is one.
5. Automatically link unique probable matches for live models. Tests and backtests can use confirmed links only
   and default to that mode. Codex shows Simone 10 random automatic links each week. A wrong link triggers a
   review and a tighter matching rule (B4 and B5).
6. No daily cap on on-demand fetches; the safety brake in B6 instead.
7. Confirmed in writing: the feed's public image service may be used on demand and cached (Simone, 10 Dec).
   Claude did not read the feed's terms.
