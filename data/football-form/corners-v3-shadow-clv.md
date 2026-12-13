# Corners CLV Monitor: `corners_v3`

Generated: 2026-12-13T00:18:20Z
Picks input: `data/football-form/corners-v3-shadow-signals.csv`
Pinnacle input: `data/corners-ou/pinnacle-corners-odds.csv`

## Summary

- Picks: 346
- Active published picks: 346
- Settled: 344
- Open/pending: 2
- Settled PnL: -59.61u
- Picks with close: 165
- True-close coverage (<=120m): 88/345 (25.5%)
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
| Under | 266 | 264 | 2 | 103-161-0 | -38.67u | -14.65% | +1.58% (n=133) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 50 | 50 | 0 | 18-32-0 | -9.43u | -18.86% | +0.61% (n=24) |
| epl | 69 | 69 | 0 | 22-47-0 | -17.58u | -25.48% | +1.10% (n=24) |
| la-liga | 80 | 79 | 1 | 27-52-0 | -13.86u | -17.54% | +2.32% (n=34) |
| ligue-1 | 70 | 69 | 1 | 33-36-0 | -1.22u | -1.77% | +2.10% (n=47) |
| serie-a | 77 | 77 | 0 | 25-52-0 | -17.52u | -22.76% | +0.38% (n=35) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / epl | 17 | 17 | 0 | 1-16-0 | -15.02u | -88.35% | -1.28% (n=3) |
| Over / la-liga | 15 | 15 | 0 | 3-12-0 | -3.00u | -20.00% | +2.76% (n=6) |
| Over / ligue-1 | 5 | 5 | 0 | 2-3-0 | -1.34u | -26.82% | +0.18% (n=2) |
| Over / serie-a | 43 | 43 | 0 | 16-27-0 | -1.59u | -3.69% | +0.45% (n=20) |
| Under / bundesliga | 50 | 50 | 0 | 18-32-0 | -9.43u | -18.86% | +0.61% (n=24) |
| Under / epl | 52 | 52 | 0 | 21-31-0 | -2.56u | -4.92% | +1.44% (n=21) |
| Under / la-liga | 65 | 64 | 1 | 24-40-0 | -10.86u | -16.97% | +2.22% (n=28) |
| Under / ligue-1 | 65 | 64 | 1 | 31-33-0 | +0.12u | +0.18% | +2.19% (n=45) |
| Under / serie-a | 34 | 34 | 0 | 9-25-0 | -15.94u | -46.87% | +0.30% (n=15) |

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
