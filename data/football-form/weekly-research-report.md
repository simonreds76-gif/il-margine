# Weekly Research Lane Report

- Generated: 2026-12-02T09:19:07Z
- Overall read: observe live sample

## Football Counts vNext

- Team Shots v4: count PASS; prospective AUTHORIZED_SHADOW; promotion BLOCKED.
- Team Shots v4 evidence: 63 signals, 60 settled, -11.18u, ROI -18.6%, true-close CLV +1.1%.
- Team Shots v4 input cohorts: Before 30 October 2026: 9 settled, -3.33u, ROI -37.0% | 30 October 2026 to input repair: 20 settled, -10.61u, ROI -53.0% | Prospective repaired inputs: 31 settled, +2.75u, ROI +8.9%. Promotion evidence: repaired inputs only.
- Team Shots v4 warm-up tracking (not bets): 14 signals, 14 settled / 0 pending, +0.32u, ROI +2.3%.
- Team Shots v4 latest scan: NO_EDGE_AFTER_UNLOCK; 58 rows / 11 fixtures scored; 0 fixtures passed edge but were warm-up blocked; blockers {'edge_below_3pct': 57, 'price_not_fresh_10m': 58, 'price_older_than_3h': 18}.
- Corners v3: count PASS; prospective AUTHORIZED_SHADOW; promotion BLOCKED.
- Corners v3 evidence: 274 signals, 254 settled, -29.57u, ROI -11.6%, true-close CLV +0.9%.
- Corners v3 warm-up tracking (not bets): 36 signals, 36 settled / 0 pending, -2.50u, ROI -7.0%.
- Corners v3 latest scan: NO_EDGE_AFTER_UNLOCK; 708 rows / 38 fixtures scored; 0 fixtures passed edge but were warm-up blocked; blockers {'edge_below_3pct': 645, 'price_not_fresh_10m': 708, 'price_older_than_3h': 332}.
- Corners v4 G0 research: FAIL; 6901/10889 enriched; latest holdout MAE delta -0.0074; real-market Brier delta +0.0090 on n=431; line gates 0/5 passed; failed 7.5, 8.5, 9.5, 10.5, 11.5, 12.5.
- Neither experiment changes live routing or stakes.
- API-Football count archive: 0 fixtures; latest -; last run 15/30 requests.
- Cross-provider agreement: 0/0 API fixtures matched; status no_overlap.
- Team Fouls: F1 COUNT_GATE_FAIL_MARKET_BLOCKED; F2 COUNT_GATE_FAIL_EXTERNAL_GATES_BLOCKED; M2 WAIT_OR_FAIL; market prices BLOCKED; signals disabled.
- Goalkeeper Saves v1: count PASS on 42,958 observations; discovery OVER_ONLY_GOALKEEPER_SAVE_PRICES_RETURNED (10 probe Over lines); latest capture CAPTURED (10 events selected / 91 rows / 10 with 1X2); prospective SIGNALS_COLLECTING with 92 priced lines, 0 eligible, 0 predicted-XI research rows, 134 signals and 113 settled; blockers {}; ROI +24.6%, CLV +4.5% n=38; promotion BLOCKED.
Calibrated Shots [ZERO-STAKE, retained prospective cohorts]: hypothetical ROI +8.3%, settled 46, pending 0 | COLLECTING | 270 paired fixtures | version paired-market-offset-20261113-input-v6
Opponent Shots [SHADOW]: forward 75W/84L, ROI -11.8%, pending 2 | COLLECTING_FIXED_POLICY | scan 2026-12-02T09:13:35Z
Opponent Shots + frozen strength [RESEARCH]: historical replay ROI unknown, n=? | prospective capture UNKNOWN | review weekly; historical bets are not forward evidence.
GK paper comparison | TRACKING | Keeper Watch: 1W/3L, -0.50u, ROI -25.0%, pending 0, review 3, overdue 3 | paired current: 19W/21L, +0.33u, ROI +1.6%, pending 0, review 10, overdue 10 | paired fixtures 183; review 100 | no automatic promotion
GK half adjustment · AWAITING_FIRST_VERIFIED_BOARD · 0/0 paired fixtures settled · Current 0W/0L, +0.00u on 0.0u, ROI pending, Brier —, log loss — | Half adjustment 0W/0L, +0.00u on 0.0u, ROI pending, Brier —, log loss —
- New provider fields remain diagnostic-only until source definitions and coverage are accepted.

