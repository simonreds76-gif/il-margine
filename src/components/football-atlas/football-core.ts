export type Side = 'team' | 'draw' | 'opponent';
export const priceBases: Record<number, string> = { 1: 'closing', 2: 'last-pre-match', 3: 'bet365-last-pre-match', 4: 'bet365-closing', 5: 'bet365-pre-match', 6: 'pinnacle-pre-match' };
export function priceBasisLabel(basis: string | null): string {
    return ({ closing: 'Pinnacle closing', 'last-pre-match': 'Pinnacle pre-match',
        'bet365-last-pre-match': 'bet365 fallback', 'bet365-closing': 'bet365 closing',
        'bet365-pre-match': 'bet365 pre-match', 'pinnacle-pre-match': 'Pinnacle pre-match' } as Record<string, string>)[basis ?? ''] ?? 'No recorded odds';
}
export type Role = 'all' | 'favourite' | 'underdog';
export type Fixture = {
    id: string;
    league: string;
    season: string;
    date: string;
    home: string;
    away: string;
    hg: number;
    ag: number;
    odds: [
        number,
        number,
        number
    ] | null;
    basis: string | null;
};
export type Filters = {
    league: string;
    season: string;
    year: string;
    venue: string;
    role: Role;
    side: Side;
    min: number;
    max: number;
    upperExclusive: boolean;
};
export type Observation = Fixture & {
    team: string;
    opponent: string;
    venue: string;
    role: string;
    teamOdds: number;
    price: number;
    won: boolean;
    profit: number;
    /** Chance of this bet winning with the margin removed from all three odds. */
    fair: number;
    result: 'W' | 'D' | 'L';
};
export const defaults: Filters = { league: 'all', season: 'all', year: 'all', venue: 'all', role: 'all', side: 'team', min: 1, max: Infinity, upperExclusive: false };
export const leagues: Record<string, string> = { 'premier-league': 'Premier League', 'serie-a': 'Serie A', 'la-liga': 'La Liga', bundesliga: 'Bundesliga', 'ligue-1': 'Ligue 1' };
/** Their own records, never mixed with the top five. */
export const secondLeagues: Record<string, string> = { championship: 'Championship', 'serie-b': 'Serie B', segunda: 'Segunda División', 'bundesliga-2': '2. Bundesliga', 'ligue-2': 'Ligue 2' };
export const leagueName = (id: string) => leagues[id] ?? secondLeagues[id] ?? 'Five leagues';
export const bands = [1, 1.2, 1.5, 1.8, 2, 2.2, 2.5, 3, 3.5, 4, 5, 6, 8, 10, Infinity].slice(0, -1).map((min, i, values) => ({ min, max: values[i + 1] ?? Infinity, label: i === 0 ? 'Below 1.20' : min === 10 ? '10.00+' : `${min.toFixed(2)}–${values[i + 1].toFixed(2)}` }));
const chances = new WeakMap<Fixture, [number, number, number]>();
/** Home, draw and away chances with the bookmaker margin removed (power method, as on the tennis pages). */
export function fairChances(m: Fixture): [number, number, number] {
    let held = chances.get(m);
    if (!held) {
        let low = 0.5, high = 3;
        for (let i = 0; i < 26; i++) {
            const power = (low + high) / 2;
            if (m.odds![0] ** -power + m.odds![1] ** -power + m.odds![2] ** -power > 1) low = power; else high = power;
        }
        held = m.odds!.map(odds => odds ** -high) as [number, number, number];
        chances.set(m, held);
    }
    return held;
}
const indexes = new WeakMap<Fixture[], Map<string, Fixture[]>>();
const latestSeasons = new WeakMap<Fixture[], string>();
/** Recent windows share the archive's season anchor, never each club's last appearance. */
export function latestSeason(fixtures: Fixture[]) {
    if (!latestSeasons.has(fixtures)) latestSeasons.set(fixtures, fixtures.reduce((latest, m) => m.season > latest ? m.season : latest, ''));
    return latestSeasons.get(fixtures)!;
}
export function seasonMatches(season: string, selection: string, latest: string): boolean {
    if (selection === 'all') return true;
    if (selection.startsWith('latest:')) {
        const count = Number(selection.slice(7)), year = Number(season.slice(0, 4)), end = Number(latest.slice(0, 4));
        return Number.isInteger(count) && count > 0 && year <= end && year > end - count;
    }
    if (selection.startsWith('range:')) {
        const [, from, to] = selection.split(':');
        return !!from && !!to && season >= from && season <= to;
    }
    return season === selection;
}
export function teamFixtures(fixtures: Fixture[], team: string) {
    if (!indexes.has(fixtures)) {
        const index = new Map<string, Fixture[]>();
        for (const match of fixtures)
            for (const name of new Set([match.home, match.away])) {
                if (!index.has(name))
                    index.set(name, []);
                index.get(name)!.push(match);
            }
        indexes.set(fixtures, index);
    }
    return indexes.get(fixtures)!.get(team) ?? [];
}
export function eligible(fixtures: Fixture[], team: string, f: Filters): Fixture[] {
    const seen = new Set<string>();
    const latest = latestSeason(fixtures);
    return teamFixtures(fixtures, team).filter(m => {
        if (seen.has(m.id))
            return false;
        seen.add(m.id);
        return Number.isInteger(m.hg) && Number.isInteger(m.ag) && m.hg >= 0 && m.ag >= 0 &&
            (f.league === 'all' || m.league === f.league) && seasonMatches(m.season, f.season, latest) &&
            (f.year === 'all' || m.date.startsWith(f.year)) && (f.venue === 'all' || (m.home === team ? 'home' : 'away') === f.venue);
    });
}
export function hasPrices(m: Fixture): boolean { return !!m.odds && m.odds.length === 3 && m.odds.every(p => Number.isFinite(p) && p > 1); }
export function observations(fixtures: Fixture[], team: string, f: Filters): Observation[] {
    if (!Number.isFinite(f.min) || f.min < 1 || Number.isNaN(f.max) || f.max < f.min)
        return [];
    return eligible(fixtures, team, f).filter(hasPrices).map(m => {
        const home = m.home === team, [h, d, a] = m.odds!;
        const teamOdds = home ? h : a, other = home ? a : h, role = teamOdds < other ? 'favourite' : teamOdds > other ? 'underdog' : 'level';
        const result: Observation['result'] = m.hg === m.ag ? 'D' : (home ? m.hg > m.ag : m.ag > m.hg) ? 'W' : 'L';
        const price = f.side === 'draw' ? d : f.side === 'opponent' ? other : teamOdds;
        const fair = fairChances(m)[f.side === 'draw' ? 1 : (f.side === 'team') === home ? 0 : 2];
        const won = result === (f.side === 'draw' ? 'D' : f.side === 'opponent' ? 'L' : 'W');
        return { ...m, team, opponent: home ? m.away : m.home, venue: home ? 'home' : 'away', role, teamOdds, price, won, profit: won ? price - 1 : -1, fair, result };
    }).filter(m => (f.role === 'all' || m.role === f.role) && m.teamOdds >= f.min && (f.upperExclusive ? m.teamOdds < f.max : m.teamOdds <= f.max))
        .sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
}
export function summary(rows: Observation[]) {
    let profit = 0, peak = 0, drawdown = 0, wins = 0, largestWin = 0;
    const results = { W: 0, D: 0, L: 0 };
    const curve = [0];
    for (const row of rows) {
        profit += row.profit;
        peak = Math.max(peak, profit);
        drawdown = Math.max(drawdown, peak - profit);
        if (row.won)
            wins++;
        largestWin = Math.max(largestWin, row.profit);
        results[row.result]++;
        curve.push(profit);
    }
    return { bets: rows.length, profit, roi: rows.length ? 100 * profit / rows.length : 0, wins, losses: rows.length - wins, drawdown, largestWin, results, curve };
}
export const LUCK_MINIMUM = 30;
/** How far flat stakes would drift by luck alone if every price were fair, 95 times in 100. Same rule as the tennis pages. */
export function luckBand(rows: Pick<Observation, 'fair' | 'price'>[]) {
    let expected = 0, variance = 0;
    return rows.map(({ fair, price }, i) => {
        expected += fair * price - 1;
        variance += price ** 2 * fair * (1 - fair);
        const spread = 1.96 * Math.sqrt(variance);
        return { low: Math.max(expected - spread, -(i + 1)), high: expected + spread };
    });
}
export type Luck = { low: number; high: number; position: 'above' | 'inside' | 'below' };
/** Bets won against the number the odds implied, and whether luck alone explains the ROI. No verdict under 30 bets. */
export function luckSummary(rows: Observation[]): { expected: number; wonAbove: number; luck: Luck | null } {
    const expected = rows.reduce((sum, row) => sum + row.fair, 0), wonAbove = rows.filter(row => row.won).length - expected;
    if (rows.length < LUCK_MINIMUM) return { expected, wonAbove, luck: null };
    const end = luckBand(rows).at(-1)!, low = 100 * end.low / rows.length, high = 100 * end.high / rows.length;
    const roi = 100 * rows.reduce((sum, row) => sum + row.profit, 0) / rows.length;
    return { expected, wonAbove, luck: { low, high, position: roi > high ? 'above' : roi < low ? 'below' : 'inside' } };
}
/** Team leaderboard rows overlap: only use this to aggregate a fixture portfolio. */
export function uniqueDrawPortfolio(rows: Observation[]) { const seen = new Set<string>(); return rows.filter(r => { if (seen.has(r.id))
    return false; seen.add(r.id); return true; }); }

