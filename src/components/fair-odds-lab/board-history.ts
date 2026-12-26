/** What the scorer comparison's history check reads for one board player. */
export type BoardHistory = { latestLeagueAppearance: string | null; historyVerifiedAt: string | null };
type ModelFreshness = { modelVersion?: string | null; latestClubMatch?: string | null; historyCheckedAt?: string | null };

/**
 * A price from the new goalscorer model is checked against that model's own match data: the club's last played
 * league match (from the scans' fixture list) and when the board run checked it. Value is shown only when that
 * data holds the club's last match and the check is recent; a missing date leaves the price unverified.
 * Any other model keeps the research pipeline's check.
 */
export function boardHistory(player: ModelFreshness, research: BoardHistory): BoardHistory {
  if (!player.modelVersion?.startsWith("goalscorer_v3")) return research;
  return { latestLeagueAppearance: player.latestClubMatch ?? null, historyVerifiedAt: player.historyCheckedAt ?? null };
}