## Team Shots V3 EMA20 Research

- Model: `canonical_form_v3_ema20_nb`
- Allowed leagues: Bundesliga, EPL, La Liga, Ligue 1, Serie A
- Blocked leagues: -
- Canonical-only fixtures: blocked
- Last-90 segment gate: 1140 rows, current MAE 3.7320, V3 MAE 3.6413, improvement +2.4%
- Live CLV sample: 82 published, 82 settled
- Avg published-to-close CLV: +0.3%
- P/L sample: +10.93u
- Action: continue

## Corners V0 Research Partial

- Model: `canonical_form_v0`
- Allowed leagues: -
- Blocked leagues: Bundesliga, EPL, La Liga, Ligue 1, Serie A
- Canonical-only fixtures: blocked
- Live CLV sample: 48 published, 48 settled
- Avg published-to-close CLV: +0.4%
- P/L sample: -1.12u
- Action: keep partial; Bundesliga/La Liga remain blocked

## Blocked Corners Diagnostic

- Bundesliga: current MAE 2.587, V0 MAE 2.6594, delta +0.0724
- EPL: current MAE 2.6609, V0 MAE 2.5618, delta -0.0991
- La Liga: current MAE 2.7026, V0 MAE 2.7749, delta +0.0723
- Ligue 1: current MAE 2.6322, V0 MAE 2.4323, delta -0.1999
- Serie A: current MAE 2.7384, V0 MAE 2.6993, delta -0.0390

## Goalscorer V2 Research Gate

- Public Fair Odds Lab remains on the incumbent model.
- Live/backtest parity: PASS | max drift +0.005%.
- Held-out calibration (n=63,545): raw -> beta Brier 0.08554 -> 0.08528 (delta -0.00026); log loss 0.30413 -> 0.29885 (delta -0.00528); ECE +2.02% -> +0.81% (delta -1.20%).
- Mean probability: raw +8.38% | beta +10.43% | actual +10.30%.
- Beta calibration: 4/4 fold wins | probability gate FAIL | market gate UNAVAILABLE.
- Real-price CLV coverage: 0/106 (0.0%) | true closes 0.
- Settled ledger: 101/106 settled, 25W/73L, -15.64u, ROI -15.5%.
- Extreme-gap quarantine: 0/0 settled, +0.00u at 1u evaluation stakes, ROI -.
- Extreme-gap by league: no rows registered yet.
- Evidence freshness: STALE (2026-11-22T16:39:44Z).
- Decision: KEEP_RESEARCH | blockers: fifth fold pending, probability gate fail, market ROI gate unavailable, no matched closing prices, no settled extreme-gap rows.

## Assist Value V1 Research Gate

- Lane: FROZEN_RESEARCH | decision KEEP_FROZEN_MARKET_EVIDENCE | reactivation ready NO.
- Historical gate: PASS on 44,739 test rows; calibrated Brier 0.05556.
- Settlement gate: FAIL | player-assist agreement 0.00%.
- Market gate: FAIL | 1305 matched player prices across 8 calendar days.
- Prospective ledger: 0/0 settled (target 100), +0.00u, ROI -.
- Evidence freshness: FRESH (2026-12-02T09:18:55Z).
- Automation budget: Friday-Sunday 07:10 UTC, August-May; <= 10 Odds-API calls/run and <= 30 calls/week; zero database reads/writes.
- No public output, staking, database writes or automatic promotion are authorised.

## Automation Budget

- Registry status: PASS; every scheduled GitHub workflow must be registered.
- Odds-API.io worst registered hour: 62 / 100 requests.
- Weekly reads with a fixed ceiling: 356. Additional variable reads: pinnradar-tennis.yml.
- Registered database write ceiling: 1841 per week.

