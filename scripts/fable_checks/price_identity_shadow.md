# Football player price identity shadow

This is an offline comparison of the existing Fable forward price inputs. It has no scheduled job, model, database writes to the warehouse or changes to the forward ledger. Run from the scripts directory against a frozen copy of the private inputs, with revision.txt in the archive root.

```text
python -B -m fable_checks.price_identity_shadow --archive ARCHIVE --warehouse SNAPSHOT.sqlite3 --golden GOLDEN_ALIAS_INPUTS --props PROPS --value VALUE --first 2026-12-09 --last 2026-12-11 --out NEW_PRIVATE_DIRECTORY
```

Use a new output directory each time. The CSV includes private names, IDs and prices. Keep it and the JSON report off the site and out of Git. The archive revision, inclusive fixture dates, file count and digest of deduplicated observations identify a replay. Use the same frozen warehouse and alias files for subsequent comparisons.

* Read StatsHub prices (including the underlying book and value captures) and MoviOdds Bet365 separately. MoviOdds uses the market poll time. Keep the last change timestamp separate. All prices use the existing pre-match filter, contract, conflict and deduplication rules. Theo rows only participate in the existing identity consistency checks. The direct OddsDirect, Paddy Power, Ladbrokes and Grosvenor archives require separate adapters.
* Compare the forward matcher with the private ID map on the same fixture, side and verified sheet. The frozen map is loaded before the replay can generate spellings. Fold accents, punctuation and explicit surname-comma-given ordering. A claimed source ID still needs compatible name evidence and a unique sheet player across both teams. Reject disputed claims, multiple owners, conflicting clubs and held sheets. Keep every proposed match probable.
* This is retrospective. The sheet observation time records when the warehouse obtained it. The map and confirmed sheets may postdate the quote. No row is authorised as a decision-time signal. Earlier capture labels do not make later evidence available at bet time.
* Coverage groups are overall, source, source/book and source/book/competition/market. Quote-to-ID uses all valid price observations. ID-to-result uses identified price observations. The player-fixture counts use a source player ID when present, otherwise the source spelling and stated club. The canonical result counts collapse all feeds, books and repeated prices to distinct fixture and surviving player pairs.
* A valid independent starting sheet may identify players even if player shots disagree with the team totals. Such fixtures supply no outcomes. Compare the accepted-fixture section separately to avoid attributing this denominator change to names. Results require exact fixture, native ID and club, positive minutes and the existing per-market checks. Zero is a valid result.
* Bet365 comparisons use the same kickoff window and a maximum five-minute gap across StatsHub and MoviOdds. An empty intersection has an undefined agreement rate.

Run the tests with `python -E -s -B -m unittest discover -s fable_checks`. To stop using the shadow, omit the manual command. There is no live switch.

## StatsHub bookmaker breakdown

From `scripts`, run the following against the completed forward comparison directory containing `quotes.csv.gz` and `report.json`. Choose a new output filename outside the repository.

```text
python -B -m fable_checks.statshub_book_audit REPLAY_DIRECTORY PRIVATE_OUTPUT.json
```

The audit checks totals against the saved report for StatsHub and each underlying bookmaker. It reads the stored before and after decisions, including held quotes. It runs offline and needs no new map or warehouse reads.

* `shots` covers shots prices only. `roster` includes every market for the books that offered shots anywhere in the replay. `all_books` adds the other StatsHub books listed under `extra_books`. Direct feeds are excluded.
* `all` includes every eligible quote. `accepted` keeps fixtures with a passing fixture check. A sheet can establish identity on an excluded fixture, where results are withheld. Individual market checks still apply within accepted fixtures.
* `quote_to_id` divides linked quotes by all quotes in that sample. `id_to_result` divides result-bearing quotes by linked quotes in the same stage. Zero results count and an empty denominator gives null. Compare absolute counts alongside rates when the linked population changes.
* `result_pairs` counts distinct fixture and map player ID pairs with a verified result across the selected books. An extra price or line for the same player does not add a new pair. Inspect `lost_ids`, `reassigned` and `lost_results` before considering a switch.

## OddsDirect Bet365 archive

For the separate OddsDirect replay, use `--oddsdirect-only` in place of `--props` and `--value`. Point `--archive` at a frozen private archive containing `prices/oddsdirect-bet365/captures/`. Copy the warehouse and alias inputs first.

The baseline applies the exact verified-sheet name rule to these stored quotes. The proposed pass uses the same scoped player-ID rules as the forward audit. Both passes use the same price universe and outcome checks. For a match with a confirmed sheet and a shots-total mismatch, report proposed identity coverage separately from the accepted fixtures. All results from the excluded match stay out of the result join.

The adapter takes full-match shots, shots on target, fouls committed, fouls won and tackles. This archive represents `N+` as an integer threshold on a player selection. Convert it to `over N−0.5`. Filter suspended and unrecognised contracts. The capture timestamp is when the collector read the price. The vendor selection ID identifies a price selection and does not identify a player. The ledger retains unresolved quotes for coverage.

```text
python -B -m fable_checks.price_identity_shadow --oddsdirect-only --archive ARCHIVE --warehouse SNAPSHOT.sqlite3 --golden GOLDEN_ALIAS_INPUTS --first 2026-12-08 --last 2026-12-11 --out NEW_PRIVATE_DIRECTORY
```
