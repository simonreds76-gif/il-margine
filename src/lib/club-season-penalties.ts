import opening from "../../data/goalscorer/club-penalties-2026-27-opening.json";

/** Every league penalty a club has taken this season: our match logs to 16 October, then Penalty News and the few it missed. */
export type SeasonPenalty = { date: string; player: string; outcome: string; opponent: string; slug?: string };
type Report = { clubUrl: string; date: string; kickoff: string; eventId: string; player: string; outcome: string; opponent: string; slug: string };

export function clubSeasonPenalties(reports: Report[], clubUrl: string): SeasonPenalty[] {
  const reported = reports.filter(row => row.clubUrl === clubUrl && row.date > opening.to)
    .sort((a, b) => a.kickoff.localeCompare(b.kickoff) || a.eventId.localeCompare(b.eventId, "en", { numeric: true }))
    .map(({ date, player, outcome, opponent, slug }): SeasonPenalty => ({ date, player, outcome, opponent, slug }));
  const missed = opening.later.filter(row => !reported.some(p => p.date === row.date && p.player === row.player));
  const saved = [...opening.penalties, ...missed].filter(row => row.clubUrl === clubUrl)
    .map(({ date, player, outcome, opponent }): SeasonPenalty => ({ date, player, outcome, opponent }));
  return [...saved, ...reported].sort((a, b) => a.date.localeCompare(b.date)).reverse();
}

export const seasonPenaltyOutcome: Record<string, string> = { scored: "Scored", missed: "Missed", saved: "Saved", woodwork: "Hit the woodwork" };
