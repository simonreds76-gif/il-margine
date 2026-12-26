import "server-only";
import type { IdentityMap } from "./identity-map";
import { imageFor } from "./identity-images";
import { correctFootballClubNames } from "./football-club-names";
import { classifyTipIdentity, tipClubScope } from "./tip-identity-match";
import { pickSides } from "./pick-sides";

export function pickSuggestions(map: IdentityMap, params: URLSearchParams) {
  const field = params.get("suggest");
  const query = (params.get("q") ?? "").trim();
  const category = params.get("category");
  const event = correctFootballClubNames(params.get("event") ?? "");
  const date = params.get("match_date") ?? "";
  if (query.length < 2 || query.length > 80 || event.length > 250 || !category) return [];
  const scope = tipClubScope(map, category);
  if (!scope?.allowed.length) return [];
  const { home, away } = pickSides(event);
  const badge = (id: string) => imageFor({kind:"club", id, size:64}, map.image("clubs", id)).src;

  if (field === "home" || field === "away") {
    const opponent = scope.resolve(field === "home" ? away : home);
    const clubs = map.pickNames("clubs", correctFootballClubNames(query), [], "");
    for (const alias of scope.aliases(query)) {
      if (!clubs.some(c => c.id === alias.id)) clubs.push(alias);
    }
    return clubs
      .filter(c => c.id !== opponent && scope.resolve(c.name) === c.id)
      .slice(0, 8).map(c => ({name:c.name, badge:badge(c.id)}));
  }
  const a = scope.resolve(home), b = scope.resolve(away);
  if (field !== "player" || !a || !b || a === b) return [];
  const rows = [];
  for (const candidate of map.pickNames("players", query, [a, b], date)) {
    // A click submits only text. Require a round trip through the posting matcher.
    const result = classifyTipIdentity(map, {
      market:"props", category, event, match_date:date, player:candidate.name,
    });
    if (result.outcome !== "linked" || result.player_identity_id !== candidate.id ||
        !result.player_club_identity_id) continue;
    rows.push({
      name:candidate.name, club:result.club, badge:badge(result.player_club_identity_id),
      photo:imageFor({kind:"player", id:candidate.id, size:96}, map.image("players", candidate.id)).src,
    });
    if (rows.length === 8) break;
  }
  return rows;
}
