"""GK Saves Fable 5.2: a goalkeeper's saves, negative binomial count model (tested 7 Dec 2026; paper tracking only).

saves faced = league level of saved shots x venue of the shooting side
              x exp(b0 + b1 log A + b2 log D + b3 log G_shooters + b4 log G_keeper + b5 log SA + b6 log SD)
A, D:   the shooting side's saved-shots-for and the keeper side's saved-shots-against, relative to expectation,
        time-weighted and shrunk. SA, SD: the same two factors built from all shots.
G:      each side's expected goals from a bookmaker's match odds and over/under 2.5.
A save is a shot on target that is not a goal; blocked shots are not saves. History is the saved match event
data, which also carries each starting goalkeeper's own saves count for settlement.
"""
from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict
from pathlib import Path

import shots_fable as SHOTS


def is_save(shot: dict) -> bool:
    return shot.get("ev") == "AttemptSaved" and (shot.get("xgot") or 0) > 0 and not shot.get("own")


def load_league(folder: Path, league: str) -> list[dict]:
    """Finished matches of last season and this one, oldest first: per side its saved shots, all shots and starting keeper."""
    out = []
    for name in (f"{league}-2025-2026.json.gz", f"{league}.json.gz"):
        path = Path(folder) / name
        if not path.exists():
            continue
        with gzip.open(path) as handle:
            raw = json.load(handle)
        for match in raw["matches"].values():
            if match.get("status") != "finished":
                continue
            saved, shots = defaultdict(int), defaultdict(int)
            for shot in match.get("shots") or []:
                if not shot.get("own"):
                    shots[shot["team"]] += 1
                    saved[shot["team"]] += int(is_save(shot))
            stats = {player["id"]: player.get("s") or {} for player in match.get("players") or []}

            def side(key):
                starters = ((match.get("lineups") or {}).get(key) or {}).get("starters") or []
                keeper = None
                if starters:
                    made = stats.get(starters[0]["id"], {}).get("saves")
                    keeper = {"id": starters[0]["id"], "name": starters[0]["name"], "saves": None if made is None else int(made)}
                tid = match[key]["id"]
                return {"tid": tid, "name": match[key]["name"], "score": match[key]["score"], "saved": saved[tid], "shots_all": shots[tid], "keeper": keeper}
            out.append({"id": match["id"], "league": league, "date": match["date"], "season": name, "home": side("home"), "away": side("away")})
    out.sort(key=lambda m: (m["date"], m["id"]))
    return out


class Form:
    """One league's saved-shot form and all-shot form, each walked in date order by the Shots Fable construction."""

    def __init__(self, matches: list[dict], k: float, half: float):
        counted = lambda field: [dict(match, home=dict(match["home"], shots=match["home"][field]), away=dict(match["away"], shots=match["away"][field]))
                                 for match in matches]
        self.saved = SHOTS.League(counted("saved"), k, half)
        self.shots = SHOTS.League(counted("shots_all"), k, half)
        self.names = self.saved.names

    def played(self, tid: str) -> int:
        return self.saved.played(tid)

    def saves_mean(self, keeper_team: str, shooters: str, keeper_side: str, day: int, goals_keeper: float, goals_shooters: float, beta: list[float]):
        """Expected saves for `keeper_team`'s goalkeepers against `shooters`; None before the league has a level."""
        shooting_side = "away" if keeper_side == "home" else "home"
        saved, shot = self.saved.parts(shooters, keeper_team, shooting_side, day), self.shots.parts(shooters, keeper_team, shooting_side, day)
        if saved is None or shot is None:
            return None
        base, attack, defence = saved
        logs = [math.log(value) for value in (attack, defence, goals_shooters, goals_keeper, shot[1], shot[2])]
        return base * math.exp(beta[0] + sum(weight * value for weight, value in zip(beta[1:], logs)))


prob_over = SHOTS.prob_over