/** What the club table is showing, as an address people can share. */
export type Sort = 'name' | 'roi' | 'won' | 'profit' | 'bets';
export type Ranking = { minimum: number; clubs: 'current' | 'all'; sort: Sort; up: boolean };
export type ClubView = { filters: Filters; ranking: Ranking; club: string | null };
export const RANKING: Ranking = { minimum: 30, clubs: 'current', sort: 'roi', up: false };
const season = /^\d{4}-\d{4}$/, seasons = new RegExp(`^(?:latest:[235]|${season.source.slice(1, -1)}|range:\\d{4}-\\d{4}:\\d{4}-\\d{4})$`);

export function clubViewToQuery({ filters: f, ranking: r, club }: ClubView) {
    const query = new URLSearchParams(), set = (key: string, value: string | number, normal: string | number) => { if (value !== normal) query.set(key, String(value)); };
    set('league', f.league, 'all'); set('bet', f.side, 'team'); set('role', f.role, 'all');
    set('season', f.season, 'all'); set('year', f.year, 'all'); set('venue', f.venue, 'all');
    if (f.min !== 1 || f.max !== Infinity) query.set('odds', `${f.min === 1 ? '' : f.min}~${f.max === Infinity ? '' : f.max}`);
    set('min', r.minimum, RANKING.minimum); set('clubs', r.clubs, 'current');
    if (r.sort !== 'roi' || r.up) query.set('sort', (r.up ? '-' : '') + r.sort);
    if (club) query.set('club', club);
    return query;
}
/** Links are typed and edited by people: anything unknown is ignored. Old Championship links still open that league. */
export function clubViewFromQuery(search: string): ClubView {
    const query = new URLSearchParams(search), pick = <T extends string>(key: string, allowed: readonly T[], normal: T) => allowed.includes(query.get(key) as T) ? query.get(key) as T : normal;
    const filters = { ...defaults, league: pick('league', ['all', ...Object.keys(leagues), ...Object.keys(secondLeagues)], query.get('scope') === 'covered' ? 'championship' : 'all'),
        side: pick('bet', ['team', 'draw', 'opponent'], 'team'), role: pick('role', ['all', 'favourite', 'underdog'], 'all'), venue: pick('venue', ['all', 'home', 'away'], 'all') };
    if (seasons.test(query.get('season') ?? '')) filters.season = query.get('season')!;
    else if (/^20\d\d$/.test(query.get('year') ?? '')) filters.year = query.get('year')!;
    const odds = query.get('odds')?.split('~');
    if (odds?.length === 2) {
        const min = odds[0] ? Number(odds[0]) : 1, max = odds[1] ? Number(odds[1]) : Infinity;
        if (min >= 1 && max >= min && !Number.isNaN(max)) Object.assign(filters, { min, max, upperExclusive: bands.some(b => b.min === min && b.max === max) });
    }
    const sort = query.get('sort') ?? '', key = sort.replace(/^-/, '') as Sort, minimum = Number(query.get('min') ?? RANKING.minimum);
    const known = ['name', 'roi', 'won', 'profit', 'bets'].includes(key), club = query.get('club');
    return { filters, ranking: { minimum: [0, 30, 100, 250].includes(minimum) ? minimum : RANKING.minimum, clubs: pick('clubs', ['current', 'all'], 'current'), sort: known ? key : 'roi', up: known && sort.startsWith('-') }, club: club && club.length <= 60 ? club : null };
}