## Tennis ML Gap-Guard Quiet Audit

- This is not a live picks lane. Official ML value remains blocked when the model/market favourite gap is too wide.
- Guard trigger: model/market favourite gap > 10.0pp and model edge >= 10.0%.
- All guarded ML candidates: n=1927 753W/1174L pnl=+71.00u ROI=+3.7% avg edge=60.2% avg gap=14.3pp
- Clay high-confidence guarded: n=311 127W/184L pnl=+68.68u ROI=+22.1% avg edge=53.0% avg gap=13.5pp
- Clay high-confidence market dogs: n=231 73W/158L pnl=+60.11u ROI=+26.0% avg edge=64.5% avg gap=13.5pp
- Etcheverry/Fils-type candidates: n=78 19W/59L pnl=+33.65u ROI=+43.1% avg edge=80.4% avg gap=12.7pp
- Closest band to Etcheverry/Fils: n=7 2W/5L pnl=+0.38u ROI=+5.4% avg edge=42.9% avg gap=13.3pp
- Recent Etcheverry/Fils-type sample (2024-2026): n=42 10W/32L pnl=+1.93u ROI=+4.6% avg edge=83.3% avg gap=12.7pp
- Action: interesting, but keep shadow-only until live sample exists

### Etcheverry/Fils-Type Year Split

- 2022: n=13 2W/11L pnl=-2.57u ROI=-19.8% avg edge=68.1% avg gap=13.9pp
- 2023: n=23 7W/16L pnl=+34.29u ROI=+149.1% avg edge=82.2% avg gap=12.1pp
- 2024: n=16 4W/12L pnl=+4.31u ROI=+26.9% avg edge=84.9% avg gap=12.1pp
- 2025: n=26 6W/20L pnl=-2.38u ROI=-9.2% avg edge=82.3% avg gap=13.0pp
- 2026: n=0

## Tennis Props v3 Prospective Evidence

- Snapshot: 2026-12-01T22:54:15Z
- ATP aces gate: PASS on Clay, Hard
- Holdout MAE improvement: +3.33%
- Prospective sample: 50 settled, 0 pending, 49 events
- P/L: -7.44u; ROI -14.88%
- CLV: +4.43% across 25 rows
- Sellability: BLOCKED - settled 50/300; events 49/100; CLV coverage 25/300; ROI -14.88%/+0.00%
- Scope remains ATP aces on verified Hard/Clay only; shadow-only until every real-price gate passes.

## Venue Ace Factor v1

- Status: PROSPECTIVE_SHADOW / NOT_SELLABLE
- Venue coverage: 70/210 eligible.
- Prospective evidence: 582/600 settled across 296/150 events; P/L -170.56u; ROI -29.3%; CLV -0.07% n=286.
- Shadow only. This block never changes routing, stakes or public recommendations.

## Tennis Aces/DF Prospective Decision

Tennis Aces/DF Weekly Decision Report
Generated UTC: 2026-12-01T23:01:15Z
Status: COLLECTING_EVIDENCE (never auto-promoted)

Sample: 282/316 settled; 3 pending (3 due, 0 future, 0 unknown); 31 void
Record: 134W/148L/0P
P/L: -14.24u | ROI: -5.0%
CLV: +1.88% mean; 30.2% positive; n=172
Calibration: Brier 0.248412; predicted 58.9%; actual 47.5%; gap 11.3pp; n=282
Feed: NO_ELIGIBLE_PROPS_FIXTURES; matched 0/0; two-way 0; over-only 0; public bettable 0

By market:
- aces: 80/90 settled, -2.63u, ROI -3.3%
- double_faults: 202/226 settled, -11.61u, ROI -5.8%

Blockers: settled sample 282/300; Slam coverage 1/2; CLV sample 172/300; one-sided price feed (0 two-way rows)
Promotion gate: Human review only after 300 settled lines across at least two Slams, non-negative ROI, mean CLV >= +1%, positive CLV >= 55%, at least 100 calibrated win/loss rows with Brier <= 0.25 and absolute calibration gap <= 5pp, plus approved price integrity and a healthy pipeline.

