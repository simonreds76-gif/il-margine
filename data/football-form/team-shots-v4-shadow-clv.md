# Team-Shots CLV Monitor: `team_shots_v4`

Generated: 2026-12-11T01:38:51Z
Picks input: `data/football-form/team-shots-v4-shadow-signals.csv`
Odds input: `data/team-shots/team-shots-odds-history.csv`

## Summary

- Picks: 96
- Active published picks: 96
- Settled: 96
- Open/pending: 0
- Settled PnL: -14.73u
- Picks with close: 96
- True-close coverage (<=120m): 29/96 (30.2%)
- Average true-close CLV: +1.14% (n=29)
- Running mean bias (actual - model): +1.433 shots (n=96)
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
| Over | 36 | 36 | 0 | 17-19-0 | -2.77u | -7.70% | +0.61% (n=36) |
| Under | 60 | 60 | 0 | 24-36-0 | -11.96u | -19.94% | +0.43% (n=60) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 7 | 7 | 0 | 5-2-0 | +2.20u | +31.46% | +0.16% (n=7) |
| epl | 22 | 22 | 0 | 8-14-0 | -4.55u | -20.67% | -0.14% (n=22) |
| la-liga | 29 | 29 | 0 | 11-18-0 | -8.43u | -29.07% | +0.75% (n=29) |
| ligue-1 | 13 | 13 | 0 | 6-7-0 | +1.14u | +8.79% | -0.23% (n=13) |
| serie-a | 25 | 25 | 0 | 11-14-0 | -5.10u | -20.41% | +1.24% (n=25) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / bundesliga | 5 | 5 | 0 | 3-2-0 | +0.46u | +9.20% | -0.99% (n=5) |
| Over / epl | 9 | 9 | 0 | 4-5-0 | -0.48u | -5.33% | -0.55% (n=9) |
| Over / la-liga | 6 | 6 | 0 | 3-3-0 | -0.10u | -1.67% | -1.12% (n=6) |
| Over / ligue-1 | 7 | 7 | 0 | 3-4-0 | -0.75u | -10.71% | +0.14% (n=7) |
| Over / serie-a | 9 | 9 | 0 | 4-5-0 | -1.90u | -21.14% | +4.18% (n=9) |
| Under / bundesliga | 2 | 2 | 0 | 2-0-0 | +1.74u | +87.10% | +3.03% (n=2) |
| Under / epl | 13 | 13 | 0 | 4-9-0 | -4.07u | -31.28% | +0.14% (n=13) |
| Under / la-liga | 23 | 23 | 0 | 8-15-0 | -8.33u | -36.22% | +1.23% (n=23) |
| Under / ligue-1 | 6 | 6 | 0 | 3-3-0 | +1.89u | +31.55% | -0.66% (n=6) |
| Under / serie-a | 16 | 16 | 0 | 7-9-0 | -3.20u | -19.99% | -0.41% (n=16) |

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
