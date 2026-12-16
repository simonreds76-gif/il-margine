# Football Team Form Layer Report

Generated: 2026-12-16T09:56:04+00:00

## Outputs

- `data/football-form/team-match-base.csv`
- `data/football-form/team-rolling-form.csv`

## Summary

- Match rows: 22294
- Team-match rows: 44588
- Rolling-form rows: 44588
- Date range: 2014-08-08 to 2026-12-14
- Leagues: bundesliga, epl, la-liga, ligue-1, serie-a
- Team rows with xG: 40327 (90.4%)
- Team rows with market 1X2 strength: 44576 (100.0%)

## xG Overlay

```json
{
  "matched": 22294,
  "rows": 22294,
  "unmatched": 0,
  "with_xg": 20170
}
```

## League Coverage

| League | Team rows | Rows with xG | xG coverage |
| --- | ---: | ---: | ---: |
| bundesliga | 7578 | 6472 | 85.4% |
| epl | 9420 | 9150 | 97.1% |
| la-liga | 9444 | 7595 | 80.4% |
| ligue-1 | 8726 | 8220 | 94.2% |
| serie-a | 9420 | 8890 | 94.4% |

## Notes

- Rolling features are causal: each row uses only prior matches for that team.
- EMA20 fields are causal with decay 0.93; newest prior match receives weight 1.0.
- League-relative fields include all-prior and trailing-12-month causal baselines; both exclude the current matchday.
- Current-match raw stats are included for backtests; model training must avoid using current_* as predictors for pre-match bets.
- Venue-split rolling shots, SOT, and corners are included so live models do not have to rebuild those histories separately.
- Opponent strength is currently a bookmaker 1X2 proxy from previous matches, not an Elo system.
- Understat xG is overlaid where it matches the Football-Data fixture key; older historical rows remain shots/corners only.
