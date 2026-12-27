# Odds drop verdicts v1: registration

Written 23 Dec 2026 18:13 UK, before any test match kicked off. Paper only. No bets, no alerts, nothing public.
Code: `scripts/odds_drop_lab.py` (the report prints the commit it ran on). Protocol: il-margine-research-protocol.

## Question

After three or more of the six books shorten a selection (a consensus move), is there still a bet, and can the desk tell which ones?

## Idea and how it could be wrong

The move itself is not a bet: by the time three books have moved, the odds hold the news. The only bet left is a book that has not moved yet. So the signal is the best odds on offer against fair odds taken from the OTHER books at the same moment.

Likely failure: those odds are stale and gone before anyone can take them, or the slow book is slow because it takes small stakes. The feed has no stake limits, so the test takes the odds one minute after the move, not at the move, and reports how many were still there.

## What was already seen

One exploratory day (the 24 hours to 23 Dec 17:45 UK) and the stored record of moves since 21 Dec. The thresholds below came from that look, so those matches prove nothing. They are reported as "earlier matches, exploratory only".

## Data

- Odds changes, chart runs and fixtures from the private archive (one file per UK betting day from 23 Dec) joined with the collector's working store. Final scores from the collector's stored results. No new provider calls.
- A book's odds stand for 420 seconds after their last receipt. A closing quote must have been received within 15 minutes of kick-off.
- Consensus moves are rebuilt with the collector's own rule (three books, 2% each, 15 minutes), judged at the time first seen.

## Test matches

Every match kicking off from 24 Dec 2026 05:00 UK. Football is the test. Basketball is reported but not judged until it has enough matches.

## The fixed rule

Taken 60 seconds after the move is first seen, on the same line, with at least three books quoting every side:

- Fair odds: each other book's odds with the margin removed by the power method, then the median chance across those books. Power, not proportional, because proportional removal leaves outsiders looking too big. Chosen on that ground, not on returns.
- Minimum odds to take: fair odds times 1.01.
- Bet: best odds at least 1% above fair, odds 1.50 to 4.00, full-time market, two minutes or more to kick-off.
- Watch: best odds within 1% of fair, or a half-time market (no half-time scores, so close only).
- Skip: everything else.
- Grade A: a Bet where the best book's margin is under 6% and four or more books moved. Grade B: other Bets. C: Watch. D: Skip. The grade split came from the seen day, so A against B is a question, not a claim.
- Stake: 1 unit flat, paper.

## How it is judged

1. First, against the close: odds taken times the margin-free closing chance of the six books on the same line (power, median, two or more books), minus one. Mean over Bet verdicts.
2. Then results: flat-stake ROI at the odds taken. Quarter lines settle as two half stakes.
3. Ranges are 95%, drawing whole matches, because several moves in one match are not separate evidence.
4. Baseline on the same matches: following every move at the best of the six odds, one minute later.

## Decision

- One look when there are 150 Bet verdicts across 60 or more test matches. A final look at 400 or after 21 days, whichever is first.
- READY FOR REVIEW needs the whole range against the close above zero, a mean of +1% or more, and results not contradicting it. If the range still holds both zero and +1%: INCONCLUSIVE, keep paper. If the whole range is below +1%: REJECT this rule.
- ROI on results alone decides nothing at this size: at odds near 2.00 a 2% edge needs about 10,000 bets to show. Nothing is tuned on test returns. Splits (league, market, time to kick-off, fresh low or pullback, speed, first book) are descriptive and cannot rescue a failed rule.

## Not scored, and why it matters

- Moves with no chart for the line, or fewer than three books quoting: cannot be judged.
- Handicap and totals moves where the line itself moved on, so nobody quotes the old line at kick-off: no close on that line. These are often the strongest moves, so leaving them out probably understates the result against the close. The count is in every report.

## Tried so far

- v1 only. Any later change gets a new version and a new test period.

## Addendum: other books after a move

Written 23 Dec 2026 18:29 UK, before any odds from other books had been scored.

