import type { Metadata } from "next";
import type { BoardRow } from "@/lib/penalty-board";
import type { ClubPenaltyLeague } from "@/lib/club-penalty-takers";
import { clubSetPieces, leagueSetPieces, setPieceOrder, SET_PIECE_SEASON, type ClubSetPieceRow, type LeagueSetPieces } from "@/lib/club-set-pieces";
import { pageMetadata } from "@/lib/page-metadata";
import { setPiecePortrait } from "@/lib/set-piece-portrait";

export type SetPieceKind = "corners" | "freeKicks";
/** The corner and free-kick pages. Penalties have their own pages and their own order. */
export const SET_PIECE_KINDS: Record<SetPieceKind, { slug: string; title: string; heading: string; many: string; label: string }> = {
  freeKicks: { slug: "free-kick-takers", title: "Free-Kick Takers", heading: "Free-kick takers", many: "free-kick takers", label: "Free kicks" },
  corners: { slug: "corner-takers", title: "Corner Takers", heading: "Corner takers", many: "corner takers", label: "Corners" },
};

/** "in the Premier League", but "in La Liga". */
export const inLeague = (label: string) => `in ${/^(Premier League|Bundesliga)$/.test(label) ? "the " : ""}${label}`;
const names = (list: string[]) => list.length < 2 ? list.join("") : `${list.slice(0, -1).join(", ")} and ${list.at(-1)}`;

export function setPieceMetadata(kind: SetPieceKind, league?: { key: string; label: string }): Metadata {
  const { slug, title, many } = SET_PIECE_KINDS[kind], what = kind === "corners" ? "corners" : "direct free kicks";
  return pageMetadata(league ? {
    path: `/${slug}/${league.key}`, title: `${league.label} ${title} ${SET_PIECE_SEASON}: Every Club`,
    description: `${league.label} set-piece takers: who takes the ${what} at every club in ${SET_PIECE_SEASON}${kind === "corners" ? "" : ", and who has scored from one"}. Counted from every league match.`,
  } : {
    path: `/${slug}`, title: `${title} ${SET_PIECE_SEASON}: Top Five Leagues`,
    description: `Set-piece takers ${SET_PIECE_SEASON}: the ${many} at all 96 clubs in the Premier League, La Liga, Serie A, Bundesliga and Ligue 1. Counted from every match.`,
  });
}

function tally(kind: SetPieceKind, row: ClubSetPieceRow) {
  if (kind === "corners") return { count: String(row.corners.total), text: "corners" };
  return { count: String(row.freeKicks.total), text: row.freeKicks.total === 1 ? "shot" : "shots" };
}

export function setPieceRows(kind: SetPieceKind, league: ClubPenaltyLeague): BoardRow[] {
  return league.teams.flatMap(team => {
    const row = clubSetPieces(team.relativeUrl);
    if (!row) return [];
    return [{
      slug: team.slug, club: team.team, url: `${team.relativeUrl}#set-pieces`, crest: team.logoPath, initials: team.initials, league: league.key, leagueLabel: league.label,
      players: setPieceOrder(row[kind]).map(player => ({ name: player.name, note: player.note, photo: setPiecePortrait(player, team.team, team.logoPath) })),
      taken: row[kind].total, scored: 0, tally: tally(kind, row),
    }];
  });
}

export type RankedTaker = { key: string; name: string; photo: string | null; club: string; url: string; count: number; last?: string };
/** Most corners taken, or everyone who has scored from a direct free kick. */
export function rankedTakers(kind: SetPieceKind, leagues: ClubPenaltyLeague[], limit = 100): RankedTaker[] {
  const teams = new Map(leagues.flatMap(league => league.teams.map(team => [team.relativeUrl, team])));
  type Row = { id: string; name: string; photo?: string; club: string; count: number; last?: string };
  const rows = leagues.flatMap((league): Row[] => {
    const record = leagueSetPieces(league.key);
    if (!record) return [];
    return kind === "corners" ? record.cornerTakers.map(row => ({ ...row, count: row.taken })) : record.freeKickGoals.map(row => ({ ...row, count: row.goals }));
  });
  return rows.flatMap(row => {
    const team = teams.get(row.club);
    return team ? [{ key: `${row.id} ${row.club}`, name: row.name, photo: setPiecePortrait(row, team.team, team.logoPath), club: team.team, url: `${row.club}#set-pieces`, count: row.count, last: row.last }] : [];
  }).sort((a, b) => b.count - a.count || (b.last ?? "").localeCompare(a.last ?? "") || a.name.localeCompare(b.name)).slice(0, limit);
}

export function totals(leagues: { key: string }[]): Pick<LeagueSetPieces, "matches" | "corners" | "freeKicks" | "through"> {
  const all = leagues.flatMap(league => leagueSetPieces(league.key) ?? []);
  return { matches: all.reduce((n, row) => n + row.matches, 0), corners: all.reduce((n, row) => n + row.corners, 0), freeKicks: all.reduce((n, row) => n + row.freeKicks, 0), through: all.map(row => row.through).sort().at(-1) ?? "" };
}

export function setPieceFaq(kind: SetPieceKind, where: string, ranked: RankedTaker[], sum: ReturnType<typeof totals>): { question: string; answer: string }[] {
  const updated = { question: "How often is this page updated?", answer: "Every evening. The counts come from every league match played this season, so a new taker moves up as soon as he takes more than the others." };
  const top = ranked.filter(row => row.count === ranked[0]?.count);
  if (kind === "corners") return [
    ...(top.length ? [{ question: `Who has taken the most corners ${where} this season?`, answer: `${names(top.map(row => `${row.name} (${row.club})`))}, with ${top[0].count}${top.length > 1 ? " each" : ""} in the league.${ranked[top.length] ? ` ${ranked[top.length].name} (${ranked[top.length].club}) is next with ${ranked[top.length].count}.` : ""}` }] : []),
    { question: "Why do most clubs have two or three corner takers?", answer: "Many clubs use one player from the left and another from the right, and the job moves when someone is rested or hurt. When the season’s main taker has taken none in the last three matches, we put the player who takes them now first." },
    updated,
  ];
  const goals = ranked.reduce((n, row) => n + row.count, 0);
  return [
    { question: `Who has scored from a direct free kick ${where} this season?`, answer: goals ? `${ranked.length > 8 ? `${ranked.length} players have` : names(ranked.map(row => `${row.name} (${row.club}${row.count > 1 ? `, ${row.count}` : ""})`))}. That is ${goals} ${goals === 1 ? "goal" : "goals"} from ${sum.freeKicks} direct free kicks, about 1 in ${Math.round(sum.freeKicks / goals)}. The full list is above.` : `Nobody yet, from ${sum.freeKicks} direct free kicks.` },
    { question: "Which free kicks count here?", answer: "Free kicks shot straight at goal. Free kicks crossed into the box or passed short are not counted, so a club’s crosser can be a different player." },
    updated,
  ];
}
