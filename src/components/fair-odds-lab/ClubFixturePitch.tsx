import Link from "next/link";
import { getClubFixtureResearch, lastConfirmedClubXI } from "@/lib/fixture-research";
import { labCrest } from "@/lib/lab-crest";
import { PitchKey, TacticalPitch } from "./TacticalPitch";
import { PenaltyPanel } from "./PenaltyPanel";
import { labBoardUrl } from "@/lib/lab-board-artifact";
import { lineupWatch } from "@/lib/club-refresh";
import { ScorerPricingClock } from "./ScorerPricingClock";

export default async function ClubFixturePitch({clubSlug}: {clubSlug: string}) {
  const fixture = await getClubFixtureResearch(clubSlug);
  if (!fixture) {
    const previous = lastConfirmedClubXI(clubSlug);
    if (!previous) return null;
    const date = new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"Europe/London"});
    return <div>
      <p>Last confirmed XI · <time dateTime={previous.date}>{date.format(new Date(previous.date))}</time> · v {previous.opponent} · {previous.competition}</p>
      <TacticalPitch compact side={previous.side} team={{...previous.team,crest:labCrest(previous.competition,[previous.team.name])}}
        unplacedLabel="Individual positions unavailable for this match. Players are grouped by their listed position."/>
    </div>;
  }
  const { data, side, href } = fixture;
  const team = data.teams[side];
  const date = new Intl.DateTimeFormat("en-GB", {day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", timeZone:"Europe/London"});
  // Player links carry the fixture's competition, so the squad view opens on the same scope as this pitch.
  const scope = data.scope === "league" ? team.league : data.scope;
  const scoped = (link: string | null | undefined) => link?.includes("#") ? link.replace("#", "&competition="+encodeURIComponent(scope)+"#") : link;
  return <div>
    <p>{fixture.upcoming ? "Upcoming fixture" : "Pre-match lineup archive"} · {data.competition} · v {data.teams[1-side].name} · {date.format(new Date(data.kickoff))} UK</p>
    <PitchKey/>
    <ScorerPricingClock kickoff={data.kickoff} changed={data.lineupChangedAt} asOf={data.assessedAt} boardAt={data.boardAt} boardUrl={labBoardUrl()} refresh={lineupWatch(data.kickoff, data.assessedAt)}>
    <TacticalPitch compact side={side} team={{name:team.name, crest:team.crest, formation:team.formation, status:team.status, observedAt:team.observedAt,
      players:team.players.map(p=>({name:p.name,image:p.image,number:p.number,role:p.role,row:p.row,slot:p.slot,line:p.line,
        href:scoped(p.href) ?? p.rosterHref, atgPrices:p.atgPrices, fair:p.fair, fairAt:p.fairAt, limited:p.limited, heldReason:p.heldReason, fairSnapshotAt:p.fairSnapshotAt,
        historyVerifiedAt:p.historyVerifiedAt, inputThrough:p.inputThrough, latestLeagueAppearance:p.latestLeagueAppearance, fairStatus:p.fairStatus,
        signal:p.signal, penaltyGuideHref:p.penaltyGuideHref,penaltyGuideRank:p.penaltyGuideRank}))}}/></ScorerPricingClock>
    <PenaltyPanel club={team.name} penalty={team.penalty} lineup={team.status === "confirmed" ? "confirmed" : "expected"}/>
    <Link prefetch={false} href={href+"#tactical-lineup"}>View both line-ups and player stats ↗</Link>
  </div>;
}
