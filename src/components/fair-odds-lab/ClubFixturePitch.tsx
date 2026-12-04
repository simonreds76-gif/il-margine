import Link from "next/link";
import { getClubFixtureResearch, lastConfirmedClubXI } from "@/lib/fixture-research";
import { resolveTeamLogoPath } from "@/lib/team-logos";
import { PitchKey, TacticalPitch } from "./TacticalPitch";
import { labBoardUrl } from "@/lib/lab-board-artifact";
import { ScorerPricingClock } from "./ScorerPricingClock";

export default async function ClubFixturePitch({clubSlug}: {clubSlug: string}) {
  const fixture = await getClubFixtureResearch(clubSlug);
  if (!fixture) {
    const previous = lastConfirmedClubXI(clubSlug);
    if (!previous) return null;
    const date = new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"Europe/London"});
    return <div>
      <p>Last confirmed XI · <time dateTime={previous.date}>{date.format(new Date(previous.date))}</time> · v {previous.opponent} · {previous.competition}</p>
      <TacticalPitch compact side={previous.side} team={{...previous.team,crest:resolveTeamLogoPath(previous.team.name,"all")}}
        unplacedLabel="Individual positions unavailable for this match."/>
    </div>;
  }
  const { data, side, href } = fixture;
  const team = data.teams[side];
  const date = new Intl.DateTimeFormat("en-GB", {day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", timeZone:"Europe/London"});
  return <div>
    <p>{fixture.upcoming ? "Upcoming fixture" : "Pre-match lineup archive"} · v {data.teams[1-side].name} · {date.format(new Date(data.kickoff))} UK</p>
    <PitchKey/>
    <ScorerPricingClock kickoff={data.kickoff} changed={data.lineupChangedAt} asOf={data.assessedAt} boardAt={data.boardAt} boardUrl={labBoardUrl()}>
    <TacticalPitch compact side={side} team={{name:team.name, crest:team.crest, formation:team.formation, status:team.status, observedAt:team.observedAt,
      players:team.players.map(p=>({name:p.name,image:p.image,number:p.number,role:p.role,row:p.row,slot:p.slot,
        href:p.href ?? p.rosterHref, atgPrices:p.atgPrices, fair:p.fair, fairAt:p.fairAt, limited:p.limited, fairSnapshotAt:p.fairSnapshotAt,
        historyVerifiedAt:p.historyVerifiedAt, inputThrough:p.inputThrough, latestLeagueAppearance:p.latestLeagueAppearance, fairStatus:p.fairStatus,
        penaltyGuideHref:p.penaltyGuideHref,penaltyGuideRank:p.penaltyGuideRank}))}}/></ScorerPricingClock>
    <Link prefetch={false} href={href+"#tactical-lineup"}>View both line-ups and player stats ↗</Link>
  </div>;
}
