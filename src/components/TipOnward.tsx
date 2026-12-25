import RelatedLinks, { type RelatedLink } from "@/components/RelatedLinks";
import { signedRoi } from "@/lib/atlas-player-links.mjs";
import type { PlayerReturns } from "@/lib/tennis-matchday.mjs";

/** Where to go from a tip. The players in the match come first: that is what the reader is looking at. */
export default function TipOnward({ market, players = [] }: { market: string; players?: PlayerReturns[] }) {
  const tennis = market === "tennis";
  const links: RelatedLink[] = players.map(player => ({ href: player.href, icon: "players", title: `${player.name} betting record`, description: `${signedRoi(player.roi)} ROI from ${player.bets} ATP matches.` }));
  links.push(
    tennis ? { href: "/tennis-tips#picks", title: "Open tennis tips", description: "ATP, Challenger and Grand Slams." } : { href: "/player-props#picks", title: "Open football tips", description: "Shots, tackles, fouls, cards and saves." },
    { href: "/track-record", title: "Track record", description: "Every month, wins and losses." },
  );
  links.push(tennis ? { href: "/tennis-matchday", title: "Tennis Matchday", description: "The next ATP and Challenger matches." } : { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." });
  links.push({ href: "/the-edge", title: "How we work", description: "How a bet gets picked, tool by tool." });
  return <RelatedLinks title="Useful next" links={links} />;
}