- Question: after a full-time consensus move on the six books, which UK, Italian, sharp and exchange books still offer odds above fair, and do those odds beat the close?
- Data: the saved book odds in the private copy (changes only, with the time the feed says the book changed them), joined to our matches on both team names and the kick-off, and only when exactly one match fits. Same line, same side. Half-time is left out.
- Measure: the book's odds at the move, 5 and 15 minutes later, against the six books' fair odds at that same moment (power, median of all six, three or more quoting). Above fair means 1% or more. Those odds are then judged against the six books' close and on results, flat 1 unit, ranges drawing whole matches.
- Limits: the feed cannot say when a book took a line down, and may itself be late, so "still above fair" can be late reporting, not a slow book. Only a live look at the book can settle that. Exchange odds are before commission. Odds more than 25% from fair are treated as a mismatched line and left out, with the count shown.
- Nothing was tuned on these odds, so matches before 24 Dec are a first look, not a seen set. The same decision rule applies per book group: one look at 150 above-fair odds across 60 matches.
- Pinnacle's stake limit: none of the feeds held carries one, so it cannot be tested.

### Correction to the addendum, 23 Dec 2026 18:32 UK

The first run of this measure failed its own control: the sharp books looked far above fair a third of the time, which cannot be true. Cause: the saved odds hold changes only, so a line a book had taken down, or an alternative line, kept standing at its old odds. That run is void and proves nothing either way.

Changed before reading any result as evidence:
- A book's odds count only if the line is provably on offer: the book changed it in the half hour before, or changes it again before kick-off. The second part looks ahead, so this is a measure of the past, not yet a live rule.
- For handicap and totals, only the book's main line counts (both sides live and nearest to each other).
- Two checks are printed with every report: SBO's odds in this feed against SBO's odds on the desk, and the sharp books as the control row. If the control shows a gain, no row is trusted.

### Second source for the addendum, 23 Dec 2026 18:51 UK

Written before any of it was scored. The first book feed failed its control and covers few matches, so the same measure is also run on the paid feed's timed odds history (approved by Simone 23 Dec 18:46 UK).

- That history is free to read, stamps every change to the second and marks suspended odds itself, so its standing odds are taken as they are, with no look-ahead. Only the book's main handicap and totals line counts, as before.
- The only metered reads are one fixture list per finished day, kept for good and never asked twice. No live odds calls.
- The books are whichever of the plan's books answer. Same controls: SBO against SBO on the desk when it answers, and the sharp books as the control row.
- Some records carry a stake limit. The report counts them per book, to see if Pinnacle's limit can be tested as a sign of real volume. Nothing is built on it yet.

## Rule v2, registered 23 Dec 2026 21:58 UK

Written before any test match kicked off (the first is from 24 Dec 2026 05:00 UK).

**Why.** v1 let a book's odds stand for 420 seconds after their last receipt. A book that had already left a line, most often a handicap line it had just moved off, kept counting as the best odds. A replay on the live desk of the last 24 hours of seen matches found 18 v1 Bets, and in 6 the best book was no longer on that line at the judged moment. All 6 were full-time Asian handicap. So v1 can call Bet on odds nobody can take. The flaw was found on seen matches and fixed on the ground of what can be taken, not on returns.

**The one change.** A book counts on a line only if it was received on that line at the match's latest known scan at or before the judged moment. The latest known scan is the latest receipt of any book on any line of that match. This applies to the best book, to the other books that make the fair odds, and to the books that make the close. The 420 seconds stay as an outer limit.

**Everything else is v1.** Taken 60 seconds after the move is first seen, power method, three or more books, the same Bet, Watch and Skip limits, the same grades, the same measure, ranges and decision points.

**Which rule decides.** v2 is the registered test from 24 Dec 05:00 UK. v1 keeps running beside it for comparison only and decides nothing. Every report shows both, and counts the v1 Bets whose best book had already left the line.

**Limit.** The lab knows a scan only where some line of the match started or ended a run of odds, so "latest known scan" can be slightly older than the true one. The desk reads the same kind of file, so for past moments it knows no more scans than the lab; only its latest scan is exact (corrected 23 Dec 23:02 UK after the desk port). The lab stays the judge.

## Tried so far (updated)

- v1: 23 Dec 18:13 UK. Kept for comparison.
- v2: this section. The registered test.

## The paper record, added 23 Dec 2026 23:02 UK

Each lab run now saves every v2 Bet (taken one minute after its move) with the odds taken, the book, fair and minimum odds, the closing fair odds, the final score and the profit at 1 unit, plus totals by grade, sport, market and league. Test matches and earlier, already seen matches are kept apart. One copy goes to the private repository and one small sealed file to the desk's private bucket, so the desk can show it. A result is attached only after kick-off. Nothing about the rule or how it is judged changes.

