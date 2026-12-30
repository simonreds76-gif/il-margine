type TournamentRow = {league: string; start: string; tour: string; displayLeague?: string; tournamentCity?: string};

export type TournamentLabels = {
  observed: string;
  labels: Record<string, {fixture: string; start: string; league: string; city?: string}>;
};

const LABEL_GRACE_MS = 20 * 60 * 1000;

export function deskTournament(
  packet: TournamentLabels | null,
  observed: string,
  eventId: string,
  fixture: string,
  start: string,
): {displayLeague?: string; tournamentCity?: string} {
  // Labels are written about a minute after each scan, so the previous scan's labels
  // still apply until then. Identity and start must match exactly either way.
  const age = Date.parse(observed) - Date.parse(packet?.observed ?? "");
  const label = age >= 0 && age <= LABEL_GRACE_MS ? packet?.labels?.[eventId] : undefined;
  if (!label || label.fixture !== fixture || Date.parse(label.start) !== Date.parse(start)
      || typeof label.league !== "string" || !label.league.trim()) return {};
  const city = typeof label.city === "string" ? stripEdition(label.city.trim()) : "";
  const host = hostOf(label.league);
  const displayLeague = city && stripEdition(host) === city && label.league.endsWith(host)
    ? label.league.slice(0, -host.length) + city
    : label.league;
  return { displayLeague, ...(city ? { tournamentCity: city } : {}) };
}

const stripEdition = (name: string) => name.replace(/\s+\d+$/, "");

export function tournamentLeague(row: TournamentRow) {
  return row.displayLeague || row.league;
}

/** The tournament part of an original league string, without circuit or round. */
export function hostOf(league: string) {
  return league.replace(/^(?:ATP(?:\s+Challenger)?|WTA(?:\s+125k?)?|ITF\s+(?:Men|Women))\s+/i, "").split(" - ")[0].trim() || league;
}

export function tournamentHost(row: TournamentRow) {
  return row.tournamentCity || hostOf(tournamentLeague(row));
}

const ukDay = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit",
});

export function tournamentDay(start: string) {
  const parsed = Date.parse(start);
  if (!Number.isFinite(parsed)) return "";
  const parts = Object.fromEntries(ukDay.formatToParts(parsed).map(({type, value}) => [type, value]));
  return [parts.year, parts.month, parts.day].join("-");
}

export function tournamentKey(row: TournamentRow) {
  return [row.tour, tournamentLeague(row), tournamentHost(row), tournamentDay(row.start)].join("|");
}
