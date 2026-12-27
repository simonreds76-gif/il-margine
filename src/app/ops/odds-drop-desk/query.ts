// The address of the desk's private route, shared by the page, which starts the
// first request early, and the desk, which must ask for exactly the same thing.
export const API = "/api/ops/odds-drop-desk";
export const listQuery = (sport: string, scope: "upcoming" | "all") => "?sport=" + sport + "&scope=" + scope;
export const sideQuery = (have?: number) => "?side=1" + (have ? "&have=" + have : "");
