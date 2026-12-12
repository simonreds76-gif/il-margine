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
