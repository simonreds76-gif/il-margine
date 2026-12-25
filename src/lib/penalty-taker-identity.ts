import "server-only";
import { siteIdentities } from "./identity-images";
import { foldNameText } from "./player-name-matching";

const LEAGUES: Record<string, [string, string]> = {
  epl: ["Premier League", "England"], "serie-a": ["Serie A", "Italy"], "la-liga": ["La Liga", "Spain"], bundesliga: ["Bundesliga", "Germany"], "ligue-1": ["Ligue 1", "France"],
};
const plain = (name: string) => foldNameText(name).toLowerCase();

/** Matches takers at one club by our player ID, so two spellings count once. A name the map does not know must be exactly the same. */
export function takerMatcher(club: string, clubUrl: string, date: string, map = siteIdentities()) {
  const [name, country] = LEAGUES[clubUrl.split("/")[2]] ?? [];
  const league = map && name ? map.lookupPublic({ kind: "leagues", name, country })?.id : undefined;
  const clubId = map && league ? map.lookupPublic({ kind: "clubs", name: club, league, country })?.id : undefined;
  const id = (player: string) => map && clubId ? map.lookupFixturePlayer(player, date, [clubId])?.id : undefined;
  return (a: string, b: string) => {
    const first = id(a), second = id(b);
    return first && second ? first === second : plain(a) === plain(b);
  };
}
