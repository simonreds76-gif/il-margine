"""Append verified penalty incidents while keeping existing article URLs and decisions."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from football_feed_consumers import fixture_teams, game_id, team, verified_penalties
from soccer_data_feed import Feed, LEAGUES, Pending, dt, norm, opaque


def club_lookup(maps, league, name):
    clubs = maps["leagues"][league]["teams"]
    hits = [(club, data) for club, data in clubs.items() if team(name) in
            {team(n) for n in (club, data.get("fotmob_name"), data.get("fotmob_short_name")) if n}]
    if len(hits) != 1:
        raise Pending("Club identity requires review: " + name)
    return hits[0]


LEAD_VERBS = {"scored": "converted a penalty", "saved": "had a penalty saved", "missed": "missed a penalty",
              "woodwork": "hit the woodwork with a penalty"}


def lead_sentence(player, outcome, minute, club, opponent, score):
    """Opening line in the style of the full reports: when, for whom, and the result."""
    base, _, extra = minute.partition("+")
    if extra:
        when = f"in added time ({minute} minutes)"
    else:
        n = int(base)
        suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        when = f"in the {n}{suffix} minute"
    own, other = score
    result = (f"{own}–{other} draw with" if own == other else f"{own}–{other} win over" if own > other
              else f"{own}–{other} defeat to")
    return f"{player} {LEAD_VERBS[outcome]} {when} of {club}’s {result} {opponent}."


def impact_sentence(moment, is_home):
    if not moment:
        return None
    after = moment["after"]
    own, other = (after[0], after[1]) if is_home else (after[1], after[0])
    diff = own - other
    impact = ("brought the sides level" if diff == 0 else "put the team ahead" if diff == 1
              else "extended the lead" if diff > 1 else "reduced the deficit")
    return f"The goal {impact} at {own}–{other}."


def context_sentences(player, club, stats, attempts):
    out = []
    if all(type(stats.get(k)) is int for k in ("minutes", "goals", "shots", "onTarget")):
        g, s = stats["goals"], stats["shots"]
        out.append(f"{player} finished with {g} {'goal' if g == 1 else 'goals'} and {s} {'shot' if s == 1 else 'shots'}, "
                   f"including {stats['onTarget']} on target, in {stats['minutes']} {'minute' if stats['minutes'] == 1 else 'minutes'}.")
    if attempts and len(attempts) > 1 and all(name for name, _ in attempts):
        names = list(dict.fromkeys(name for name, _ in attempts))
        quantity = "both" if len(attempts) == 2 else f"all {len(attempts)}"
        out.append(f"{club} took {len(attempts)} penalties in the match and converted {sum(g for _, g in attempts)}. "
                   + (f"{names[0]} took {quantity}." if len(names) == 1 else f"The attempts were shared by {' and '.join(names)}."))
    return out


def new_article(legacy, league, f, shot, club, crest, at):
    home, away = fixture_teams(f)
    is_home = f["home_team"]["id"] == shot["team_id"]
    opponent = away if is_home else home
    player, minute, outcome = shot["player_name"], shot["label"], shot["outcome"]
    words = {"scored":"scored a penalty", "saved":"had a penalty saved", "missed":"missed a penalty",
             "woodwork":"hit the woodwork with a penalty"}
    short = {"scored":"scores from the spot", "saved":"has penalty saved", "missed":"misses from the spot",
             "woodwork":"hits the woodwork from the spot"}
    mid, eid = game_id(league, f), opaque(f["id"], shot["id"])
    day = f["utc_date"][:10]
    hg, ag = f["score"]["home"], f["score"]["away"]
    sentences = [f"{player} {words[outcome]} for {club} in minute {minute} against {opponent}.",
                 f"The match finished {home} {hg}–{ag} {away}."]
    fingerprint = opaque(player, club, home, away, hg, ag, minute, outcome)
    incident = shot.get("incident")
    context = shot.get("context") or {}
    stats = {key: (context.get("stats") or {}).get(key) for key in ("minutes", "goals", "shots", "onTarget", "chances")}
    keeper, moment = context.get("keeper"), context.get("moment")
    paragraphs = [lead_sentence(player, outcome, minute, club, opponent, (hg, ag) if is_home else (ag, hg))]
    event_text = " ".join(filter(None, [
        incident["sentence"] if incident else None,
        f"{keeper} kept out the spot kick." if keeper and outcome == "saved" else None,
        impact_sentence(moment, is_home) if outcome == "scored" else None]))
    details = [text for text in (event_text, " ".join(context_sentences(player, club, stats, context.get("attempts"))),
                                 shot.get("listed")) if text]
    paragraphs += details
    return dict(id="p-" + eid, slug=day + "-" + legacy.slug(player) + "-" + eid, matchId=mid,
                eventId=eid, date=day, kickoff=f["utc_date"], league=league, leagueLabel=LEAGUES[league][2],
                round=str(f.get("matchday") or ""), player=player, playerId=None, portrait=None, club=club,
                clubSlug=legacy.slug(club), clubUrl=f"/penalty-takers/{league}/{legacy.slug(club)}",
                crest=crest, opponent=opponent, home=home, away=away, homeScore=hg, awayScore=ag,
                minute=minute, outcome=outcome, title=f"{player} {short[outcome]} against {opponent}",
                sentences=sentences, cause=incident["type"] if incident else None, incident=incident,
                stats=stats, keeper=keeper, moment=moment,
                paragraphs=paragraphs, sourceUrl=None,
                sourceHash=opaque(fingerprint, details) if details else fingerprint, eventHash=fingerprint,
                publishedAt=at, updatedAt=at)


def capture(legacy, args, feed=None, *, evidence=None):
    feed = feed or Feed()
    if evidence is None and (evidence_root := os.getenv("PENALTY_NEWS_EVIDENCE_ROOT")):
        from penalty_news_evidence import NewsEvidence

        evidence = NewsEvidence(Path(evidence_root))
    now = feed.clock()
    at = now.isoformat()
    previous = legacy.read(args.output, {"articles":[]})
    state = legacy.read(args.checkpoint, {"schemaVersion":1,"matches":{}}) if args.checkpoint else {"matches":{}}
    maps = legacy.read(legacy.ROOT / "data/goalscorer/team-logo-map.json", {})
    old_records = state["matches"]
    by_fixture = defaultdict(list)
    for key, row in old_records.items():
        v = row.get("fixture", {})
        if v.get("kickoff"):
            by_fixture[str(v.get("leagueId")), str(v.get("homeId")), str(v.get("awayId")), dt(v["kickoff"]).date()].append((key,row))
    articles = list(previous["articles"])
    queue = feed.store.get("news/backlog.json") or {}
    errors, held, completed, cached, expected = [], [], 0, 0, 0
    start = datetime.fromisoformat(args.end_date).date() - timedelta(days=max(2, args.days)-1)
    for league in LEAGUES:
        try:
            rows, _ = feed.calendar(league)
        except (Pending, ValueError) as exc:
            errors.append({"league":league, "reason":str(exc)})
            continue
        for f in rows:
            if f["status"] == "finished" and start <= dt(f["utc_date"]).date() <= datetime.fromisoformat(args.end_date).date():
                queue[game_id(league,f)] = [league, f]
    # Save outstanding fixtures before spending calls. Failed publication runs can safely replay.
    feed.store.put("news/backlog.json", queue)
    remaining = dict(queue)
    already_persisted = set()
    for mid,(league,f) in sorted(queue.items(), key=lambda item:item[1][1]["utc_date"]):
        expected += 1
        try:
            home, away = [club_lookup(maps, league, n) for n in fixture_teams(f)]
            kickoff = dt(f["utc_date"])
            lgid = LEAGUES[league][1]
            identity = (str(lgid), str(home[1]["fotmob_team_id"]), str(away[1]["fotmob_team_id"]), kickoff.date())
            score = f["score"]
            label = f"{score['home']} - {score['away']}"
            known = by_fixture[identity]
            if len(known) > 1:
                raise Pending("Multiple ledger identities")
            prior_id, prior = known[0] if known else (mid,{})
            if (prior.get("status") == "verified" and prior.get("fixture",{}).get("score","").replace(" ","") == label.replace(" ","")
                    and abs(dt(prior["fixture"]["kickoff"])-kickoff) <= timedelta(minutes=15)):
                cached += 1
                already_persisted.add(mid)
            else:
                if evidence is None:
                    pens, source = verified_penalties(f, feed), None
                else:
                    pens, source = evidence.attempts(league, f)
                existing = [a for a in articles if a["league"] == league and a["date"] == str(kickoff.date())
                            and team(a["home"]) == team(f["home_team"]["name"]) and team(a["away"]) == team(f["away_team"]["name"])]
                fresh = []
                reconciled = set()
                for s in pens:
                    side = home if s["team_id"] == f["home_team"]["id"] else away
                    candidate = new_article(legacy, league, f, s, side[0], side[1].get("logo_path"),at)
                    matches = [a for a in existing if norm(a["player"]) == norm(candidate["player"]) and
                               team(a["club"]) == team(candidate["club"]) and a["minute"] == candidate["minute"] and
                               a["outcome"] == candidate["outcome"] and (a["homeScore"],a["awayScore"]) == (score["home"],score["away"])]
                    if len(matches) > 1:
                        raise Pending("Ambiguous existing incident")
                    if matches:
                        reconciled.add(matches[0]["id"])
                    else:
                        fresh.append(candidate)
                if any(a["id"] not in reconciled for a in existing):
                    raise Pending("Evidence differs from published incident")
                articles.extend(fresh)
                record = dict(matchId=prior_id, leagueId=lgid, homeId=identity[1], awayId=identity[2],
                              kickoff=f["utc_date"], score=label)
                old_records[prior_id] = dict(prior, fixture=record, status="verified", verifiedAt=at,
                                             firstVerifiedAt=prior.get("firstVerifiedAt") or at)
                if source:
                    old_records[prior_id]["penaltySource"] = source
            completed += 1
            del remaining[mid]
        except (Pending, KeyError, ValueError) as exc:
            held.append({"matchId":mid, "reason":str(exc)})
    # Keep the queue until git has saved the output. Replays cheaply skip committed checkpoints.
    # Only prune verified fixtures which were already present before this capture.
    for mid in list(queue):
        if mid in already_persisted and dt(queue[mid][1]["utc_date"]).date() < start:
            queue.pop(mid)
    feed.store.put("news/backlog.json", queue)
    ordered = sorted(articles, key=lambda a:(a["kickoff"], tuple(map(int, a["minute"].split("+"))), a["id"]), reverse=True)
    result = legacy.public_packet(previous, ordered, at, args.end_date, not errors and not held, completed)
    if result != previous:
        legacy.atomic_write(args.output,result)
    if args.checkpoint:
        legacy.atomic_write(args.checkpoint,state)
    args.evidence_dir.mkdir(parents=True,exist_ok=True)
    report = dict(checkedAt=at, matchesChecked=completed, matchesExpected=expected, articles=len(articles),
                  cachedVerified=cached, added=len(articles)-len(previous["articles"]), errors=errors, excluded=[],
                  waitingForFinalData=held, pendingMatchIds=list(remaining), deferred=len(remaining), mode=args.mode,
                  providerCalls=feed.used)
    legacy.atomic_write(args.evidence_dir / "report.json",report)
    if errors or held:
        print(f"Coverage pending for {len(errors)} leagues and {len(held)} fixtures")
    return report
