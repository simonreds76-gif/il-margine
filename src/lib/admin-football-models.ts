/** Paper models taken off the admin monitor. A replaced model comes off the page; its saved record stays in the repository. */
export const retiredModelIds = ["team_shots_v4", "team_shots_opponent", "corners_v3", "tennis_astrissimo",
  // Stopped by Simone on 30 December 2026, after Fable's review of every tennis model.
  "volume_200", "challenger", "spread_v1", "provisional_hard", "provisional_expansion", "grass_bo3", "clay_bo3", "tennis_hardcourt_scout", "scout-baseline", "scout-fable",
  "tennis_indoor_paper", "tennis_indoor_expansion", "most-df", "first-return", "slam-bo5", "props", "aces-v3", "aces-v4", "venue-aces", "astra"];
const retiredPrefixes = ["ace-compass-", "most-aces-", "atp-opponent-return-", "trend-", "challenger-qual-", "df-surface-"];

export const footballPaperModels = [
  {
    id: "team_shots_fable", name: "Shots Fable 5.2",
    status: "data/football-form/shots-fable-status.json", ledger: "data/football-form/shots-fable-shadow.csv",
    note: "Current team shots model, tracked from 7 December 2026. One 1u paper selection per team per match from 5% edge, at the best price among the bookmakers held. Zero real stake.",
  },
  {
    id: "corners_fable", name: "Corners Fable 5.2",
    status: "data/football-form/corners-fable-status.json", ledger: "data/football-form/corners-fable-shadow.csv",
    note: "Current corners model, tracked from 7 December 2026. One 1u paper selection per match from 5% expected return, at the best price among the bookmakers held. Zero real stake.",
  },
  {
    id: "gk_fable", name: "GK Saves Fable 5.2",
    status: "data/goalkeeper-saves/gk-saves-fable-status.json", ledger: "data/goalkeeper-saves/gk-saves-fable-shadow.csv",
    note: "Paper comparison beside GK Saves v1, tracked from 8 December 2026. In testing it was not better than v1 (inconclusive). One 1u paper selection per goalkeeper per match: overs priced 1.50 to 3.00, best edge from 5%, at the best price held. Void if the named goalkeeper does not start. Zero real stake.",
  },
];

/** The record on the bookmakers' main line and on the other lines, as two short texts; null when the report has no split or no selection yet. */
export function lineRoleSplit(prospective: unknown): [string, string] | null {
  const read = (value: unknown): Record<string, unknown> => value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
  const roles = read(prospective).line_roles;
  if (!roles || typeof roles !== "object" || Array.isArray(roles)) return null;
  const count = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : 0;
  const signed = (value: number, digits: number) => `${value > 0 ? "+" : ""}${value.toFixed(digits)}`;
  const text = (label: string, raw: unknown) => {
    const r = read(raw), signals = count(r.signals), settled = count(r.settled);
    const base = `${label}: ${signals} selection${signals === 1 ? "" : "s"}, ${settled} settled`;
    return settled > 0 && typeof r.roi === "number" && Number.isFinite(r.roi)
      ? `${base}, ${signed(count(r.pnl_units), 2)}u, ROI ${signed(r.roi * 100, 1)}%` : base;
  };
  const main = read(read(roles).main), other = read(read(roles).other);
  if (count(main.signals) + count(other.signals) === 0) return null;
  return [text("Main line", main), text("Other lines", other)];
}

export function withoutRetired<T extends { id: string }>(rows: T[]): T[] {
  return rows.filter(row => !retiredModelIds.includes(row.id) && !retiredPrefixes.some(prefix => row.id.startsWith(prefix)));
}
