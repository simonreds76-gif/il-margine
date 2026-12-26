import { normalizeBetCategory } from "./bet-category";
import type { IdentityMap } from "./identity-map";
import { foldNameText } from "./player-name-matching";

export type TipIdentityFields = {
  player_identity_id?: string | null;
  home_club_identity_id?: string | null;
  away_club_identity_id?: string | null;
};
export type TipIdentityInput = TipIdentityFields & {
  id?: number;
  market: string | null;
  category: string | null;
  event: string | null;
  player: string | null;
  match_date?: string | null;
};

const leagues: Record<string, [string, string]> = {
  pl: ["Premier League", "England"],
  seriea: ["Serie A", "Italy"],
  laliga: ["La Liga", "Spain"],
  bundesliga: ["Bundesliga", "Germany"],
  ligue1: ["Ligue 1", "France"],
};

// Only tip identity matching uses these reviewed spellings. The canonical name,
// league and ID must all still agree with the published map.
const reviewedClubAliases = {
  verona: ["seriea", "IMC-00076", "Hellas Verona"],
  oviedo: ["laliga", "IMC-00042", "Real Oviedo"],
  "west ham": ["pl", "IMC-00008", "West Ham United"],
  wolves: ["pl", "IMC-00011", "Wolverhampton"],
  girona: ["laliga", "IMC-00039", "Girona FC"],
  heidenheim: ["bundesliga", "IMC-00081", "1. FC Heidenheim"],
  leipzig: ["bundesliga", "IMC-00080", "RB Leipzig"],
  "deportivo a coruna": ["laliga", "IMC-00662", "Deportivo de A Coruña"],
  koln: ["bundesliga", "IMC-00094", "1. FC Köln"],
  "fc cologne": ["bundesliga", "IMC-00094", "1. FC Köln"],
  psg: ["ligue1", "IMC-00114", "Paris Saint-Germain"],
  "racing de santander": ["laliga", "IMC-00784", "Real Racing Club"],
  schalke: ["bundesliga", "IMC-00692", "FC Schalke 04"],
  strasbourg: ["ligue1", "IMC-00112", "RC Strasbourg"],
} as const;

export type TipIdentityScope = "domestic" | "champions-league" | "expanded";

function leagueId(lookup: IdentityMap, category: string) {
  const [name, country] = leagues[category];
  return lookup.lookupPublic({ kind: "leagues", name, country })?.id;
}

export function tipClubScope(lookup: IdentityMap, category: string | null, scope: TipIdentityScope = "expanded") {
  const league = normalizeBetCategory(category);
  const championsLeague = league === "ucl" && scope !== "domestic";
  if (!championsLeague && !Object.hasOwn(leagues, league)) return null;
  const categories = championsLeague ? Object.keys(leagues) : [league];
  const allowed = categories.map(category => leagueId(lookup, category)).filter((id): id is string => Boolean(id));
  function resolve(name: string) {
    if (!allowed.length || !name) return undefined;
    const key = foldNameText(name).toLowerCase().trim().replace(/\s+/gu, " ");
    const alias = scope === "expanded" && Object.hasOwn(reviewedClubAliases, key)
      ? reviewedClubAliases[key as keyof typeof reviewedClubAliases] : undefined;
    if (alias && categories.includes(alias[0])) {
      const [category, id, canonical] = alias;
      const aliasLeague = leagueId(lookup, category);
      return aliasLeague ? lookup.lookupExactClubName(name, allowed, { id, name: canonical, league: aliasLeague })?.id : undefined;
    }
    if (championsLeague) return lookup.lookupExactClubName(name, allowed)?.id;
    const [, country] = leagues[league];
    return lookup.lookupPublic({ kind: "clubs", name, country, league: allowed[0] })?.id;
  }
  function aliases(text: string) {
    const prefix = foldNameText(text).trim().toLowerCase().replace(/\s+/gu, " ");
    return Object.entries(reviewedClubAliases).flatMap(([alias, [category, id, name]]) =>
      alias.startsWith(prefix) && categories.includes(category) && resolve(alias) === id
        ? [{ id, name, rank: 1 }] : []);
  }
  return { allowed, resolve, aliases };
}

export function classifyTipIdentity(lookup: IdentityMap, tip: TipIdentityInput, scope: TipIdentityScope = "expanded") {
  const skip = (reason: string) => ({ outcome: "skipped" as const, reason });
  if (tip.market !== "props") return skip("market-out-of-scope");
  const league = normalizeBetCategory(typeof tip.category === "string" ? tip.category : null);
  if (league === "worldcup") return skip("national-team-scope");
  const championsLeague = league === "ucl" && scope !== "domestic";
  if (!championsLeague && !Object.hasOwn(leagues, league)) return skip("league-out-of-scope");

  const date = typeof tip.match_date === "string" ? tip.match_date : "";
  const parsed = new Date(date + "T00:00:00Z");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(parsed.getTime()) ||
      parsed.toISOString().slice(0, 10) !== date) return skip("invalid-match-date");
  const sides = (typeof tip.event === "string" ? tip.event : "")
    .split(/\s+(?:vs?\.?|versus)\s+|\s+[–—-]\s+/i).map(name => name.trim());
  if (sides.length !== 2 || !sides.every(Boolean)) return skip("fixture-sides-unparseable");

  const context = tipClubScope(lookup, league, scope);
  if (!context?.allowed.length) return skip("league-unresolved");
  const clubs = sides.map(context.resolve);
  const [home, away] = clubs;
  if (!home || !away) return skip(!home && !away ? "both-clubs-unresolved" : !home ? "home-club-unresolved" : "away-club-unresolved");
  if (home === away) return skip("same-club-on-both-sides");
  const player = typeof tip.player === "string" ? tip.player : "";
  if (!player.trim()) return { outcome: "unmatched" as const, reason: "missing-posted-player" };

  const candidates = lookup.fixturePlayerArtworkMatches(player, date, [home, away])
    .map(hit => ({
      ...hit,
      club: hit.clubs.map(id => lookup.displayName("clubs", id) ?? id).join(" / "),
    })).sort((a, b) => a.id.localeCompare(b.id));
  if (!candidates.length) return { outcome: "unmatched" as const, reason: "no-dated-player-candidate" };
  if (candidates.length > 1) return {
    outcome: "ambiguous" as const, reason: "multiple-dated-player-candidates",
    candidates: candidates.map(({ id, name, club, clubs }) => ({ id, name, club, club_ids: clubs })),
  };

  const [candidate] = candidates;
  return {
    outcome: "linked" as const,
    player_identity_id: candidate.id,
    player_club_identity_id: candidate.clubs.length === 1 ? candidate.clubs[0] : null,
    home_club_identity_id: home,
    away_club_identity_id: away,
    identity_rule: candidate.exact ? "fixture-exact-name-or-spelling" : "fixture-name-suffix",
    full_name: candidate.name,
    club: candidate.club,
  };
}
