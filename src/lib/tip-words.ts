const markets: Record<string, string> = { ml: "To win the match" };
export const signedUnits = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)}u`;
export const tone = (value?: number | null) => !value ? undefined : value > 0 ? "up" : "down";

/** Who the tip is on, and the bet. Some older tips have the two the wrong way round. */
export function tipWords(tip: { player?: string | null; selection: string }) {
  const player = tip.player?.trim() || "", selection = tip.selection.trim();
  const line = (value: string) => /^(over|under) \d/i.test(value);
  if (!player) return { who: selection, bet: "" };
  if (line(player) && !line(selection)) return { who: selection, bet: player };
  return { who: player, bet: markets[selection.toLowerCase()] ?? selection };
}