Service Breaks v1 [INTERNAL]: OUTCOME_PASS | player ATP/WTA PASS | match ATP/WTA PASS | real price evidence NO_CAPTURE_OR_LEDGER_EVIDENCE | prospective 0 | strict 0 rows/0 settled/+0.00u/ROI - | Bet365-only 0 rows/0 settled/+0.00u/ROI - | count calibration 0/0 settled | NOT SELLABLE

## Tennis Props Model vs Bet365

- Status: EVIDENCE_BUILDING
- Clean main lines: 81 observed, 74 settled, 4 pending.
- Count MAE: model 2.875; observed Bet365-implied mean 2.782.
- Brier: model 0.2350; Bet365 0.2308; delta -0.0042 (positive favours the model).
- No automatic parameter change; 100 settled clean lines triggers a registered challenger review, not promotion.

## Plain-English Read

- Team-shots V3 is not proven profitable live yet; it is the first broad research candidate that passed the backtest segment gates.
- Corners V0 is narrower and deliberately blocked in two leagues. That is a discipline feature, not a failure.
- Goalscorer V2 fixes live/backtest mechanics, but it is not a betting edge until captured prices validate it.
- Assist V1: count gate PASS; settlement gate FAIL. Remains frozen until all registered evidence gates pass.
- Tennis ML gap-guard remains a safety brake. The backtest is not stable enough to unblock those big market-disagreement ML dogs.
- Tennis props v3 remains prospective shadow evidence; historical accuracy alone does not authorise tips.
- The next real evidence is CLV and settled live sample. Until 50 settled picks, do not overreact to wins/losses.


Ace Compass v1 [PAPER ONLY]
14W/28L | -4.18u on 42u | ROI -9.95% | 0 pending, 3 void, 0 overdue.
Predicted ace total bias -12.4% across 142 player matches (negative = underprediction). Capture: NO_NEW_ELIGIBLE_QUOTES. Historical +10.79%/19 bets stays separate. Manual review milestone reached.
Ace Compass · all verified prices | 130 offers, 9 fixtures, 130 graded
Ace Compass v2 · corrected high lines 4W/4L, +3.04u/8u, ROI 38.0%, Brier 0.086, log loss 0.281; 0 pending, 122 passes, 0 void.
Ace Compass v1 · original 2W/5L, +0.73u/7u, ROI 10.4%, Brier 0.088, log loss 0.289; 0 pending, 123 passes, 0 void.
Control 5W/7L, +0.58u/12u, ROI 4.8%, Brier 0.085, log loss 0.284; 0 pending, 118 passes, 0 void.
Ace Compass · Bet365 10+ milestones | 66 offers, 9 fixtures, 66 graded
Ace Compass v2 · corrected high lines 1W/4L, +1.00u/5u, ROI 20.0%, Brier 0.081, log loss 0.264; 0 pending, 61 passes, 0 void.
Ace Compass v1 · original 1W/5L, +0.00u/6u, ROI 0.0%, Brier 0.082, log loss 0.265; 0 pending, 60 passes, 0 void.
Control 1W/7L, -2.00u/8u, ROI -25.0%, Brier 0.078, log loss 0.264; 0 pending, 58 passes, 0 void.

Indoor Scout | indoor Masters, including qualifying | PAPER ONLY
2W/3L | +1.55u on 5u | +31.00% ROI
0 pending (0 overdue), 0 void, 0 quarantined. 66 captured fixtures; Brier 0.2448, log loss 0.6861. Core Strict gates; optional overlays not simulated. 1u paper, zero real stake. Capture WAITING_FOR_FRESH_PRICED_FIXTURES at 2026-12-01T22:56:18.514968+00:00. 
Indoor Scout ATP250/500 | qualifying included | PAPER ONLY
0W/0L | +0.00u on 0u | ROI awaits settled selections
0 pending (0 overdue), 0 void, 0 quarantined. 12 captured fixtures; Brier 0.2340, log loss 0.6585 vs market 0.2484/0.6975. Core Strict gates; optional overlays not simulated. 1u paper, zero real stake. Capture WAITING_FOR_FRESH_PRICED_FIXTURES at 2026-12-01T22:55:59.033573+00:00. 

