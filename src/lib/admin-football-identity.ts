import "server-only";

import { rowDate, text, type SignalRow } from "./admin-monitor-display";
import { signalCsv } from "./admin-signal-format";
import { imageFor, siteIdentities } from "./identity-images";

export type AdminFootballIdentity = { badge: string; review: boolean };

type FootballIdentityQuery = {
  player?: string;
  club?: string;
  clubs?: readonly string[];
  date?: string;
};

export function adminFootballIdentity(
  { player, club, clubs = [], date }: FootballIdentityQuery,
  map = siteIdentities(),
): AdminFootballIdentity {
  const lookupClub = (name: string) => map?.lookupPublic({ kind: "clubs", name })?.id;
  const recordedClub = club ? lookupClub(club) : undefined;
  const sides = clubs.map(lookupClub).filter((id): id is string => !!id);
  const completeFixture = sides.length === clubs.length && new Set(sides).size === sides.length;
  let badgeClub = recordedClub;
  let confirmed = Boolean(recordedClub);
  if (player) {
    const eligible = clubs.length ? sides : recordedClub ? [recordedClub] : [];
    const day = date?.slice(0, 10);
    const playerHit = completeFixture && map && day && eligible.length
      ? map.lookupFixturePlayer(player, day, eligible)
      : null;
    const matches = playerHit && map && day
      ? eligible.filter((id) => map.lookupFixturePlayer(player, day, [id])?.id === playerHit.id)
      : [];
    const matchedClub = matches.length === 1 ? matches[0] : undefined;
    confirmed = Boolean(matchedClub && (!club || recordedClub === matchedClub));
    if (confirmed) badgeClub = matchedClub;
  }
  const id = badgeClub ?? "";
  return {
    badge: imageFor({ kind: "club", id, size: 64 }, map?.image("clubs", id) ?? null).src,
    review: !confirmed,
  };
}

export function adminFootballRowIdentity(row: SignalRow) {
  const player = text(row.player || row.goalkeeper);
  const club = text(row.team || row.club);
  if (!player && !club) return null;
  const fixture = [text(row.home_team), text(row.away_team)];
  const match = text(row.match).split(/\s+(?:vs?\.?|[-–—])\s+/iu);
  const clubs = fixture.every(Boolean) ? fixture : match.length === 2 ? match : [];
  return adminFootballIdentity({ player, club, clubs, date: rowDate(row) });
}

export function adminFootballSignalIdentities(file: string, content: string) {
  if (!/^data\/(football-form|goalkeeper-saves|goalscorer)\//.test(file)) return undefined;
  let rows: unknown;
  try {
    const saved = file.endsWith(".csv") ? signalCsv(content) : JSON.parse(content);
    rows = Array.isArray(saved) ? saved : saved?.selections;
  } catch {
    return undefined; // The existing viewer handles malformed source records.
  }
  if (!Array.isArray(rows)) return undefined;
  return rows.map((row) => row && typeof row === "object" ? adminFootballRowIdentity(row) : null);
}
