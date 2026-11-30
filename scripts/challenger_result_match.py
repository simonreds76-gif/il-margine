"""Match a recorded price to an independently completed Challenger singles result."""
import re
from collections import defaultdict
from datetime import date


def score_agrees(text, final):
    """Accept a complete score or a possible prefix, in either source orientation."""
    value = text.strip()
    if not value:
        return True
    # Some feeds omit the closing parenthesis on the final tiebreak annotation.
    if re.fullmatch(r'(?:\d+-\d+(?:\(\d+\))?\s+){1,2}(?:6-7|7-6)\(\d+', value):
        value += ')'
    if not re.fullmatch(r'\d+-\d+(?:\(\d+\))?(?:\s+\d+-\d+(?:\(\d+\))?){0,2}',value):
        return False
    scores = tuple(tuple(map(int, part.split('-'))) for part in re.sub(r'\(\d+\)', '', value).split())
    for oriented in (scores, tuple((b, a) for a,b in scores)):
        if len(oriented)>len(final) or oriented[:-1]!=final[:len(oriented)-1]:
            continue
        a,b = oriented[-1]
        target = final[len(oriented)-1]
        if (a,b)==target:
            return True
        high,low=max(a,b),min(a,b)
        ended = (high>=6 and high-low>=2) or (high,low)==(7,6)
        if not ended and a<=target[0] and b<=target[1]:
            return True
    return False


def named_games(row, games, normal):
    a,b=row['joueur1_id'],row['joueur2_id']
    if a==b or row['vainqueur_id'] not in (a,b):
        return []
    winner,loser=(row['joueur1'],row['joueur2']) if a==row['vainqueur_id'] else (row['joueur2'],row['joueur1'])
    return games.get((normal(row['tournoi']),row['tour'],normal(winner),normal(loser)),())


def near(candidates, day, days):
    return [(g,t,ss) for g,t,ss in candidates if abs((date.fromisoformat(g['date'])-day).days)<=days]


def edition_links(raw, games, normal, score):
    """Only fully scored fixtures can establish a crosswalk between edition IDs."""
    forward,reverse=defaultdict(set),defaultdict(set)
    for row in raw:
        ss=score(row['score'])
        if not ss:continue
        possible=near(named_games(row,games,normal),date.fromisoformat(row['date'][:10]),1)
        both=(ss,tuple((b,a) for a,b in ss))
        hits=[t['id'] for _,t,final in possible if final in both]
        if len(hits)==1 and row['tournoi_id']:
            source=row['tournoi_id']
            forward[source].add(hits[0]);reverse[hits[0]].add(source)
    return {k:next(iter(v)) for k,v in forward.items() if len(v)==1 and len(reverse[next(iter(v))])==1}


def recover(row,candidates,day,editions):
    possible=near(candidates,day,4)
    if len(possible)!=1:
        return []
    game,tour,final=possible[0]
    if editions.get(row['tournoi_id'])!=tour['id'] or not score_agrees(row['score'],final):
        return []
    return [(game,tour)]
