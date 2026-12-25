// The Next config and post-build trace cleanup must agree on the identity map readers.
export const identityPack = "./data/identity/map.json.gz";

export const identityTraceIncludes = {
  "/admin/models": [identityPack],
  "/admin/player-props": [identityPack],
  "/api/admin/model-signals": [identityPack],
  "/api/admin/bets": [identityPack],
  "/": [identityPack],
  "/player-props": [identityPack],
  "/tips/*": [identityPack],
  "/betting-tips/*": [identityPack],
  "/api/public-record": [identityPack],
  "/api/tip-portrait/*": [identityPack],
  "/api/img/*/*/*": [identityPack],
  "/fair-odds-lab": [identityPack],
  "/model-monitor/corners": [identityPack],
  "/model-monitor/gk-saves": [identityPack],
  "/model-monitor/team-shots": [identityPack],
  "/model-monitor/goalscorer": [identityPack],
  "/model-monitor/goalscorer/lineups": [identityPack],
  "/football-atlas/clubs/*": [identityPack, "./src/data/football-research.json", "./src/data/football-research-cups.json"],
  "/fair-odds-lab/match/*": [identityPack, "./src/data/football-research.json", "./src/data/football-research-cups.json"],
};
