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
