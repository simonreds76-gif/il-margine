import { normalizeBetCategory } from "./bet-category";
import type { IdentityMap } from "./identity-map";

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

export function classifyTipIdentity(lookup: IdentityMap, tip: TipIdentityInput) {
  const skip = (reason: string) => ({ outcome: "skipped" as const, reason });
  if (tip.market !== "props") return skip("market-out-of-scope");
  const league = normalizeBetCategory(typeof tip.category === "string" ? tip.category : null);
  if (league === "worldcup") return skip("national-team-scope");
  if (!Object.hasOwn(leagues, league)) return skip("league-out-of-scope");

  const date = typeof tip.match_date === "string" ? tip.match_date : "";
  const parsed = new Date(date + "T00:00:00Z");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(parsed.getTime()) ||
      parsed.toISOString().slice(0, 10) !== date) return skip("invalid-match-date");
  const sides = (typeof tip.event === "string" ? tip.event : "")
    .split(/\s+(?:vs?\.?|versus)\s+|\s+[–—-]\s+/i).map(name => name.trim());
  if (sides.length !== 2 || !sides.every(Boolean)) return skip("fixture-sides-unparseable");

  const [leagueName, country] = leagues[league];
  const leagueId = lookup.lookupPublic({ kind: "leagues", name: leagueName, country })?.id;
  if (!leagueId) return skip("league-unresolved");
  const [home, away] = sides.map(name => lookup.lookupPublic({
    kind: "clubs", name, country, league: leagueId,
  })?.id);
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
    home_club_identity_id: home,
    away_club_identity_id: away,
    identity_rule: candidate.exact ? "fixture-exact-name-or-spelling" : "fixture-name-suffix",
    full_name: candidate.name,
    club: candidate.club,
  };
}