## Private alerts, added 23 Dec 2026 23:24 UK

At Simone's request the collector now sends each paper Bet to the private ops chat, about a minute after the move, judged by rule v2 on the odds of the match's latest scan. The message is marked PAPER and changes nothing in the test: the lab still rebuilds and judges every Bet from the archive, and the paper record stays the lab's. An alert can differ slightly from the record, because the alert waits for the first real scan after the minute and the lab judges at exactly one minute.

## Turns, added 24 Dec 2026 10:22 UK

On 24 Dec two paper Bet alerts backed both teams of one test match 50 minutes apart (home win at 09:22 UK, away handicap at 10:12 UK). Each was right for its own minute under rule v2; the rule has no memory of the match. Rule v2 and its registered test are unchanged. What changed: the alert for a Bet against an earlier Bet on the other team now says PAPER TURN and names the earlier Bet; the paper record marks the two Bets as a pair ("turned" and "turn"); the lab report shows, for already-seen matches only, how moves did by whether they went against the last move, by whether a move the other way came in the last hour, and how above-fair moves did by size of the edge, book and time to kick-off. These tables are exploratory. Any rule change from them is a new rule, registered before use and run beside v2.

## Rule v3, registered 24 Dec 2026 10:30 UK

Approved by Simone on 24 Dec 2026 at 10:28 UK. Rule v2 and its registered test carry on unchanged; v3 is a second rule with its own test.

**The one change.** A Bet needs the best odds at least 2% above the fair odds from the other books (v2: 1%). Between 1% and 2% above is Watch. The minimum odds to take become 1.02 times fair. Everything else is rule v2: judged 60 seconds after the move, power method, at least three books on every side, only books still on the line at the match's latest scan, odds 1.50 to 4.00, full-time markets, at least two minutes to kick-off, the same grades.

**Why.** Fair odds built from three to five books are not accurate to 1%. On the matches already seen (football, 21 to 23 Dec, one minute after the move, odds 1.50 to 4.00), moves 1 to 2% above fair did -3.3% against the close (7 moves) and moves 2% or more above did +2.6% and +4.3% (10 and 4 moves, 11 with a close). That is 21 moves: a lead, not a result.

**What was already seen when this was written.** All matches up to 23 Dec, including the table above, which chose the 2% bar. On 24 Dec, two paper Bet alerts on one test match (one at +1.8%, one at +3.1%, on opposite teams) prompted the question; neither had a close or a result when the bar was chosen. No close or result of any match from 24 Dec was used.

**The v3 test.** Matches kicking off from 25 Dec 2026 05:00 UK. Matches before that are no part of it, whatever v3 says about them. Primary measure: the mean of v3 Bets against the margin-free close, with a 95% range drawing whole matches, the same as v2. ROI on results is secondary and nothing is tuned on it. Decision points as for v2: one look at 150 v3 Bets across 60 or more test matches, final at 400 Bets or 21 days, whichever comes first. With fewer Bets than v2, the first look comes later; if 21 days pass first the answer is "inconclusive, keep paper". Shown beside it, as description only: the v2 Bets that v3 calls Watch (1 to 2% above).

**What follows v3 from the next collector worker after this is merged.** The private Telegram alerts: a message is sent only for a v3 Bet, and "take X or better" is 1.02 times fair. The paper record keeps every v2 Bet, marks which of them v3 also calls, and adds a v3 line to the test totals.

**Not in v3, on purpose.** No block on matches that are swinging (moves with a move the other way in the last hour did -7.4% against the close, the rest -6.3%: no real difference). No rule about lineups or time to kick-off (not measured well enough). All six books stay as books to bet at: Simone bets at soft books after an alert, so the alert is a signal and the fair and minimum odds are what he uses.

## Rule v4, registered 26 Dec 2026 12:13 UK

Approved by Simone on 26 Dec 2026 at 12:09 UK. Rules v2 and v3 and their tests carry on unchanged; v4 is a different kind of rule with its own test. Football only.

