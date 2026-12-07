/** Football paper models on the admin monitor. A replaced model comes off the page; its saved record stays in the repository. */
export const retiredModelIds = ["team_shots_v4", "team_shots_opponent", "corners_v3"];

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
];

export function withoutRetired<T extends { id: string }>(rows: T[]): T[] {
  return rows.filter(row => !retiredModelIds.includes(row.id));
}
