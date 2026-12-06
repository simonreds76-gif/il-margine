# Corners CLV Monitor: `corners_v3`

Generated: 2026-12-06T17:16:32Z
Picks input: `data/football-form/corners-v3-shadow-signals.csv`
Pinnacle input: `data/corners-ou/pinnacle-corners-odds.csv`

## Summary

- Picks: 345
- Active published picks: 345
- Settled: 299
- Open/pending: 46
- Settled PnL: -33.60u
- Picks with close: 165
- True-close coverage (<=120m): 88/331 (26.6%)
- Average true-close CLV: +1.20% (n=88)
- Hard-guard blocked: 0
- Average published-to-close CLV: +1.43%
- Allowed-league config valid: yes
- Allowed leagues: `bundesliga, epl, la-liga, ligue-1, serie-a`
- Config error: `-`

## Active Side Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over | 80 | 66 | 14 | 19-47-0 | -14.38u | -21.79% | +0.71% (n=31) |
| Under | 265 | 233 | 32 | 97-136-0 | -19.22u | -8.25% | +1.58% (n=133) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 50 | 44 | 6 | 17-27-0 | -5.34u | -12.14% | +0.61% (n=24) |
| epl | 69 | 56 | 13 | 21-35-0 | -6.37u | -11.37% | +1.10% (n=24) |
| la-liga | 79 | 67 | 12 | 23-44-0 | -11.46u | -17.10% | +2.32% (n=34) |
| ligue-1 | 70 | 65 | 5 | 32-33-0 | +0.94u | +1.45% | +2.10% (n=47) |
| serie-a | 77 | 67 | 10 | 23-44-0 | -11.37u | -16.97% | +0.38% (n=35) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / epl | 17 | 12 | 5 | 1-11-0 | -10.02u | -83.50% | -1.28% (n=3) |
| Over / la-liga | 15 | 13 | 2 | 2-11-0 | -4.50u | -34.62% | +2.76% (n=6) |
| Over / ligue-1 | 5 | 4 | 1 | 1-3-0 | -2.17u | -54.35% | +0.18% (n=2) |
| Over / serie-a | 43 | 37 | 6 | 15-22-0 | +2.31u | +6.26% | +0.45% (n=20) |
| Under / bundesliga | 50 | 44 | 6 | 17-27-0 | -5.34u | -12.14% | +0.61% (n=24) |
| Under / epl | 52 | 44 | 8 | 20-24-0 | +3.65u | +8.30% | +1.44% (n=21) |
| Under / la-liga | 64 | 54 | 10 | 21-33-0 | -6.96u | -12.89% | +2.22% (n=28) |
| Under / ligue-1 | 65 | 61 | 4 | 31-30-0 | +3.12u | +5.11% | +2.19% (n=45) |
| Under / serie-a | 34 | 30 | 4 | 8-22-0 | -13.69u | -45.62% | +0.30% (n=15) |

## Required Fields

- `current_model_would_have_priced` must be true for publication while canonical-only evidence is below threshold.
- `time_to_kickoff_hours` records publication timing so CLV can be interpreted by lead time.
- `published_to_close_clv` compares the original recorded bookmaker price with the Pinnacle close; the execution bookmaker and price are stored separately.
- `close_lag_minutes` records how far the selected close snapshot was from kickoff; `true_close=true` requires <=120 minutes.
- `model_to_close_clv` tracks the model-implied probability versus close.
- `confidence_guard_applied=true` means the row must not be treated as a published pick.

## De-Promotion Rules

- Pause `corners_v3` if 30-day rolling CLV is below 0 with at least 50 settled picks.
- Pause corners v0 if rolling 90-day production Brier exceeds 1.05x the pre-promotion backtest Brier.

## Re-Promotion Rules After A Pause

- Re-run the original full-window and last-90 Brier/log-loss gates.
- Document the specific cause of the pause: negative CLV drift or Brier calibration drift.
- Ship a documented data/model/scope change before re-enabling; do not simply re-enable because variance looks nicer.
- Wait at least 14 days after the pause before attempting re-promotion.
