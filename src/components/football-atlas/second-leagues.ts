import championship from '@/data/covered-leagues-release.json';
import championshipCrests from '@/data/championship-crests.json';
import release from '@/data/second-divisions.json';
import { priceBases, type Fixture } from './football-core';

/** Second divisions: one or two small files each, read only when someone asks for that league. */
export type LeagueHistory = { fixtures: Fixture[]; crests: Record<string, string> };
type Season = [date: string, home: number, away: number, hg: number, ag: number, h: number | null, d: number | null, a: number | null, basis: number | null][];
type Packed = { teams: string[]; crests: Record<string, string>; seasons: Record<string, Season> };

export function unpackSeasons(league: string, files: Packed[]): LeagueHistory {
    return { crests: Object.assign({}, ...files.map(f => f.crests)), fixtures: files.flatMap(f => Object.entries(f.seasons).flatMap(([season, rows]) => rows.map(([date, home, away, hg, ag, h, d, a, basis]): Fixture =>
        ({ id: `${league}-${date}-${f.teams[home]}-${f.teams[away]}`, date, league, season, home: f.teams[home], away: f.teams[away], hg, ag, odds: h === null ? null : [h, d!, a!], basis: basis === null ? null : priceBases[basis] ?? null })))) };
}
const read = (url: string, signal: AbortSignal) => fetch(url, { signal }).then(r => { if (!r.ok) throw Error('Unavailable'); return r.json(); });
export async function secondLeague(id: string, signal: AbortSignal): Promise<LeagueHistory> {
    if (id === 'championship') {
        const file: { columns: string[]; rows: unknown[][] } = await read(championship.historyUrl, signal);
        return { crests: championshipCrests, fixtures: file.rows.map(row => Object.fromEntries(file.columns.map((key, i) => [key, row[i]])) as Fixture) };
    }
    const { history, current } = release.leagues[id as keyof typeof release.leagues];
    return unpackSeasons(id, await Promise.all([read(history, signal), read(current, signal)]));
}
export const throughOf = (id: string) => id === 'championship' ? championship.through : release.leagues[id as keyof typeof release.leagues].through;
