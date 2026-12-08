# Team-Shots CLV Monitor: `team_shots_v4`

Generated: 2026-12-08T10:23:22Z
Picks input: `data/football-form/team-shots-v4-shadow-signals.csv`
Odds input: `data/team-shots/team-shots-odds-history.csv`

## Summary

- Picks: 96
- Active published picks: 96
- Settled: 77
- Open/pending: 19
- Settled PnL: -13.86u
- Picks with close: 96
- True-close coverage (<=120m): 29/96 (30.2%)
- Average true-close CLV: +1.14% (n=29)
- Running mean bias (actual - model): +2.340 shots (n=77)
- Active side mix: Over 36 / Under 60
- Registered Over vig allocation: 85.6% (descriptive refits must not alter the lock)
- Hard-guard blocked: 0
- Average published-to-close CLV: +0.50%
- Allowed-league config valid: yes
- Allowed leagues: `bundesliga, epl, la-liga, ligue-1, serie-a`
- Config error: `-`

## Active Side Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over | 36 | 24 | 12 | 12-12-0 | +0.77u | +3.20% | +0.00% (n=24) |
| Under | 60 | 53 | 7 | 21-32-0 | -14.63u | -27.60% | +0.23% (n=53) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 7 | 5 | 2 | 3-2-0 | +0.64u | +12.84% | +0.23% (n=5) |
| epl | 22 | 17 | 5 | 7-10-0 | -3.05u | -17.92% | +0.07% (n=17) |
| la-liga | 29 | 26 | 3 | 9-17-0 | -8.76u | -33.71% | -0.15% (n=26) |
| ligue-1 | 13 | 10 | 3 | 5-5-0 | -0.19u | -1.90% | -0.39% (n=10) |
| serie-a | 25 | 19 | 6 | 9-10-0 | -2.50u | -13.17% | +0.94% (n=19) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / bundesliga | 5 | 3 | 2 | 1-2-0 | -1.10u | -36.67% | -1.64% (n=3) |
| Over / epl | 9 | 7 | 2 | 4-3-0 | +1.52u | +21.71% | -0.09% (n=7) |
| Over / la-liga | 6 | 5 | 1 | 2-3-0 | -0.60u | -12.00% | -1.08% (n=5) |
| Over / ligue-1 | 7 | 5 | 2 | 3-2-0 | +1.25u | +25.00% | +0.00% (n=5) |
| Over / serie-a | 9 | 4 | 5 | 2-2-0 | -0.30u | -7.58% | +2.76% (n=4) |
| Under / bundesliga | 2 | 2 | 0 | 2-0-0 | +1.74u | +87.10% | +3.03% (n=2) |
| Under / epl | 13 | 10 | 3 | 3-7-0 | -4.57u | -45.67% | +0.18% (n=10) |
| Under / la-liga | 23 | 21 | 2 | 7-14-0 | -8.16u | -38.88% | +0.07% (n=21) |
| Under / ligue-1 | 6 | 5 | 1 | 2-3-0 | -1.44u | -28.80% | -0.79% (n=5) |
| Under / serie-a | 16 | 15 | 1 | 7-8-0 | -2.20u | -14.66% | +0.46% (n=15) |

## Required Fields

- `current_model_would_have_priced` must be true while canonical-only evidence is blocked.
- `time_to_kickoff_hours` records publication timing so CLV can be interpreted by lead time.
- `published_to_close_clv` tracks the captured bookmaker price versus close.
- `close_lag_minutes` records how far the selected close snapshot was from kickoff; `true_close=true` requires <=120 minutes.
- `model_to_close_clv` tracks the model-implied probability versus close.
- `model_mean` preserves the frozen count expectation so weekly actual-minus-model bias is observable.
- Side mix is diagnostic: strong Over shading can make Under selections dominant by construction.
- `confidence_guard_applied=true` means the row must not be treated as a published pick.

## De-Promotion Rules

- Pause `team_shots_v4` if 30-day rolling CLV is below 0 with at least 50 settled picks.
- Pause `team_shots_v4` if rolling 90-day production Brier exceeds 1.05x the pre-promotion backtest Brier.