ELO REBUILD | retired 6 November; no new captures. Evidence retained; 8 existing fixtures pending exact settlement. Live unchanged.
PUBLISHED ELO | separate comparison paused with shared collector; dependency review still required.

Sisal 50/50 [PAPER ONLY; 1u hypothetical / 0 real stake]
9W/3L | +4.90u / 12u | ROI +40.83% | 0 pending, 0 void, 0 overdue; 0 retirement-determined bets.
38 frozen paired prices; 38 completed player contracts / 20 independent fixtures.
Ace-count bias +0.56 per player-match (negative = underprediction).
Model: Brier 0.2402; log loss 0.6734 on identical completed contracts.
Market: Brier 0.2518; log loss 0.6967 on identical completed contracts.
50/50: Brier 0.2404; log loss 0.6738 on identical completed contracts.
BO3: 12 settled, +4.90u, ROI +40.83%.
Capture: NO_NEW_ELIGIBLE_QUOTES. No individual alerts; live models unchanged. Historical replay excluded.
Event correction comparison: 21 identical forward contracts; 0 without earlier main-draw evidence.
Original 50/50: 5W/0L | +4.25u/5u | ROI +85.00% | 0 pending, 0 void, 0 overdue.
Event-adjusted 50/50: 4W/0L | +3.50u/4u | ROI +87.50% | 0 pending, 0 void, 0 overdue.
Comparison uses the same prices and fixed rules. Earlier full record remains separate; no new alerts or live changes.
Comparison exclusions: incomplete_event_evidence: 17
Ledger checkpoint: 380f4f67816c3f99
Manual evidence review milestone reached; no automatic promotion.

BREAK POINT C | 31 settled fixtures | 2W/1L | 3u paper | +0.76u | ROI +25.33% | 0 pending bets | LL C 0.6895 / market 0.6907. No alerts; completed-result research, bookmaker grading unverified.

ATP opponent return · 9 priced, 9 completed, 0 pending, 0 void. Paired service statistics on 9 fixtures.
Before adjustment · 3W/2L, 5u settled, -0.527u, ROI -10.54%, 4 no-bets. Match Brier 0.0849, log loss 0.3166, model favourites expected 74.9%, won 88.9% (9 matches). Service log loss 0.6283, Brier 0.2189, bias 0.28 pp.
With opponent adjustment · 3W/1L, 4u settled, +0.116u, ROI +2.90%, 5 no-bets. Match Brier 0.0785, log loss 0.2979, model favourites expected 76.1%, won 88.9% (9 matches). Service log loss 0.6275, Brier 0.2185, bias -3.21 pp.
Pinnacle no-vig · match Brier 0.0999, log loss 0.3694.

Outdoor hard Masters handicaps · 0 priced, 0 completed, 0 pending, 0 void. Latest forecast contains no outdoor hard Masters singles.
Current handicap pricing · 0W/0L/0 pushes, 0u settled, +0.00u, ROI pending. 0 pending bets, 0 no-bets. Calibration awaiting non-push results.
Neutral serving centre · 0W/0L/0 pushes, 0u settled, +0.00u, ROI pending. 0 pending bets, 0 no-bets. Calibration awaiting non-push results.
Winner-anchored venue control · 0W/0L/0 pushes, 0u settled, +0.00u, ROI pending. 0 pending bets, 0 no-bets. Calibration awaiting non-push results.

