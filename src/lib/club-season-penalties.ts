import opening from "../../data/goalscorer/club-penalties-2026-27-opening.json";

/** Every league penalty a club has taken this season: our match logs to 16 October, then Penalty News. */
export type SeasonPenalty = { date: string; player: string; outcome: string; opponent: string; slug?: string };
type Report = { clubUrl: string; date: string; kickoff: string; eventId: string; player: string; outcome: string; opponent: string; slug: string };

export function clubSeasonPenalties(reports: Report[], clubUrl: string): SeasonPenalty[] {
  const early = opening.penalties.filter(row => row.clubUrl === clubUrl)
    .map(({ date, player, outcome, opponent }): SeasonPenalty => ({ date, player, outcome, opponent }));
  const later = reports.filter(row => row.clubUrl === clubUrl && row.date > opening.to)
    .sort((a, b) => a.kickoff.localeCompare(b.kickoff) || a.eventId.localeCompare(b.eventId, "en", { numeric: true }))
    .map(({ date, player, outcome, opponent, slug }): SeasonPenalty => ({ date, player, outcome, opponent, slug }));
  return [...early, ...later].reverse();
}

export const seasonPenaltyOutcome: Record<string, string> = { scored: "Scored", missed: "Missed", saved: "Saved", woodwork: "Hit the woodwork" };
