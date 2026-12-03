import "server-only";
import { readAllClubPenaltyTeams } from "@/lib/club-penalty-takers";
import { researchPlayer, type ResearchClub } from "@/lib/football-research";
import { researchClubSlug, researchNameKey } from "@/lib/football-research-links";

export async function readPitchPenaltyGuides() {
  const teams = await readAllClubPenaltyTeams({ includeArchived: false });
  return teams.filter(t => t.hierarchyStatus !== "unknown" && t.hierarchyStatus !== "disputed").map(t => ({
    clubSlug: researchClubSlug(t.leagueKey, t.team), href: t.relativeUrl, ordered: t.verifiedNames,
    lastUpdated: t.lastUpdated,
  }));
}

type Guides = Awaited<ReturnType<typeof readPitchPenaltyGuides>>;
type NamedPlayer = { name: string; profileName?: string | null };

export function lineupPenalty(guides: Guides, club: ResearchClub | null, namedXI: NamedPlayer[], kickoff: string | number) {
  if (!club || namedXI.length !== 11) return null;
  const candidates = guides.filter(g => g.clubSlug === club.slug);
  if (candidates.length !== 1) return null;
  const guide = candidates[0];
  const kick = typeof kickoff === "number" ? kickoff : Date.parse(kickoff);
  const updated = Date.parse(guide.lastUpdated);
  if (!Number.isFinite(kick) || !Number.isFinite(updated) || updated > kick) return null;

  const identity = (name: string): string | null => {
    const player = researchPlayer(club, name);
    if (player) return player.slug;
    const key = researchNameKey(name);
    const known = club.players.some(p => [p.name,p.slug,...p.aliases].some(alias => researchNameKey(alias) === key));
    return key && !known ? key : null;
  };
  const ids = namedXI.map(p => identity(p.profileName ?? p.name));
  if (ids.some(id => !id) || new Set(ids).size !== namedXI.length) return null;
  for (const [index, name] of guide.ordered.slice(0,3).entries()) {
    // Some published names explicitly include a short name, e.g. Antonio "Toni" Martínez.
    const quoted = name.match(/^(.+?)\s+["“]([^"”]+)["”]\s+(.+)$/);
    const spellings = quoted ? [name, quoted[1] + " " + quoted[3], quoted[2] + " " + quoted[3]] : [name];
    const resolved = new Set(spellings.flatMap(spelling => {
      const player = researchPlayer(club, spelling);
      if (player) return [player.slug];
      const exact = identity(spelling);
      return exact && ids.includes(exact) ? [exact] : [];
    }));
    // An unresolved senior name cannot establish that the next taker is the leading deputy.
    if (resolved.size !== 1) return null;
    const [id] = resolved;
    const named = ids.indexOf(id);
    if (named !== -1) return { name: namedXI[named].name, href: guide.href, rank: (index + 1) as 1 | 2 | 3 };
  }
  return null;
}
