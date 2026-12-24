/** Best UK match odds for upcoming fixtures. Built every 15 minutes by the "Match odds board" job. */
export type OddsOffer = { odds: number; book: string };
export type MatchOdds = {
  league: string; home: string; away: string; kickoff: string; readAt: string; books: number;
  /** Home, draw, away: the best three offers, best first. */
  top: OddsOffer[][];
  /** Win chances with the bookmaker margin removed. */
  chance: number[];
  /** Market move since opening in %, same source at both ends. Negative = shortened. */
  move: number[] | null;
};
export type MatchOddsBoard = { schema: 1; checkedAt: string; matches: MatchOdds[] };

export const MATCH_ODDS_URL = process.env.NEXT_PUBLIC_MATCH_ODDS_URL || 'https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/match-odds/football.json';
export const matchOddsKey = (league: string, home: string, away: string) => `${league}|${home}|${away}`;

const HOUR = 3600000;
/** Same limits as the job: odds are reread more often as kick-off nears. */
export const allowedAge = (untilKickoff: number) => untilKickoff > 24 * HOUR ? 8 * HOUR : untilKickoff > 3 * HOUR ? 3 * HOUR : HOUR;

const number = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
function valid(m: MatchOdds) {
  return !!m && [m.league, m.home, m.away].every(v => typeof v === 'string' && v) && Number.isFinite(Date.parse(m.kickoff)) && Number.isFinite(Date.parse(m.readAt))
    && Array.isArray(m.top) && m.top.length === 3 && m.top.every(side => Array.isArray(side) && side.length > 0 && side.every(o => number(o?.odds) && o.odds > 1 && typeof o.book === 'string'))
    && Array.isArray(m.chance) && m.chance.length === 3 && m.chance.every(number)
    && (m.move === null || (Array.isArray(m.move) && m.move.length === 3 && m.move.every(number)));
}
export function readMatchOdds(data: unknown): MatchOddsBoard | null {
  const board = data as MatchOddsBoard;
  if (board?.schema !== 1 || !Array.isArray(board.matches) || !Number.isFinite(Date.parse(board.checkedAt))) return null;
  return { ...board, matches: board.matches.filter(valid) };
}
/** Odds we may show for this fixture now: right kick-off, not started, not old. Otherwise nothing. */
export function currentOdds(board: MatchOddsBoard | null, fixture: { league: string; home: string; away: string; kickoff: string }, now: number): MatchOdds | null {
  const found = board?.matches.find(m => m.league === fixture.league && m.home === fixture.home && m.away === fixture.away);
  if (!found) return null;
  const kickoff = Date.parse(found.kickoff);
  if (kickoff <= now || Math.abs(kickoff - Date.parse(fixture.kickoff)) > 36 * HOUR) return null;
  return now - Date.parse(found.readAt) <= allowedAge(kickoff - now) ? found : null;
}
/** Below this a move is noise, not news. */
export const MOVE_MINIMUM = 1.5;
export const moveOf = (odds: MatchOdds, side: number) => {
  const value = odds.move?.[side] ?? 0;
  return Math.abs(value) < MOVE_MINIMUM ? 0 : value;
};
export const biggestMove = (odds: MatchOdds | null) => odds?.move ? Math.max(...odds.move.map(Math.abs)) : -1;
/** Three whole percentages that add up to 100. */
export function wholeChances(chance: number[]) {
  const raw = chance.map(c => c * 100), whole = raw.map(Math.floor);
  const order = raw.map((v, i) => [v - whole[i], i]).sort((a, b) => b[0] - a[0]);
  for (let left = 100 - whole.reduce((a, b) => a + b, 0), i = 0; left > 0; left--, i++) whole[order[i % 3][1]]++;
  return whole;
}