**Why.** v1 to v3 wait for a move and call Bet when one book is still out of line with the others. They do not look at the rest of the day, treat every line as its own bet, and forget the match. Simone reported on 26 Dec that the alerts were not good: repeats on neighbouring lines, pullbacks, and moves that only win back an earlier drift. A study of all football moves from 23 Dec to 26 Dec 12:04 UK (243 matches, 152 played) agreed: after a v3 alert the market went further the same way in 50% of 26 cases, and 8 of 33 match signals were repeats.

**The match as two numbers.** Every book's main handicap and main total are turned into goals: how many the home side is better by, and how many are expected (independent Poisson goals, power method, median of the books). Over 2.5 and over 2.75 then count as the same money, and a move is still seen when the line itself changes.

**The rule.** An alert needs all of these, judged at each reading of the match from 1 to 10 minutes after a consensus move is first seen, using only what was known then:

1. A full-time consensus move (the collector's own rule) with 4 or more books, on a team or on over or under. Not the draw.
2. Between 100 and 5 minutes to kick-off.
3. The selection's fair chance is at a new best for the last 24 hours, over 1% better than where the day began.
4. No drift before it: the chance was never more than 1% worse than where the day began. At least one hour of history.
5. No earlier consensus move the other way in the last 24 hours: home against away, over against under.
6. The match's own number moved the same way by at least 0.03 goals. More goals expected shortens an outsider's win with no money on that team.
7. At least 3 books still on the line, fair odds from 1.50 to 4.00.

At most one alert per match on the teams and one on the goals. "Take" is 1.02 times fair.

**What was already seen when this was written.** Everything up to 26 Dec 12:04 UK, and it chose the rule. In that study new bests of the day went further in 65% of cases (100 alerts, +2.1% on average, range +0.3 to +4.1) and moves after a drift in 41% (134, -2.1%). In the last 100 minutes with 4 or more books it was 24 of 31. About a dozen versions were looked at, so these figures flatter the rule. Not shown by the data: that lineup time is better by itself. The window is Simone's judgement. Arab and Asian leagues were not worse than others on this measure, so no league is left out.

**The exact rule replayed on those same matches (added 26 Dec 2026 12:17 UK, lab-20261226-1214).** 36 alerts, about 10 a day, 34 with a close: went further +1.2% on average (range -1.1 to +3.6), 71% went further, 9% turned back by over 3%, ROI -5.2% of 32. v3 in the same last 100 minutes: 18 alerts, 15 with a close, +1.6% (-0.4 to +4.1), 73%, 13%. So v4 is not shown to be better than v3 inside that window. What it is known to change: no alerts hours before kick-off, where v3 did badly, no repeats on neighbouring lines, no alerts on both teams, and about twice as many alerts in the window. The rule was not changed after this replay.

**The v4 test.** Matches kicking off from 26 Dec 2026 15:00 UK. Primary measure: how much further the match went our way, the closing fair chance over the fair chance at the alert minus one, read from all lines, mean with a 95% range drawing whole matches. v4 passes only if the whole range is above zero and the mean is at least +1%. One look at 100 alerts across 60 or more matches, final at 300 alerts or 21 days, whichever comes first. If 21 days pass first the answer is "inconclusive, keep paper". Beside it, as description only: the share that went further, the share that turned back by over 3%, v3 on the same measure and window, and ROI at the best of the six odds. Nothing is tuned on any of them.

**What this cannot show.** Going further is not profit. Simone bets at soft books, and in the timed odds history bet365 was 1% or more above fair five minutes after a move in 14 of 353 cases. These six books send no stakes or limits, so real volume is not known.

**What follows v4 from the next collector worker after this is merged.** The football alerts in the private chat. Basketball alerts stay on v3. The desk and the paper record stay as they are until a later change.

## Which book knows the winner (registered 27 Dec 2026 11:34 UK)

Simone's question: does Macau hold lower odds on the side that ends up winning, apart from any move? All six books are scored the same way.

- An hour before kick-off, margins removed, count each side (home or away) a book rates at least 1 point higher than the median of at least three others.
- Extra wins: how often those sides won, less what the other books said. ROI: at the best odds of the other books.
- Counts matches from 27 Dec 13:00 UK. First reading at 400 sides of a book, the answer at 1,100. Ranges are 95% by match. With six books, one that looks good at the first reading is not proof.
- No rule, alert or stake uses it.
- A first look at the 293 matches before that shaped nothing here and settled nothing: every book's range includes zero.
