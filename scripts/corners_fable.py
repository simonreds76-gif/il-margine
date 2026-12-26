"""Corners Fable 5.2: match total corners, negative binomial count model (tested 7 Dec 2026; paper tracking only).

team mean = this season's league corner level x venue
            x exp(b0 + b1 log A + b2 log D + b3 log G_team + b4 log G_opp + b5 log SA + b6 log SD)
A, D:   the team's corners for and the opponent's corners against, relative to expectation, time-weighted and shrunk.
SA, SD: the same two factors built from shots taken.
G:      each side's expected goals from a bookmaker's match odds and over/under 2.5.
The match mean is the two team means added; whole-number lines push on the exact total.
History is the public results file of each season (corners and shots per side).
Checked against the research run on real 2026/27 fixtures: identical means from each season's first played day
(on the opening matchday the league level still mixes in the season before).
"""
from __future__ import annotations

import math

import shots_fable as SHOTS


def _iso(text: str) -> str:
    day, month, year = text.split("/")
    return f"{year if len(year) == 4 else '20' + year}-{month}-{day}"


def read_season(rows: list[dict], league: str, season: str) -> list[dict]:
    """Finished matches of one season's result rows, oldest first, with each side's corners and shots taken."""
    out = []
    for number, row in enumerate(rows):
        try:
            counts = [int(row[column]) for column in ("HC", "AC", "HS", "AS")]
        except (KeyError, TypeError, ValueError):
            continue
        if not row.get("HomeTeam") or not row.get("AwayTeam") or not row.get("Date"):
            continue
        side = lambda name, corners, shots: {"tid": f"{league}|{name}", "name": name, "corners": corners, "shots_taken": shots}
        out.append({"id": f"{league}|{season}|{number}", "league": league, "date": _iso(row["Date"]), "season": season,
                    "home": side(row["HomeTeam"], counts[0], counts[2]), "away": side(row["AwayTeam"], counts[1], counts[3])})
    out.sort(key=lambda match: (match["date"], match["id"]))
    return out


class Form:
    """One league's corner form and shot form, each walked in date order by the Shots Fable construction."""

    def __init__(self, matches: list[dict], k: float, half: float):
        counted = lambda field: [dict(match, home=dict(match["home"], shots=match["home"][field], score=0),
                                      away=dict(match["away"], shots=match["away"][field], score=0)) for match in matches]
        self.corners = SHOTS.League(counted("corners"), k, half)
        self.shots = SHOTS.League(counted("shots_taken"), k, half)
        self.names = self.corners.names

    def played(self, tid: str) -> int:
        return self.corners.played(tid)

    def team_mean(self, team: str, opponent: str, side: str, day: int, goals_for: float, goals_against: float, beta: list[float]):
        corner, shot = self.corners.parts(team, opponent, side, day), self.shots.parts(team, opponent, side, day)
        if corner is None or shot is None:
            return None
        base, attack, defence = corner
        logs = [math.log(value) for value in (attack, defence, goals_for, goals_against, shot[1], shot[2])]
        return base * math.exp(beta[0] + sum(weight * value for weight, value in zip(beta[1:], logs)))

    def match_mean(self, home: str, away: str, day: int, goals_home: float, goals_away: float, beta: list[float]):
        first = self.team_mean(home, away, "home", day, goals_home, goals_away, beta)
        second = self.team_mean(away, home, "away", day, goals_away, goals_home, beta)
        return None if first is None or second is None else first + second


def chances(line: float, mean: float, alpha: float) -> tuple[float, float, float]:
    """(over, push, under) for a total-corners line; a whole-number line pushes on the exact total."""
    whole = abs(line - round(line)) < 1e-9
    up_to = sum(math.exp(SHOTS.nb_logpmf(count, mean, alpha)) for count in range(int(math.floor(line)) + 1))
    push = math.exp(SHOTS.nb_logpmf(int(round(line)), mean, alpha)) if whole else 0.0
    return 1 - up_to, push, up_to - push


def expected_return(price: float, win: float, lose: float) -> float:
    """Per unit staked; a push returns the stake."""
    return win * (price - 1) - lose


def fair_price(win: float, lose: float) -> float:
    """The price with no expected profit or loss; the push chance drops out."""
    return 1 + lose / win
