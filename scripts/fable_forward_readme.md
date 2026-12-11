# Fable forward research data

- Leagues include the Premier League, Serie A, La Liga, Bundesliga, Ligue 1 and Champions League.
- First joined capture was {{first_capture}}. The latest run verified {{identity_coverage}} of the requested StatsHub player-fixture identities.
- **forward.sqlite3** is the append-only source of truth. The observations table keeps each distinct joined book quote and separate Theo observation. Use the research_observations view for prices and validated Theo records; earlier Theo rows remain in the audit ledger.
- **quotes.csv.gz** has one row per book quote, including T−50 and T−10 capture labels, actual capture time, kickoff, starter flag, position and verified outcomes. It is regenerated from the ledger so a late arriving Theo file can enrich the read view.
- **source** distinguishes `statshub` and `moviodds_bet365`. Both use `book=Bet365` for Bet365 prices. MoviOdds rows retain the provider's `price_ts`, use the `archive-update` capture label, and map `N+` to over `N−0.5`. The original StatsHub T−50 series is available with `source=statshub`.
- **bet365_t50_captured_at** and **theo_t50_captured_at** give the actual read times. **t50_status=eligible** requires the price row and the Bet365 and per-fixture Theo reads to be labelled T−50 and within T−60 to T−40. The **theo_descriptive_*** fields retain earlier daily swept fair odds.
- **starts_history** is JSON with fixture date, kickoff, minutes, stat value, started flag and evidence availability. It covers all verified native competitions held. Count only starts for the bet rule. Prior matches must kick off at least three hours before the quote and their native evidence must already have been recorded.
- **report.json** and **report-YYYY-MM-DD.json** give coverage, excluded fixtures, and counts by book and market.
- **bet365_source_agreement** gives the fraction of comparable StatsHub Bet365 reads whose nearest MoviOdds quote agrees to two decimal places. It requires the same verified fixture, player, market, line and side, and the same kickoff window, with at most five minutes between reads. T−50 means T−60 to T−40 inclusive. T−10 means T−20 up to kickoff. The report includes the earlier and intervening windows, unpaired reads and a null rate when there are no pairs.

**Bet365 late lineup change.** A standard player-shots selection is void when the quoted player drops out of the starting XI, even if they later come off the bench, subject to Bet365's rolling-substitution exception. A starter substituted early still has a valid standard bet on their own recorded shots. A ticket marked Sub On Play On may transfer to the replacement. The quote captures carry no ticket promotion flag. [Bet365 player-statistics rules](https://help.bet365.com/s/en/sportsrules/soccer/match-statistics) · [Sub On Play On terms](https://www.bet365.com/promos/en-global/home/sub-on-play-on)

Research data only.
