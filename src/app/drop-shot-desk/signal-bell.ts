import type { Move } from "./types";

/** A board move rings the desk bell when the implied probability rises by more than this. */
export const SIGNAL_POINTS = 4;

export type Signal = { key: string; tour: string; player: string; points: number; text: string };

const points = (m: Move) => (m.old > 0 && m.new > 0 ? 100 * (1 / m.new - 1 / m.old) : 0);
const odds = (n: number) => n.toFixed(3).replace(/0$/, "");

/**
 * Every move above the threshold, whatever its start time, limit or Telegram status.
 * Kept free of runtime imports so the browser bundle and the tests share it.
 */
export function bigMoves(rows: Move[]): Signal[] {
  return rows
    .filter(m => points(m) > SIGNAL_POINTS + 1e-9)
    .map(m => {
      const p = points(m);
      return {
        key: JSON.stringify([m.tour, m.league, m.player, m.opponent, m.start, m.market ?? "winner", m.after]),
        tour: m.tour, player: m.player, points: p,
        text: `${m.tour} · ${m.player} ${odds(m.old)} → ${odds(m.new)} (+${p.toFixed(1)} pp)`,
      };
    });
}

/** New signals since the last check. The first check only records what is already showing. */
export function freshSignals(list: Signal[], seen: Set<string>, firstCheck: boolean): Signal[] {
  const fresh = list.filter(s => !seen.has(s.key));
  for (const s of fresh) seen.add(s.key);
  return firstCheck ? [] : fresh;
}
