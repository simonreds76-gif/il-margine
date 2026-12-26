import { takerMatcher } from "@/lib/penalty-taker-identity";
import "server-only";
import { clubPenaltyOrderStatus, readAllClubPenaltyTeams } from "@/lib/club-penalty-takers";
import { researchPlayer, type ResearchClub } from "@/lib/football-research";
import { researchClubSlug, researchNameKey } from "@/lib/football-research-links";
import type { PenaltyContext } from "./penalty-context";

export async function readPitchPenaltyGuides() {
  const teams = await readAllClubPenaltyTeams({ includeArchived: false });
  return teams.filter(t => t.hierarchyStatus !== "unknown" && t.hierarchyStatus !== "disputed").map(t => ({
    clubSlug: researchClubSlug(t.leagueKey, t.team), href: t.relativeUrl, ordered: t.verifiedNames,
    lastUpdated: t.lastUpdated,
  }));
}

/**
 * Every published club record, including disputed and unknown orders, for display only.
 * The pricing join above is unchanged: it still ignores disputed and unknown orders.
 */
export async function readPenaltyDirectory() {
  // null = the guide could not be read. Callers must not treat that as "no published order".
  const teams = await readAllClubPenaltyTeams({ includeArchived: false }).catch(() => null);
  return teams && teams.map(t => ({
    clubSlug: researchClubSlug(t.leagueKey, t.team), href: t.relativeUrl, ordered: t.verifiedNames,
    lastUpdated: t.lastUpdated, status: clubPenaltyOrderStatus(t),
  }));
}

type Guides = Awaited<ReturnType<typeof readPitchPenaltyGuides>>;
type Directory = NonNullable<Awaited<ReturnType<typeof readPenaltyDirectory>>> | null;
type NamedPlayer = { name: string; profileName?: string | null };

/** Some published names explicitly include a short name, e.g. Antonio "Toni" Martínez. */
function guideSpellings(name: string) {
  const quoted = name.match(/^(.+?)\s+["“]([^"”]+)["”]\s+(.+)$/);
  return quoted ? [name, quoted[1] + " " + quoted[3], quoted[2] + " " + quoted[3]] : [name];
}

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
  const samePlayer = takerMatcher(club.name, guide.href, new Date(kick).toISOString().slice(0, 10));
  const ids = namedXI.map(p => identity(p.profileName ?? p.name));
  if (ids.some(id => !id) || new Set(ids).size !== namedXI.length) return null;
  for (const [index, name] of guide.ordered.slice(0,3).entries()) {
    const resolved = new Set(guideSpellings(name).flatMap(spelling => {
      const player = researchPlayer(club, spelling);
      if (player) return [player.slug];
      const exact = identity(spelling);
      return exact && ids.includes(exact) ? [exact] : [];
    }));
    // "Oli" in the guide and "Oliver" in the squad are one player: our own player ID settles it.
    if (resolved.size === 0) {
      const twins = club.players.filter(p => samePlayer(name, p.name));
      if (twins.length === 1) resolved.add(twins[0].slug);
    }
    // An unresolved senior name cannot establish that the next taker is the leading deputy.
    if (resolved.size !== 1) return null;
    const [id] = resolved;
    const named = ids.indexOf(id);
    if (named !== -1) return { name: namedXI[named].name, href: guide.href, rank: (index + 1) as 1 | 2 | 3 };
  }
  return null;
}

/**
 * What a reader can be told about a club's penalties for one fixture. It separates the published
 * club order from the highest listed taker actually named in the XI, and both from a pending XI
 * or a disputed/unknown order. `taker` must come from lineupPenalty (the exact identity join);
 * nobody outside the published order is ever promoted here.
 */
export function penaltyContext(directory: Directory, club: ResearchClub | null, namedXI: NamedPlayer[],
    kickoff: string | number, taker: ReturnType<typeof lineupPenalty>): PenaltyContext {
  const none: PenaltyContext = { state: "unknown", status: "unknown", order: [], taker: null, href: null, updated: null };
  if (!club || !directory) return none;
  const entries = directory.filter(g => g.clubSlug === club.slug);
  if (entries.length !== 1) return none;
  const entry = entries[0];
  const kick = typeof kickoff === "number" ? kickoff : Date.parse(kickoff);
  const updated = Date.parse(entry.lastUpdated);
  // A guide revised after kickoff says nothing about the order that applied to an archived fixture.
  if (!Number.isFinite(kick) || !Number.isFinite(updated) || updated > kick) return { ...none, href: entry.href };
  const named = namedXI.length === 11;
  const xi = new Set(namedXI.map(p => researchPlayer(club, p.profileName ?? p.name)?.slug).filter(Boolean));
  const xiResolved = named && xi.size === 11;
  const order = entry.ordered.slice(0, 3).map((name, index) => {
    if (!named) return { name, inXI: null };
    // The exact join already established who leads this XI and that every senior name is absent.
    if (taker && index <= taker.rank - 1) return { name, inXI: index === taker.rank - 1 };
    const slugs = new Set(guideSpellings(name).flatMap(s => researchPlayer(club, s)?.slug ?? []));
    // Otherwise presence is only stated when the listed name and all eleven starters resolve to single identities.
    return { name, inXI: slugs.size === 1 && xiResolved ? xi.has([...slugs][0]) : null };
  });
  const base = { status: entry.status, order, href: entry.href, updated: entry.lastUpdated };
  if (entry.status === "unknown" || order.length === 0) return { ...base, state: "unknown", taker: null };
  if (entry.status === "disputed") return { ...base, state: "disputed", taker: null };
  if (!named) return { ...base, state: "pending", taker: null };
  if (taker) return { ...base, state: "taker", taker: { name: taker.name, rank: taker.rank } };
  return { ...base, state: order.every(o => o.inXI === false) ? "absent" : "unresolved", taker: null };
}
