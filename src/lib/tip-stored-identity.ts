import "server-only";
import historical from "../data/historical-tip-players.json";
import reviewed from "../data/reviewed-tip-identity-links.json";
import { siteIdentities } from "./identity-images";
import { classifyTipIdentity, type TipIdentityFields, type TipIdentityInput } from "./tip-identity-match";

export const TIP_IDENTITY_ID_COLUMNS = "player_identity_id, home_club_identity_id, away_club_identity_id";
export const TIP_IDENTITY_INPUT_COLUMNS = ["market", "category", "event", "player", "match_date"] as const;

export const emptyTipIdentity = {
  player_identity_id: null,
  home_club_identity_id: null,
  away_club_identity_id: null,
  identity_linked_at: null,
  identity_rule: null,
};

const historicalById = new Map(historical.map(row => [row.id, row]));
const reviewedById = new Map(reviewed.map(row => [row.id, row]));

export function tipIdentityForDisplay(tip: TipIdentityInput, preview = process.env.VERCEL_ENV === "preview"): TipIdentityFields {
  if (tip.market !== "props") return {};
  if (tip.player_identity_id || !tip.id) return tip;
  // These player-only links use dated club evidence. Guard against subsequent edits.
  // Some older records put the player in selection. The public record swaps it back.
  const linked = historicalById.get(tip.id);
  if (linked && tip.match_date === linked.match_date && tip.category === linked.category &&
      tip.event === linked.event) {
    const player = /^(over|under) \d/i.test(tip.player ?? "") ? tip.selection : tip.player;
    if (player?.trim() === linked.player) return {...tip, player_identity_id: linked.player_identity_id};
  }
  if (!preview) return tip;
  // A preview runs before the migration. Rehearse only the reviewed rows
  // and require the same posted evidence the backfill will check.
  const row = reviewedById.get(tip.id);
  if (!row || tip.category !== row.category || tip.event !== row.event ||
      tip.match_date !== row.match_date || tip.player !== row.player) return tip;
  return row;
}

export function stripTipIdentityFields<T extends Record<string, unknown>>(record: T) {
  const copy: Record<string, unknown> = { ...record };
  for (const key of Object.keys(emptyTipIdentity)) delete copy[key];
  return copy;
}

export function tipIdentityColumnMissing(error: { code?: string; message?: string } | null) {
  return (error?.code === "42703" || error?.code === "PGRST204") &&
    Object.keys(emptyTipIdentity).some(key => new RegExp(`\\b${key}\\b`).test(error.message ?? ""));
}

export function resolveTipIdentityForWrite(tip: TipIdentityInput) {
  if (tip.market !== "props") return {};
  try {
    const map = siteIdentities();
    if (map) {
      const match = classifyTipIdentity(map, tip);
      if (match.outcome === "linked") return {
        player_identity_id: match.player_identity_id,
        home_club_identity_id: match.home_club_identity_id,
        away_club_identity_id: match.away_club_identity_id,
        identity_rule: match.identity_rule,
        identity_linked_at: new Date().toISOString(),
      };
      console.warn("[tip identity] Saving tip without IDs", match.reason);
      return {};
    }
  } catch {
    // The original tip is still valid if identity storage is unavailable.
  }
  console.warn("[tip identity] Saving tip without IDs because the map is unavailable");
  return {};
}
