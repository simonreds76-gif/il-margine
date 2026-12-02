# Corners CLV Monitor: `corners_v3`

Generated: 2026-12-02T05:53:48Z
Picks input: `data/football-form/corners-v3-shadow-signals.csv`
Pinnacle input: `data/corners-ou/pinnacle-corners-odds.csv`

## Summary

- Picks: 311
- Active published picks: 311
- Settled: 291
- Open/pending: 20
- Settled PnL: -31.28u
- Picks with close: 165
- True-close coverage (<=120m): 88/293 (30.0%)
- Average true-close CLV: +1.20% (n=88)
- Hard-guard blocked: 0
- Average published-to-close CLV: +1.43%
- Allowed-league config valid: yes
- Allowed leagues: `bundesliga, epl, la-liga, ligue-1, serie-a`
- Config error: `-`

## Active Side Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over | 68 | 64 | 4 | 19-45-0 | -12.38u | -19.34% | +0.71% (n=31) |
| Under | 243 | 227 | 16 | 95-132-0 | -18.90u | -8.32% | +1.58% (n=133) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 45 | 44 | 1 | 17-27-0 | -5.34u | -12.14% | +0.61% (n=24) |
| epl | 59 | 50 | 9 | 19-31-0 | -6.05u | -12.10% | +1.10% (n=24) |
| la-liga | 70 | 65 | 5 | 23-42-0 | -9.46u | -14.55% | +2.32% (n=34) |
| ligue-1 | 66 | 65 | 1 | 32-33-0 | +0.94u | +1.45% | +2.10% (n=47) |
| serie-a | 71 | 67 | 4 | 23-44-0 | -11.37u | -16.97% | +0.38% (n=35) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / epl | 12 | 10 | 2 | 1-9-0 | -8.02u | -80.20% | -1.28% (n=3) |
| Over / la-liga | 13 | 13 | 0 | 2-11-0 | -4.50u | -34.62% | +2.76% (n=6) |
| Over / ligue-1 | 4 | 4 | 0 | 1-3-0 | -2.17u | -54.35% | +0.18% (n=2) |
| Over / serie-a | 39 | 37 | 2 | 15-22-0 | +2.31u | +6.26% | +0.45% (n=20) |
| Under / bundesliga | 45 | 44 | 1 | 17-27-0 | -5.34u | -12.14% | +0.61% (n=24) |
| Under / epl | 47 | 40 | 7 | 18-22-0 | +1.97u | +4.93% | +1.44% (n=21) |
| Under / la-liga | 57 | 52 | 5 | 21-31-0 | -4.96u | -9.54% | +2.22% (n=28) |
| Under / ligue-1 | 62 | 61 | 1 | 31-30-0 | +3.12u | +5.11% | +2.19% (n=45) |
| Under / serie-a | 32 | 30 | 2 | 8-22-0 | -13.69u | -45.62% | +0.30% (n=15) |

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
