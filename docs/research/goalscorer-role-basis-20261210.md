# Goalscorer board: which position to price a starter in when no team sheet is out

Registered 10 December 2026, 11:56 GMT, before any outcome was scored for this test.

## Why
The board prices most fixtures on an expected or projected eleven. With no PitchAPI team sheet, a starter is priced
in his "usual" position: the role he has started in most, older starts fading with a 120 day half-life
(`goalscorer_v3_board.usual_roles`). A player who has just moved role is then priced in his old one. Seen on the
live board of 10 Dec 11:26 GMT: Sessegnon (Fulham) started his last two league matches on the wing and is priced as
a full-back; Mayulu (PSG) started his last three as striker or attacking midfielder and is priced as a central
midfielder. Only their roles and bookmaker prices were looked at, not results.

## Test
- Baseline: role = usual role (current code, half-life 120 days).
- Candidate (one only): role = the role of the player's most recent league start before the match.
- Engine, weights and everything else: `goalscorer_v3.BOARD_VERSION`, unchanged. Team goals from the football-data
  pre-match Bet365 result and over/under 2.5 prices, as in the engine's own tests.
- Data: PitchAPI match data in `data/goalscorer/pitchapi`, top five leagues, 2025/26 and 2026/27 to 9 Dec 2026.
  Walk-forward: each price uses only matches dated before it.
- Scored population: outfield starters in 2026/27 with at least one earlier start in the data. A starter with no
  earlier start takes the same line default in both arms.
- Outcome: the starter scored at least one goal (penalties count, own goals do not).
- Reference arm (not a candidate): the role actually on the team sheet, which is what the board uses once it is out.

## Measures
- Primary: mean log loss, baseline minus candidate, on the rows where the two arms give a different role.
  Uncertainty: bootstrap over fixtures, 2,000 draws, seed 20261207.
- Secondary: how often each arm names the role the player then started in; expected against actual scorers and
  Brier score on the differing rows; log loss on all scored rows (team-mates' shares move a little too).
- Smallest difference worth acting on: any improvement whose 95% interval excludes zero on the primary measure.

## Decision rule
- READY FOR REVIEW (preview build only): candidate names the true role more often, and the primary interval
  excludes zero in its favour, and all-rows log loss is not worse.
- Otherwise NO CHANGE. No second candidate is tried on these outcomes.

## Limits known before scoring
- Not a clean holdout: the board model was built on these same seasons. This is one targeted correction, not a refit.
- No money test: the only saved scorer closing prices (Paddy Power, private archive) are not readable from this
  session, so ROI is not available here. Probability quality only.
- Exploratory until checked on matches played after today.

## Result (scored 10 December 2026, after registration)
Run: `scripts/research/goalscorer-checks-20261210/scorer_role_basis.py`.

- Scored rows: 12,640 outfield starters in 656 fixtures. The two arms give a different role on 1,861 rows (599 fixtures).
- Names the role the player then started in: usual 79.0%, last start 80.1%. On the differing rows: 39.4% against 46.4%.
- Differing rows (203 scorers):

| Arm | Expected scorers | Log loss | Brier |
|---|---:|---:|---:|
| Usual role (baseline) | 203.1 | 0.32275 | 0.09331 |
| Last start (candidate) | 205.1 | 0.32101 | 0.09260 |
| Team sheet role (reference) | 205.2 | 0.32071 | 0.09288 |

- Primary measure: log loss, usual minus last start, +0.00174, 95% interval -0.00597 to +0.00972. The interval includes zero.
- All scored rows: 0.30134 against 0.30114, difference +0.00020, interval -0.00098 to +0.00136.

**Decision: INCONCLUSIVE, NO CHANGE.** The candidate names the role a little more often and the point estimates lean
its way, but the primary interval crosses zero, so the registered rule is not met. Even the true team-sheet role
gains almost nothing on these rows, so the role basis is not where a pricing fault lies. No second candidate was tried.
