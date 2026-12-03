import Link from "next/link";
import { getClubFixtureResearch, lastConfirmedClubXI } from "@/lib/fixture-research";
import { resolveTeamLogoPath } from "@/lib/team-logos";
import { TacticalPitch } from "./TacticalPitch";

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
    <TacticalPitch compact side={side} team={{name:team.name, crest:team.crest, formation:team.formation, status:team.status, observedAt:team.observedAt,
      players:team.players.map(({name,image,number,role,row,slot,href,rosterHref})=>({name,image,number,role,row,slot,href:href ?? rosterHref}))}}/>
    <Link prefetch={false} href={href+"#tactical-lineup"}>View both line-ups and player stats ↗</Link>
  </div>;
}
