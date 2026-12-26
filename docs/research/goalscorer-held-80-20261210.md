# The 80 held goalscorer forecasts: what they were, why they were held, and what the current model gives

10 December 2026. Preview work only: no live price, issued pick or record was changed.

## What the 80 were
They are the 80 outfield starters of the four fixtures of Friday 4 December 2026 (Bologna v Roma, Deportivo Alavés v
Espanyol, Bayern v Paderborn, Toulouse v PSG), as priced by the **old** goalscorer model
(`daily_shrunk_rates_v2_20260909`). Source: the repo as it stood at commit 8b1fa59e2c, 4 Dec 17:27 GMT, the last run
before the kick-offs. The old model's picks were retired on 7 December and the board now runs on `goalscorer_v3`.

## Why each one was held (rebuilt from the saved files)
- **72: the old model's player history had stopped.** Its last match for these players was between 25 April and
  31 October 2026 (most on 23 to 31 October), while they had played 1 to 12 league matches since (median 3).
- **8: limited history** in the old model.

That is the same 72 and 8 the 9 December handoff recorded.

## What the current model gives for the same 80
Replay: `scripts/research/goalscorer-checks-20261210/scorer_replay_held80.py`. Same elevens, match data up to
3 December only, team goals from the football-data Bet365 pre-match prices, penalty lists as they stood that day.
Bookmaker odds are the best of Paddy Power and Grosvenor recorded at 17:25 GMT that day (Bet365 scorer prices were
not being collected then).

- New fair odds are longer for 63 players, shorter for 13, about the same for 4. The middle change is +33%.
- 6 of the 80 would still be held for limited history; 10 had no recorded bookmaker price.
- At the recorded best price, 21 looked above fair on the old model; 6 do on the current one.
- 56 of the 80 started (24 did not, so void). Among the 56: old model expected 8.1 scorers, current model 6.6,
  actual 6. Four fixtures is far too few to judge a model on; the calibration below is the evidence.

## Is the current pricing right? Checks on played matches
Walk-forward on PitchAPI match data, 2026/27 to 9 Dec (13,120 forecasts), team goals from football-data Bet365
prices (`scorer_calibration.py`, `scorer_checks.py`). The model was built on these seasons, so this is a health
check, not a fresh holdout.

| Check | Result |
|---|---|
| Stored live prices reproduced by the code | 880 of 880 identical |
| Scorers expected against actual, 2026/27 | 1,430 against 1,413 (1.2% over) |
| 2025/26 from November | 2,697 against 2,637 (2.3% over) |
| By role, 2026/27 | no role further than about 2 standard errors; centre-backs 136.5 against 117 |
| By fair odds band | every band within about 2 standard errors |
| Bench's share of goals | model leaves 17.2%, actual 17.0% |
| Starter minutes | expected 81.2, actual 80.3 |
| 1 to 449 minutes of history | 184.5 expected, 191 actual. With no history at all: 19.1 expected, 13 actual. Kept held: a new player is where a bookmaker knows more |
| Match data behind a club's last match, live board 10 Dec | 0 of 880 rows |

Verdict: **no change to the pricing model.** The faults named for the old model (stale appearances, bench share,
minutes) do not show in the current one. The role test is recorded in `goalscorer-role-basis-20261210.md`:
inconclusive, no change.

## The one fault found and fixed in this PR
A starter the line-up file names in a longer form than the match data ("Cristian Cásseres Jr." for
"Cristian Cásseres", "Enzo Tchato Mbiayi" for "Enzo Tchato") was not found in his own club's squad. He was priced as
a player with no history and held as limited. `find_player` now also takes a longer form of the same name inside
the player's own club, when it fits one club-mate only. A single name is never stretched.

Effect on the board of 10 Dec 11:25 GMT: 20 of 880 prices move. Cásseres 12.50 to 12.78 and no longer held;
Tchato Mbiayi 21.39 to 18.29 (now priced in his real position, still limited at 188 minutes); 18 team-mates move
by under 3%.