Match Shape | ATP BO3 incl. qualifying/indoor | PAPER ONLY | no alerts
55 fixtures / 110 contracts; 50 independently settled fixtures.
Total games Current: 1W/3L/0P; -2.15u/4u; -53.75% ROI; 0 pending (0 overdue), 2 excluded, 0 quarantined. Brier 0.2589, log loss 0.7110.
Total games Frozen T1: 3W/10L/0P; -7.52u/13u; -57.85% ROI; 0 pending (0 overdue), 3 excluded, 0 quarantined. Brier 0.2670, log loss 0.7278.
Handicaps Current: 11W/10L/0P; +4.86u/21u; +23.14% ROI; 0 pending (0 overdue), 0 excluded, 0 quarantined. Brier 0.2487, log loss 0.6905.
Handicaps Frozen T1: 10W/7L/0P; +3.86u/17u; +22.71% ROI; 0 pending (0 overdue), 3 excluded, 0 quarantined. Brier 0.2628, log loss 0.7191.
Capture NO_NEW_ELIGIBLE_CONTRACTS; 1u paper, zero real stake. Reviews at 50/100 settled fixtures. ML unchanged; raw/C0 controls in Monitor.

ATP J1 score correction | frozen forward comparison | zero real stake, no alerts
Started 2026-11-10; 7 fixtures / 14 contracts; 7 settled fixtures.
Market-anchored J1: 3W/3L/0P; -0.04u/6u; ROI -0.67%; 0 pending, 0 overdue. Brier 0.2213, log loss 0.6337 (7 fixtures).
Frozen J1 score correction: 2W/0L/0P; +2.00u/2u; ROI +100.00%; 0 pending, 0 overdue. Brier 0.2124, log loss 0.6163 (7 fixtures).
Current pricing reference copy: 0W/1L/0P; -1.00u/1u; ROI -100.00%; 0 pending, 0 overdue. Brier 0.2235, log loss 0.6380 (7 fixtures).
Capture: AWAITING_FRESH_QUOTES. Exploratory; no automatic promotion.
Original research INCONCLUSIVE; original A/B gates failed and remain unchanged. New prospective exploratory registration.

Team Shots strength correction | frozen forward comparison | zero real stake, no alerts
Started 2026-11-10; 0 fixtures / 0 contracts; 0 settled fixtures.
Opponent, paired cohort: 0W/0L/0P; +0.00u/0u; ROI pending; 0 pending, 0 overdue. calibration pending.
Opponent + frozen strength: 0W/0L/0P; +0.00u/0u; ROI pending; 0 pending, 0 overdue. calibration pending.
Capture: NO_NEW_ELIGIBLE_CONTRACTS. Exploratory; no automatic promotion.
Leakage-safe historical test did not establish improvement. Exploratory future test only; no historical rows counted as forward evidence.
Challenger qualifying Elo · paper | 114 forecast fixtures, 40 priced, 38 settled.
Indoor issued: 0W/0L, +0.00u/0u, ROI —, 0 open. Brier 0.2348, log loss 0.6601.
Indoor native: 0W/0L, +0.00u/0u, ROI —, 0 open. Brier 0.2277, log loss 0.6475.
Outdoor issued: 0W/1L, -1.00u/1u, ROI -100.0%, 0 open. Brier 0.1867, log loss 0.5591.
Outdoor native: 0W/1L, -1.00u/1u, ROI -100.0%, 0 open. Brier 0.1633, log loss 0.5086.
Most Aces fixed-reference comparison | >=2-book forward paper, no extra alerts
Direct baseline: 0W/7L | 7u | -7.00u | ROI -100.00% | pending 0, overdue 0
Direct fixed_reference: 0W/7L | 7u | -7.00u | ROI -100.00% | pending 0, overdue 0
12 paired fixtures; model Brier/LL 0.3173/0.5388, reference 0.2821/0.4911; unchanged probabilities. Added 0, removed 0; paired P/L difference +0.00u.
Secondary: difference per paired fixture 0.0000u; 0 changed, 1 editions. Descriptive only until at least 30 changed / 10 editions and precision review. Pending fixtures 0, overdue 0.
Count baseline: 3W/7L | 10u | +7.15u | ROI +71.50% | pending 0, overdue 0
Count fixed_reference: 3W/7L | 10u | +7.15u | ROI +71.50% | pending 0, overdue 0
13 paired fixtures; model Brier/LL 0.3460/0.5635, reference 0.3597/0.5907; unchanged probabilities. Added 0, removed 0; paired P/L difference +0.00u.
Primary: difference per paired fixture 0.0000u; 0 changed, 1 editions. Descriptive only until at least 30 changed / 10 editions and precision review. Pending fixtures 0, overdue 0.
Capture: CHECKED_NO_NEW_COMPARISONS; {}. Zero real stake; no promotion.
Bookmaker checks: Bet365: NO_VERIFIED_MARKETS; Sisal IT: NO_VERIFIED_MARKETS; Grosvenor: NO_VERIFIED_MARKETS
Most Aces single-book evidence | current gate, separate from paired comparison
Direct: 8 captured, 2 selected, 6 no-bets | 0W/2L | 2u | -2.00u | ROI -100.00% | pending bets 0, overdue 0.
8 settled fixtures, 1 editions; model Brier/LL 0.3268/0.5604, book 0.4021/0.6627. Pending outcomes 0; overdue 0. 6 also in paired view; never add totals. Books {'Bet365': 5, 'Grosvenor': 3}; coverage {'single_quote': 8}.
Count: 8 captured, 2 selected, 6 no-bets | 2W/0L | 2u | +6.80u | ROI +340.00% | pending bets 0, overdue 0.
8 settled fixtures, 1 editions; model Brier/LL 0.3129/0.5310, book 0.4021/0.6627. Pending outcomes 0; overdue 0. 6 also in paired view; never add totals. Books {'Bet365': 5, 'Grosvenor': 3}; coverage {'single_quote': 8}.
Capture: CHECKED_NO_NEW_OBSERVATIONS; {}. Gate comparison not applicable to single-book rows. Descriptive only; zero real stake, no alerts.

