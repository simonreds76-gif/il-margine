# Team-Shots CLV Monitor: `team_shots_v4`

Generated: 2026-12-04T11:01:30Z
Picks input: `data/football-form/team-shots-v4-shadow-signals.csv`
Odds input: `data/team-shots/team-shots-odds-history.csv`

## Summary

- Picks: 78
- Active published picks: 78
- Settled: 74
- Open/pending: 4
- Settled PnL: -10.86u
- Picks with close: 78
- True-close coverage (<=120m): 21/77 (27.3%)
- Average true-close CLV: +0.52% (n=21)
- Running mean bias (actual - model): +2.396 shots (n=74)
- Active side mix: Over 24 / Under 54
- Registered Over vig allocation: 85.6% (descriptive refits must not alter the lock)
- Hard-guard blocked: 0
- Average published-to-close CLV: +0.16%
- Allowed-league config valid: yes
- Allowed leagues: `bundesliga, epl, la-liga, ligue-1, serie-a`
- Config error: `-`

## Active Side Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over | 24 | 22 | 2 | 12-10-0 | +2.77u | +12.58% | +0.00% (n=22) |
| Under | 54 | 52 | 2 | 21-31-0 | -13.63u | -26.21% | +0.24% (n=52) |

## Active League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| bundesliga | 5 | 5 | 0 | 3-2-0 | +0.64u | +12.84% | +0.23% (n=5) |
| epl | 17 | 15 | 2 | 7-8-0 | -1.05u | -6.98% | +0.08% (n=15) |
| la-liga | 27 | 25 | 2 | 9-16-0 | -7.76u | -31.06% | -0.16% (n=25) |
| ligue-1 | 10 | 10 | 0 | 5-5-0 | -0.19u | -1.90% | -0.39% (n=10) |
| serie-a | 19 | 19 | 0 | 9-10-0 | -2.50u | -13.17% | +0.94% (n=19) |

## Active Side x League Breakdown

| Segment | Active | Settled | Pending | W-L-P | PnL | ROI | Avg CLV |
|---|---:|---:|---:|---:|---:|---:|---:|
| Over / bundesliga | 3 | 3 | 0 | 1-2-0 | -1.10u | -36.67% | -1.64% (n=3) |
| Over / epl | 7 | 6 | 1 | 4-2-0 | +2.52u | +42.00% | -0.10% (n=6) |
| Over / la-liga | 5 | 4 | 1 | 2-2-0 | +0.40u | +10.00% | -1.35% (n=4) |
| Over / ligue-1 | 5 | 5 | 0 | 3-2-0 | +1.25u | +25.00% | +0.00% (n=5) |
| Over / serie-a | 4 | 4 | 0 | 2-2-0 | -0.30u | -7.58% | +2.76% (n=4) |
| Under / bundesliga | 2 | 2 | 0 | 2-0-0 | +1.74u | +87.10% | +3.03% (n=2) |
| Under / epl | 10 | 9 | 1 | 3-6-0 | -3.57u | -39.63% | +0.20% (n=9) |
| Under / la-liga | 22 | 21 | 1 | 7-14-0 | -8.16u | -38.88% | +0.07% (n=21) |
| Under / ligue-1 | 5 | 5 | 0 | 2-3-0 | -1.44u | -28.80% | -0.79% (n=5) |
| Under / serie-a | 15 | 15 | 0 | 7-8-0 | -2.20u | -14.66% | +0.46% (n=15) |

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
