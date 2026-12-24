/** Air Control: headed-shot chances and the size, duels and delivery behind them. Built hourly by the "Air Control" job. */
export type AirPlayer = {
  n: string; pos: 'GK' | 'CB' | 'FB' | 'M' | 'W' | 'ST'; cm: number | null; img: string | null;
  /** Chance of at least one headed shot, and of one on target. Null with too little history; absent for a keeper. */
  c?: number | null; on?: number | null;
  /** Headed shots per 90, matches used, aerial duels won and contested. */
  r?: number | null; m?: number; won?: number; met?: number;
  /** Latest first: date, opponent, minutes, headed shots, duels won, duels contested. */
  last?: [string, string, number, number, number | null, number | null][];
};
/** Distance from goal and width in % of the pitch, xG, outcome (g goal, s save, b block, p post, m miss), from a set piece, player. */
export type AirShot = [number, number, number, 'g' | 's' | 'b' | 'p' | 'm', 0 | 1, string];
export type AirSide = {
  club: string; shape: string; xh: number; games: number;
  head: number | null; allowed: number | null; corners: number | null; crosses: number | null; found: number | null; setpiece: number | null; duels: number | null;
  players: AirPlayer[]; mapped: number; shots: AirShot[]; faced: AirShot[];
};
export type AirMatch = { id: number; league: string; kickoff: string; status: 'confirmed' | 'expected' | 'last'; seen: string | null; sides: [AirSide, AirSide] };
/** average: corners, crosses, accurate crosses, headed shots, headed shots from corners and set pieces, per club and match. */
export type AirBoard = { schema: 2; checkedAt: string; through: string; average: number[]; matches: AirMatch[] };

export const AIR_CONTROL_URL = process.env.NEXT_PUBLIC_AIR_CONTROL_URL || 'https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/air-control/board.json';

const number = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const share = (v: unknown) => v === null || v === undefined || (number(v) && v >= 0 && v <= 1);
function sideOk(s: AirSide) {
  return !!s && typeof s.club === 'string' && number(s.xh) && Array.isArray(s.shots) && Array.isArray(s.faced) && Array.isArray(s.players) && s.players.length === 11
    && s.players.every(p => typeof p?.n === 'string' && share(p.c) && share(p.on) && (p.cm === null || number(p.cm)) && (p.last === undefined || Array.isArray(p.last)));
}
export function readAirBoard(data: unknown): AirBoard | null {
  const board = data as AirBoard;
  if (board?.schema !== 2 || !Array.isArray(board.matches) || !Array.isArray(board.average) || !Number.isFinite(Date.parse(board.checkedAt))) return null;
  return { ...board, matches: board.matches.filter(m => Number.isFinite(Date.parse(m?.kickoff)) && ['confirmed', 'expected', 'last'].includes(m.status) && Array.isArray(m.sides) && m.sides.length === 2 && m.sides.every(sideOk)) };
}
/** The job runs hourly. After three hours we say so instead of showing old line-ups as current. */
export const airStale = (board: AirBoard, now: number) => now - Date.parse(board.checkedAt) > 3 * 3600000;
export const upcomingAir = (board: AirBoard | null, now: number) => (board?.matches ?? []).filter(m => Date.parse(m.kickoff) > now);

export const outfield = (side: AirSide) => side.players.filter(p => p.pos !== 'GK');
export const byChance = (side: AirSide) => outfield(side).sort((a, b) => (b.c ?? -1) - (a.c ?? -1) || a.n.localeCompare(b.n));
export const percent = (value: number) => value < .01 ? '<1%' : `${Math.round(value * 100)}%`;
export const fairOdds = (value: number) => (1 / value).toFixed(1 / value >= 10 ? 1 : 2);

export type AirPick = { match: AirMatch; side: 0 | 1; player: AirPlayer };
/** The likeliest headers, each club counted once: its next match only. */
export function likeliest(matches: AirMatch[], limit: number): AirPick[] {
  const seen = new Set<string>(), picks: AirPick[] = [];
  for (const match of [...matches].sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff))) for (const side of [0, 1] as const) {
    const club = `${match.league}|${match.sides[side].club}`;
    if (seen.has(club)) continue;
    seen.add(club);
    for (const player of outfield(match.sides[side])) if (player.c) picks.push({ match, side, player });
  }
  return picks.sort((a, b) => b.player.c! - a.player.c!).slice(0, limit);
}

export function heights(side: AirSide) {
  const known = outfield(side).flatMap(p => p.cm === null ? [] : [p.cm]).sort((a, b) => b - a);
  const mean = (list: number[]) => list.length ? list.reduce((a, b) => a + b, 0) / list.length : null;
  return { known: known.length, mean: known.length >= 8 ? mean(known) : null, top: known.length >= 8 ? mean(known.slice(0, 3)) : null, tall: known.length >= 8 ? known.filter(h => h >= 185).length : null };
}

/** Faces on a height line without overlap: each takes the first row with room. */
export function heightLanes(players: AirPlayer[], gap: number) {
  const lanes: number[] = [];
  return players.filter(p => p.cm !== null).sort((a, b) => a.cm! - b.cm! || a.n.localeCompare(b.n)).map(player => {
    let lane = lanes.findIndex(last => player.cm! - last >= gap);
    if (lane < 0) lane = lanes.push(0) - 1;
    lanes[lane] = player.cm!;
    return { player, lane };
  });
}

/** Metres on the pitch with the goal at the top, seen by the player heading at it. */
export const pitchPoint = ([depth, width]: AirShot) => ({ x: (50 - width) * .68, y: depth * 1.05 });
