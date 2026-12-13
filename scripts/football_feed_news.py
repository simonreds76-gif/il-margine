"""Append verified penalty incidents while keeping existing article URLs and decisions."""
from collections import Counter, defaultdict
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
    details = [text for text in (incident["sentence"] if incident else None, shot.get("listed")) if text]
    return dict(id="p-" + eid, slug=day + "-" + legacy.slug(player) + "-" + eid, matchId=mid,
                eventId=eid, date=day, kickoff=f["utc_date"], league=league, leagueLabel=LEAGUES[league][2],
                round=str(f.get("matchday") or ""), player=player, playerId=None, portrait=None, club=club,
                clubSlug=legacy.slug(club), clubUrl=f"/penalty-takers/{league}/{legacy.slug(club)}",
                crest=crest, opponent=opponent, home=home, away=away, homeScore=hg, awayScore=ag,
                minute=minute, outcome=outcome, title=f"{player} {short[outcome]} against {opponent}",
                sentences=sentences, cause=incident["type"] if incident else None, incident=incident,
                stats=dict.fromkeys(("minutes","goals","shots","onTarget","chances")), keeper=None, moment=None,
                paragraphs=sentences + details, sourceUrl=None,
                sourceHash=opaque(fingerprint, details) if details else fingerprint, eventHash=fingerprint,
                publishedAt=at, updatedAt=at)


def capture(legacy, args, feed=None, *, evidence=None):
    dry_run = os.getenv("PENALTY_NEWS_DRY_RUN") == "true"
    feed = feed or Feed(cache_only=dry_run)
    if evidence is None and (evidence_root := os.getenv("PENALTY_NEWS_EVIDENCE_ROOT")):
        from penalty_news_evidence import NewsEvidence

        evidence = NewsEvidence(Path(evidence_root))
        if not any(evidence.saved.values()):
            raise ValueError("Saved PitchAPI match checkout is empty")
        print("Using saved PitchAPI matches with the private archive as fallback")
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
    queue = dict(feed.store.get("news/backlog.json") or {})
    errors, held, completed, cached, expected = [], [], 0, 0, 0
    source_counts = Counter()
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
    if not dry_run:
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
                    source_counts[source] += 1
            completed += 1
            del remaining[mid]
        except (Pending, KeyError, ValueError) as exc:
            held.append({"matchId":mid, "reason":str(exc)})
    # Keep the queue until git has saved the output. Replays cheaply skip committed checkpoints.
    # Only prune verified fixtures which were already present before this capture.
    for mid in list(queue):
        if mid in already_persisted and dt(queue[mid][1]["utc_date"]).date() < start:
            queue.pop(mid)
    if not dry_run:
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
                  providerCalls=feed.used, penaltySources=dict(source_counts))
    legacy.atomic_write(args.evidence_dir / "report.json",report)
    if errors or held:
        print(f"Coverage pending for {len(errors)} leagues and {len(held)} fixtures")
    return report