Most DF | PAPER OBSERVATION ONLY | 0W/10L | -10.00u on 10u | ROI -100.00% | 0 pending (0 overdue). 15/150 independent settled fixtures. Capture: NO_NEW_ELIGIBLE_QUOTES. No betting alerts; unvalidated independent-count benchmark.

Astra models FULL-BOARD PAPER, including lines blocked by normal signal filters; 1u per selected line | Astra Aces [oncourt-current-history-20261007-v1]: 147 settled fixtures; 0 unresolved quote records (0 older than 48h); baseline ROI -37.4% (79 selected lines), Astra ROI -38.9% (71 selected lines), Astra odds >=5.00: 2W/48L, -28.00u | Astra DF [oncourt-current-history-20261007-v1]: 160 settled fixtures; 10 unresolved quote records (10 older than 48h); baseline ROI -16.6% (184 selected lines), Astra ROI -23.2% (259 selected lines), Astra odds >=5.00: 7W/93L, -30.50u | Astra Aces [oncourt-current-history-20261030-v2]: 10 settled fixtures; 12 unresolved quote records (12 older than 48h); baseline ROI -54.2% (12 selected lines), Astra ROI -50.0% (11 selected lines), Astra odds >=5.00: 0W/5L, -5.00u | Astra DF [oncourt-current-history-20261030-v2]: 4 settled fixtures; 0 unresolved quote records (0 older than 48h); baseline ROI -64.0% (5 selected lines), Astra ROI -70.0% (6 selected lines), Astra odds >=5.00: 0W/1L, -1.00u | Astra Aces [oncourt-current-history-20261104-v3]: 23 settled fixtures; 0 unresolved quote records (0 older than 48h); baseline ROI -70.2% (26 selected lines), Astra ROI -70.2% (26 selected lines), Astra odds >=5.00: 0W/14L, -14.00u | Astra DF [oncourt-current-history-20261104-v3]: 23 settled fixtures; 0 unresolved quote records (0 older than 48h); baseline ROI -73.3% (51 selected lines), Astra ROI -67.4% (54 selected lines), Astra odds >=5.00: 0W/16L, -16.00u | data FRESH; multiple lines per match are correlated. Review floors: 200 fixtures, 8 weeks, 4 tournaments within each input version. Manual review before promotion.
Double faults · fresh paired odds | 0 offers, 0 settled matches, 0 pending offers. Last odds check 2026-12-01T22:50:29.957088+00:00.
Surface-weighted DF | 0W/0L, 0 pushes, 0 void, 0 pending, 0 passes | +0.00u / 0u, ROI — | Brier —, fixture log loss —.
Astra DF | 0W/0L, 0 pushes, 0 void, 0 pending, 0 passes | +0.00u / 0u, ROI — | Brier —, fixture log loss —.
DF control | 0W/0L, 0 pushes, 0 void, 0 pending, 0 passes | +0.00u / 0u, ROI — | Brier —, fixture log loss —.


