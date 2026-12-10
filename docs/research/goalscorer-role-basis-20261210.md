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
