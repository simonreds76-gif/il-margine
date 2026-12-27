import type { ClubPenaltyLeague, ClubPenaltyTeam } from "@/lib/club-penalty-takers";
import type { SeasonPenalty } from "@/lib/club-season-penalties";

export type BoardRow = {
  slug: string; club: string; url: string; crest: string; initials: string; league: string; leagueLabel: string;
  /** First, second and third choice as filed. */ players: { name: string; photo: string | null; note?: string }[];
  taken: number; scored: number;
  /** Corners or free kicks, in place of penalties scored. */ tally?: { count: string; text: string };
};

/** What the club lists show: the order as it is filed, and this season's league penalties. */
export function boardRow(team: ClubPenaltyTeam, league: Pick<ClubPenaltyLeague, "key" | "label">, penalties: SeasonPenalty[]): BoardRow {
  return {
    slug: team.slug, club: team.team, url: team.relativeUrl, crest: team.logoPath, initials: team.initials, league: league.key, leagueLabel: league.label,
    players: team.verifiedNames.map((name, i) => ({ name, photo: team.portraitUrls[i] ?? null })),
    taken: penalties.length, scored: penalties.filter(row => row.outcome === "scored").length,
  };
}
