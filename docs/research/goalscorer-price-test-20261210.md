# Goalscorer board model against Paddy Power closing prices: second run on the larger archive

Registered 10 December 2026, 12:38 GMT, before any price in the new files was joined to a model price.

## What is reused, unchanged
The registered test in `scripts/goalscorer_v3_price_test.py` (main branch), first run 7 December 2026:
engine `goalscorer_v3.BOARD_VERSION`, walk-forward (each price uses only matches dated before it, so every model
price is made before kick-off), team goals from football-data Bet365 pre-match prices, the join of Paddy Power
"Anytime Goalscorer" labels to starters, the live rule `would_bet`, flat one unit stakes, bootstrap over fixtures.
Only starters are scored, so a non-starter is void. A market updated after kick-off is dropped.

These are reconstructed model prices on the real starting eleven, not prices the site issued.

## What is new
The private archive now holds more: EPL and Serie A from December 2025, La Liga from February 2026. On 7 December
the test joined 296 fixtures (EPL 225, Serie A 71) from March 2026 on, and those results have been seen:
model log loss 0.29261 against 0.29283 for the bookmaker with margin removed; live rule 33 bets, ROI +0.2%,
interval -56% to +63%.

Windows, kept apart:
- **A, seen before:** March 2026 on, the registered window, rerun as a parity check and now with more fixtures.
- **B, prices never joined before:** 1 December 2025 to 28 February 2026. The model has only August to November
  2025 behind it at the start of this window, so it is weaker here than it is live today.

## Measures
- Primary (probability): mean log loss, model minus bookmaker with margin removed (one power fitted on all joined
  rows, as registered), with a 95% interval from 2,000 bootstrap draws over fixtures. Reported for B, for A, and for all.
- Economic: the live rule's bets, wins, profit, ROI and interval; and every row where the model makes the price
  above fair by 8% or more, at any price. Flat one unit, Paddy Power closing price, no commission.
- Slices, descriptive only: by league, and by closing price band (up to 3.00, 3.01 to 5.00, 5.01 to 10.00,
  10.01 to 20.00, over 20). A slice cannot rescue a failed whole.

## Precision, checked before scoring
On 7 December the live rule made 33 bets in 296 fixtures. Even three times the fixtures gives about 100 bets, and
at a mean price near 4.4 that puts roughly 35 points either side of the ROI. So the live rule's ROI is expected to
be inconclusive whatever it shows. The probability measure on thousands of rows is the one that can say something.

## Decision rule
- Model log loss better than the bookmaker's with the interval excluding zero, in B and in all: evidence the model
  adds something to Paddy Power's closing price. READY FOR REVIEW of a paper tracker, nothing more.
- Interval includes zero: INCONCLUSIVE, NO CHANGE. The board stays public research with no profit claim.
- Model worse with the interval excluding zero: the +EV labels on the board against Paddy Power should not be
  read as value, and that goes to Simone as a finding.
- Nothing is tuned on these results.

## Limits known before scoring
- One bookmaker, closing prices only: no opening prices, no best price across bookmakers.
- No Bundesliga or Ligue 1 scorer prices before December 2026.
- The model was built on these seasons' results, so no window is a clean holdout for the model itself.

## Result (scored 10 December 2026, after registration)
Run: `scripts/research/goalscorer-checks-20261210/scorer_price_test_second_run.py`, registered script from main at
582f4ed0, archive at 98409fe1, match data from golden at f728c4ce. Totals only.

Coverage: 957 fixtures joined (EPL 322, Serie A 345, La Liga 290), 18,606 starter prices, 1,906 scorers. 3 events
unmatched. No market was updated after kick-off. The wider join left the registered window's pairs unchanged.
The archive has been filled in since 7 December, so window A now has 754 fixtures against 296 then.

### Probability: model against Paddy Power's closing price with margin removed
| Window | Fixtures | Rows | Model log loss | Bookmaker log loss | Model minus bookmaker (95% interval) |
|---|---:|---:|---:|---:|---|
| B, new: Dec 2025 to Feb 2026 | 203 | 3,964 | 0.29230 | 0.29141 | +0.00089 (-0.00293 to +0.00480) |
| A, seen: Mar 2026 on | 754 | 14,642 | 0.29068 | 0.29082 | -0.00014 (-0.00208 to +0.00170) |
| All | 957 | 18,606 | 0.29102 | 0.29094 | +0.00008 (-0.00166 to +0.00185) |

