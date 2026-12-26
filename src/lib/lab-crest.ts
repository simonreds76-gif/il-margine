import { footballArtwork } from "./football-identity-artwork";
import thumbnails from "./team-logo-thumbnails.json";
import { resolveVerifiedTeamLogoPath } from "./team-logos";

const thumbs = thumbnails as Record<string, string>;

/**
 * The crest for a Fair Odds Lab team, resolved on the server so the registries never reach the browser.
 * Order: the path the publisher supplied, then an exact registry match on each known name of the club.
 * Returns the 144px thumbnail when one exists (ClubCrest derives the 64px variant from it), otherwise the
 * registry file itself. Never a constructed path and never a partial-name match: no crest beats a wrong one.
 */
export function labCrest(league: string | null | undefined, names: (string | null | undefined)[], supplied?: string | null): string | null {
  for (const name of names) {
    if (!name) continue;
    const src=footballArtwork({kind:"club",name,league,size:128});
    if(src!==undefined)return src;
  }
  const found = [
    supplied?.startsWith("/team-logos/") ? supplied : null,
    ...names.map(name => resolveVerifiedTeamLogoPath(name, league)),
  ].filter((path): path is string => !!path);
  const sized = found.find(path => thumbs[path]);
  return sized ? thumbs[sized] : found[0] ?? null;
}
