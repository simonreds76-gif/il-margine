# Corners CLV Monitor: `corners_v3`

Generated: 2026-12-08T10:23:27Z
Picks input: `data/football-form/corners-v3-shadow-signals.csv`
Pinnacle input: `data/corners-ou/pinnacle-corners-odds.csv`

## Summary

- Picks: 346
- Active published picks: 346
- Settled: 336
- Open/pending: 10
- Settled PnL: -58.04u
- Picks with close: 165
- True-close coverage (<=120m): 88/337 (26.1%)
- Average true-close CLV: +1.20% (n=88)
- Hard-guard blocked: 0
- Average published-to-close CLV: +1.43%
- Allowed-league config valid: yes
- Allowed leagues: `bundesliga, epl, la-liga, ligue-1, serie-a`
- Config error: `-`

## Active Side Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over | 80 | 80 | 0 | 22-58-0 | -20.95u | -26.18% | +0.71% (n=31) |
| Under | 266 | 256 | 10 | 100-156-0 | -37.10u | -14.49% | +1.58% (n=133) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 50 | 49 | 1 | 18-31-0 | -8.43u | -17.21% | +0.61% (n=24) |
| epl | 69 | 66 | 3 | 21-45-0 | -16.37u | -24.80% | +1.10% (n=24) |
| la-liga | 80 | 76 | 4 | 25-51-0 | -15.50u | -20.39% | +2.32% (n=34) |
| ligue-1 | 70 | 69 | 1 | 33-36-0 | -1.22u | -1.77% | +2.10% (n=47) |
| serie-a | 77 | 76 | 1 | 25-51-0 | -16.52u | -21.74% | +0.38% (n=35) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / epl | 17 | 17 | 0 | 1-16-0 | -15.02u | -88.35% | -1.28% (n=3) |
| Over / la-liga | 15 | 15 | 0 | 3-12-0 | -3.00u | -20.00% | +2.76% (n=6) |
| Over / ligue-1 | 5 | 5 | 0 | 2-3-0 | -1.34u | -26.82% | +0.18% (n=2) |
| Over / serie-a | 43 | 43 | 0 | 16-27-0 | -1.59u | -3.69% | +0.45% (n=20) |
| Under / bundesliga | 50 | 49 | 1 | 18-31-0 | -8.43u | -17.21% | +0.61% (n=24) |
| Under / epl | 52 | 49 | 3 | 20-29-0 | -1.35u | -2.75% | +1.44% (n=21) |
| Under / la-liga | 65 | 61 | 4 | 22-39-0 | -12.50u | -20.49% | +2.22% (n=28) |
| Under / ligue-1 | 65 | 64 | 1 | 31-33-0 | +0.12u | +0.18% | +2.19% (n=45) |
| Under / serie-a | 34 | 33 | 1 | 9-24-0 | -14.94u | -45.26% | +0.30% (n=15) |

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