Negative favours the model. Every interval includes zero.

### Money, flat one unit at the closing price
| Window | Live rule: bets, wins (model expected) | Live rule ROI (95% interval) | Value of 8% or more at any price: bets, wins (expected) | ROI (95% interval) |
|---|---|---|---|---|
| B, new | 33, 16 (8.7) | +133.9% (+45.6% to +228.3%) | 152, 21 (17.4) | -9.4% (-45.9% to +30.8%) |
| A, seen | 126, 25 (35.6) | -15.8% (-44.6% to +15.2%) | 554, 45 (72.4) | -35.9% (-58.1% to -10.3%) |
| All | 159, 41 (44.3) | +15.3% (-17.0% to +46.5%) | 706, 66 (89.8) | -30.2% (-49.6% to -8.5%) |

Backing every joined price loses 42.0% (-45.3% to -38.8%): that is Paddy Power's margin at the close.

### By league (all windows, descriptive)
| League | Fixtures | Log loss, model minus bookmaker | Live rule: bets, wins | Live rule ROI | Value 8%+: bets, wins | Value ROI |
|---|---:|---|---|---|---|---|
| EPL | 322 | +0.00034 (-0.00252 to +0.00322) | 34, 12 | +49.0% (-16.7% to +122.4%) | 154, 15 | -50.2% (-75.2% to -19.9%) |
| La Liga | 290 | -0.00115 (-0.00459 to +0.00230) | 70, 19 | +10.6% (-32.1% to +56.8%) | 250, 33 | -8.2% (-42.9% to +27.7%) |
| Serie A | 345 | +0.00084 (-0.00200 to +0.00363) | 55, 10 | +0.4% (-50.9% to +63.9%) | 302, 18 | -38.2% (-70.2% to -1.2%) |

### By closing price band (all windows, descriptive)
| Paddy Power price | Rows | Scorers (model expected) | Log loss, model minus bookmaker | Value 8%+: bets, wins (expected) | Value ROI |
|---|---:|---|---|---|---|
| up to 3.00 | 1,853 | 573 (555.7) | -0.00393 (-0.01154 to +0.00383) | 17, 6 (7.7) | -6.7% (-68.9% to +56.9%) |
| 3.01 to 5.00 | 4,165 | 698 (672.7) | -0.00206 (-0.00701 to +0.00301) | 88, 26 (25.3) | +23.2% (-17.4% to +62.5%) |
| 5.01 to 10.00 | 5,416 | 422 (400.5) | +0.00085 (-0.00218 to +0.00392) | 161, 23 (28.1) | +9.0% (-33.1% to +53.1%) |
| 10.01 to 20.00 | 5,230 | 163 (228.7) | +0.00250 (+0.00021 to +0.00460) | 180, 9 (16.2) | -27.2% (-70.9% to +22.8%) |
| over 20 | 1,942 | 50 (59.1) | -0.00021 (-0.00496 to +0.00442) | 260, 2 (12.5) | -76.2% (-100% to -39.8%) |

Pooled: value flags at prices up to 10.00 made 266 bets, 55 wins (61.1 expected), +12.7%. At prices over 10.00:
440 bets, 11 wins (28.7 expected), -56.1%.

## Decision
**INCONCLUSIVE: NO CHANGE to the model.** On probability the model and Paddy Power's closing price are level in
both windows. The live rule's ROI is +15% with an interval from -17% to +46%: not evidence of an edge. Window B's
+134% is 33 bets and the seen window A says the opposite; neither is a result on its own.

**Finding for Simone:** the model's value flags at prices over 10.00 lose clearly against Paddy Power's close, and
value of 8% or more at any price is negative with the interval below zero. Where Paddy Power prices a starter at
10 to 20, he scores far less often than the model says (163 against 228.7). A value gap shown on the board at those
prices should not be read as value. Whether the board should stop showing a gap above 10.00 is his call; nothing
was changed here.

## Largest gap left
Closing prices from one bookmaker only. The question that matters for betting, the best early price across
bookmakers, cannot be answered from this archive.