## Not tested
- No money test: the saved scorer closing prices are in the private archive, not readable from this session.
- The lighter prices for penalty takers named on our list with "medium" confidence (the model gives the first
  listed taker 90% of penalties) cannot be checked against history, because the lists are not dated back.

## The 80, player by player
"New fair" is the current model with this PR's fix. "On the day" is from the match data.

| Match | Player | Old fair | New fair | Best bookmaker odds | Why it was held | New model | On the day |
|---|---|---:|---:|---|---|---|---|
| Bologna v Roma | Juan Miranda | 21.30 | 49.02 | 17 Paddy Power | History stopped 31 Oct: 1 newer league match missing | below fair | did not start (void) |
| Bologna v Roma | Arthur Theate | 27.09 | 24.51 | 21 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | started |
| Bologna v Roma | Nicolò Casale | 13.74 | 27.72 | 31 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | above fair (+12%) | started |
| Bologna v Roma | Nadir Zortea | 17.23 | 25.47 | 15 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | started |
| Bologna v Roma | Mikel Amondarain | 9.22 | 19.34 | 11 Paddy Power | History stopped 31 Oct: 1 newer league match missing | limited history, still held | did not start (void) |
| Bologna v Roma | Lewis Ferguson | 8.70 | 21.98 | 10 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | started |
| Bologna v Roma | Tommaso Pobega | 6.43 | 14.00 | 9 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | started, scored |
| Bologna v Roma | Nicolò Cambiaghi | 6.56 | 11.76 | 5.5 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | started |
| Bologna v Roma | Roberto Piccoli | 3.33 | 5.40 | 4 Paddy Power | History stopped 17 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Bologna v Roma | Federico Bernardeschi | 4.00 | 6.20 | 5 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Bologna v Roma | Leonardo Balerdi | 7.86 | 12.41 | 11 Paddy Power | History stopped 24 Oct: 3 newer league matches missing | below fair | started |
| Bologna v Roma | Mario Hermoso | 12.42 | 15.03 | 11 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Bologna v Roma | Evan Ndicka | 12.87 | 16.38 | 11 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Bologna v Roma | Wesley | 16.69 | 15.35 | none recorded | History stopped 31 Oct: 3 newer league matches missing | no price to compare | started |
| Bologna v Roma | Niccolò Pisilli | 5.93 | 10.57 | 4 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Bologna v Roma | Bryan Cristante | 8.72 | 9.88 | 7 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | started |
| Bologna v Roma | Marten de Roon | 14.00 | 16.49 | 11 Paddy Power | History stopped 31 Oct: 1 newer league match missing | below fair | started |
| Bologna v Roma | Matías Soulé | 3.33 | 3.64 | 3.5 Paddy Power | History stopped 31 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Bologna v Roma | Santiago Castro | 2.81 | 3.02 | 2.63 Paddy Power | History stopped 31 Oct: 2 newer league matches missing | below fair | started |
| Bologna v Roma | Rodrigo Mora | 3.56 | 5.12 | none recorded | History stopped 31 Oct: 3 newer league matches missing | no price to compare | started |
| Deportivo Alavés v Espanyol | Ville Koski | 15.91 | 27.37 | 19 Paddy Power | History stopped 23 Oct: 4 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Nahuel Tenaglia | 17.47 | 24.55 | 12 Grosvenor | History stopped 23 Oct: 4 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Nicolás Valentini | 28.24 | 26.58 | 15 Paddy Power | History stopped 23 Oct: 2 newer league matches missing | below fair | did not start (void) |
| Deportivo Alavés v Espanyol | Abde Rebbach | 21.62 | 11.65 | 9 Paddy Power | History stopped 23 Oct: 4 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Ángel Pérez | 11.63 | 8.71 | 5.8 Grosvenor | History stopped 23 Oct: 4 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Pablo Ibáñez | 8.96 | 12.30 | 10 Paddy Power | History stopped 23 Oct: 4 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Antonio Blanco | 13.61 | 16.91 | 13 Paddy Power | History stopped 23 Oct: 3 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Denis Suárez | 10.23 | 20.06 | 10 Paddy Power | History stopped 23 Oct: 3 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Toni Martínez | 2.75 | 2.80 | 3 Paddy Power | History stopped 23 Oct: 4 newer league matches missing | above fair (+7%) | started, scored |
| Deportivo Alavés v Espanyol | Mariano Díaz | 3.58 | 4.30 | 3.6 Grosvenor | History stopped 23 Oct: 4 newer league matches missing | below fair | did not start (void) |
| Deportivo Alavés v Espanyol | Quilindschy Hartman | 35.90 | 57.51 | 34 Paddy Power | History stopped 24 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Deportivo Alavés v Espanyol | Leandro Cabrera | 17.43 | 24.93 | 15 Paddy Power | History stopped 30 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Deportivo Alavés v Espanyol | Clemens Riedel | 60.46 | 53.59 | 23 Paddy Power | History stopped 17 Oct: 1 newer league match missing | below fair | started, scored |
| Deportivo Alavés v Espanyol | Omar El Hilali | 51.49 | 84.97 | 51 Paddy Power | History stopped 30 Oct: 3 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Pol Lozano | 16.83 | 25.51 | 15 Paddy Power | History stopped 30 Oct: 3 newer league matches missing | below fair | did not start (void) |
| Deportivo Alavés v Espanyol | Edu Expósito | 16.56 | 24.16 | 9 Paddy Power | History stopped 30 Oct: 2 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Bryan Zaragoza | 10.01 | 8.38 | 7 Paddy Power | History stopped 30 Oct: 2 newer league matches missing | below fair | did not start (void) |
| Deportivo Alavés v Espanyol | Javier Hernández | 9.90 | 10.37 | 8 Paddy Power | History stopped 30 Oct: 3 newer league matches missing | below fair | started |
| Deportivo Alavés v Espanyol | Alejandro Santiago Vargas | 13.19 | 14.62 | none recorded | Limited history in the old model | limited history, still held | started |
| Deportivo Alavés v Espanyol | Roberto Fernández | 3.60 | 3.62 | 3.2 Grosvenor | History stopped 30 Oct: 3 newer league matches missing | below fair | started, scored |
| FC Bayern München v SC Paderborn 07 | Nathaniel Brown | 7.29 | 9.84 | 3.4 Grosvenor | History stopped 25 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Jonathan Tah | 11.41 | 14.82 | 9.5 Paddy Power | History stopped 25 Oct: 3 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Kim Min-jae | 19.22 | 16.99 | 9.5 Paddy Power | History stopped 17 Oct: 3 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Josip Stanišić | 10.84 | 14.23 | 8 Paddy Power | History stopped 25 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Aleksandar Pavlović | 5.60 | 7.64 | 5 Paddy Power | History stopped 17 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Tom Bischof | 6.25 | 9.00 | 4 Grosvenor | History stopped 25 Oct: 3 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Luis Díaz | 2.31 | 2.36 | 1.91 Grosvenor | History stopped 17 Oct: 1 newer league match missing | below fair | did not start (void) |
| FC Bayern München v SC Paderborn 07 | Michael Olise | 2.27 | 2.26 | 1.83 Paddy Power | History stopped 25 Oct: 3 newer league matches missing | below fair | started, scored |
| FC Bayern München v SC Paderborn 07 | Lennart Karl | 2.84 | 3.07 | 2.55 Grosvenor | History stopped 25 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Noah Codjo-Evora | 2.29 | 2.19 | none recorded | Limited history in the old model | limited history, still held | started |
| FC Bayern München v SC Paderborn 07 | Jonah Sticker | 23.94 | 30.36 | none recorded | Limited history in the old model | limited history, still held | did not start (void) |
| FC Bayern München v SC Paderborn 07 | Tjark Lasse Scheller | 22.86 | 30.92 | 23 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Mattes Hansen | 31.03 | 36.14 | 26 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Jano Ter-Horst | 26.15 | 26.19 | 17 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | below fair | did not start (void) |
| FC Bayern München v SC Paderborn 07 | Santiago Castañeda | 7.13 | 11.02 | 19 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | above fair (+72%) | started |
| FC Bayern München v SC Paderborn 07 | Raphael Obermair | 8.45 | 8.83 | 9 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | above fair (+2%) | did not start (void) |
| FC Bayern München v SC Paderborn 07 | Tom Baack | 9.77 | 26.44 | 15 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | limited history, still held | started |
| FC Bayern München v SC Paderborn 07 | Gabriel Vidović | 7.17 | 14.50 | 6 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | below fair | did not start (void) |
| FC Bayern München v SC Paderborn 07 | Stefano Marino | 3.60 | 5.11 | 4.2 Paddy Power | History stopped 24 Oct: 4 newer league matches missing | below fair | started |
| FC Bayern München v SC Paderborn 07 | Laurin Curda | 13.04 | 15.88 | 7.5 Grosvenor | History stopped 24 Oct: 4 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Christ Tapé | 10.98 | 24.73 | 31 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | above fair (+25%) | started |
| Toulouse v Paris Saint-Germain | Mark McKenzie | 48.64 | 60.34 | 31 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Seny Koumbassa | 24.32 | 62.21 | 31 Paddy Power | History stopped 16 Oct: 3 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Niko Sigur | 12.87 | 23.83 | 17 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Sion Oppong | 9.10 | 19.28 | 6 Paddy Power | History stopped 10 Oct: 4 newer league matches missing | limited history, still held | started |
| Toulouse v Paris Saint-Germain | Cristian Cásseres Jr. | 12.97 | 20.78 | 10 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Thomas Jørgensen | 7.20 | 15.41 | 6.5 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Aron Dønnum | 9.39 | 18.76 | 6.5 Grosvenor | History stopped 24 Oct: 4 newer league matches missing | below fair | did not start (void) |
| Toulouse v Paris Saint-Germain | Casper Tengstedt | 2.50 | 3.50 | 3.5 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Jacen Russell Rowe | 4.23 | 5.67 | 4.2 Paddy Power | History stopped 24 Oct: 5 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Lucas Hernández | 16.73 | 19.63 | 15 Paddy Power | History stopped 13 May: 9 newer league matches missing | below fair | did not start (void) |
| Toulouse v Paris Saint-Germain | Willian Pacho | 20.55 | 23.65 | none recorded | Limited history in the old model | no price to compare | did not start (void) |
| Toulouse v Paris Saint-Germain | Ilya Zabarnyi | 20.55 | 19.70 | none recorded | Limited history in the old model | no price to compare | started |
| Toulouse v Paris Saint-Germain | Achraf Hakimi | 7.10 | 7.90 | 4.5 Paddy Power | History stopped 25 Apr: 10 newer league matches missing | below fair | did not start (void) |
| Toulouse v Paris Saint-Germain | Senny Mayulu | 3.19 | 7.63 | 2.55 Grosvenor | History stopped 30 Oct: 3 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Vitinha | 7.18 | 3.95 | 4.9 Grosvenor | History stopped 17 May: 10 newer league matches missing | above fair (+24%) | started |
| Toulouse v Paris Saint-Germain | Warren Zaïre-Emery | 11.58 | 14.57 | 10 Paddy Power | History stopped 17 May: 12 newer league matches missing | below fair | started |
| Toulouse v Paris Saint-Germain | Mika Godts | 2.89 | 4.16 | none recorded | Limited history in the old model | no price to compare | started |
| Toulouse v Paris Saint-Germain | Ferran Torres | 2.89 | 2.37 | none recorded | Limited history in the old model | no price to compare | started, scored |
| Toulouse v Paris Saint-Germain | Maghnes Akliouche | 7.80 | 3.96 | none recorded | Limited history in the old model | no price to compare | did not start (void) |