Astra Volume PAPER ONLY: 2W/2L, ROI +18.40%, 0 pending (0 overdue). Paired fixtures settled 58; review at 50 and 100. Capture WAITING_FOR_FRESH_ELIGIBLE_FORECAST at 2026-12-01T22:45:32.632331+00:00. No verified closing-price coverage.
Hardcourt Scout | Challenger outdoor hard | PAPER ONLY
3W / 5L | ROI -0.75% | -0.06u on 8u
0 pending (0 overdue), 1 void, 0 quarantined. 1u hypothetical stakes; zero real stake. Review at 50 and 100 settled selections. Capture CAPTURED at 2026-12-01T22:41:15.887446+00:00. Report 2026-12-01T22:54:37.066266+00:00. Historical +22.65% replay excluded; closing prices unverified.
Fable correction alongside Scout | same forward cohort | PAPER ONLY
Scout baseline: 3W/4L, +0.94u/7u, ROI +13.43%; 0 pending, 0 void, 0 quarantined. Brier 0.2451; log loss 0.6848; predicted 51.3% / observed 54.1%.
Fable frozen: 2W/4L, -1.81u/6u, ROI -30.25%; 0 pending, 0 void, 0 quarantined. Brier 0.2605; log loss 0.7320; predicted 50.8% / observed 54.1%.
320 paired settled fixtures; 19 history fallbacks, 2 unavailable. Since 2026-10-29T19:45:47.701147+00:00. Capture CAPTURED. Same 50/100 fixture review; no automatic promotion.

MODEL REVIEW WATCHLIST
Calibrated Shots [ZERO-STAKE, retained prospective cohorts]: hypothetical ROI +8.3%, settled 46, pending 0 | COLLECTING | 270 paired fixtures | version paired-market-offset-20261113-input-v6
Input cohorts | pre-30 Oct: 24 settled, ROI +14.3%; xG gap: 10 settled, ROI -23.5%; repaired: 12 settled, ROI +22.6%. Review uses repaired inputs only.
EMA20 v3 / v4 / Opponent paired comparison [RESEARCH]: historical replay ROI unknown, n=? | prospective capture DAILY_EXISTING_FOOTBALL_COUNTS_WORKFLOW | review weekly; historical bets are not forward evidence.
Astra Volume [RESEARCH]: historical replay ROI +7.25%, n=69 | prospective capture CONNECTED_FIRST_CAPTURE_VERIFIED | review weekly; historical bets are not forward evidence.
Opponent Shots [SHADOW]: forward 75W/84L, ROI -11.8%, pending 2 | COLLECTING_FIXED_POLICY | scan 2026-12-02T09:13:35Z
Input cohorts | pre-30 Oct: 98 settled, ROI -13.6%; xG gap: 26 settled, ROI -20.8%; repaired: 35 settled, ROI +0.3%. Review uses repaired inputs only.
Astrissimo [PAPER ONLY]: -100.00% ROI; capture WAITING_FOR_FRESH_ELIGIBLE_FORECAST
Unnamed candidate [RESEARCH]: historical replay ROI unknown, n=? | prospective capture UNKNOWN | review weekly; historical bets are not forward evidence.
ATP J1 score correction [RESEARCH]: historical replay ROI unknown, n=? | prospective capture UNKNOWN | review weekly; historical bets are not forward evidence.
Opponent Shots + frozen strength [RESEARCH]: historical replay ROI unknown, n=? | prospective capture UNKNOWN | review weekly; historical bets are not forward evidence.