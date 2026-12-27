import portraits from "../data/football-player-portraits.json";
import squads from "../data/football-squad-portraits.json";
import byId from "../data/football-photo-index.json";
import { correctFootballClubNames } from "./football-club-names";
import { foldNameText } from "./player-name-matching";

const key = (value: string) => foldNameText(value).toLowerCase().replace(/[^a-z0-9]/g, "");

type Portrait = { name: string; clubs: string[]; src: string | null };
type Squad = { clubs: string[]; players: { name: string; aliases: string[]; file?: string }[] };
const names = new Map<string, Portrait[]>();

function register(row: Portrait, aliases: string[]) {
  for (const alias of new Set([row.name, ...aliases].map(key).filter(Boolean))) {
    const rows = names.get(alias);
    if (rows) rows.push(row);
    else names.set(alias, [row]);
  }
}

for (const team of squads as Squad[]) {
  for (const player of team.players) {
    register({ name: player.name, clubs: team.clubs, src: player.file ? "/players/football/" + player.file : null }, player.aliases);
  }
}
// Retain previously saved portraits and their editorial spellings, including
// players whose club is outside this season's competition roster.
for (const row of portraits) register(row, row.aliases);

/** Both sides participate in disambiguation, including players without a photo. */
export function localFootballPlayer(name: string, clubs: string[]) {
  const candidates = names.get(key(name));
  if (!candidates) return null;
  const sides = new Set(clubs.map(club => key(correctFootballClubNames(club))));
  const matches = candidates.filter(row => row.clubs.some(club => sides.has(key(club))));
  const first = matches[0];
  if (!first || matches.some(other => other.src !== first.src || key(other.name) !== key(first.name))) return null;
  return { name: first.name, clubs: first.clubs, src: first.src };
}

export function localFootballPortrait(name: string, clubs: string[]) {
  const player = localFootballPlayer(name, clubs);
  if (player?.src) return { ...player, src: player.src };
  const src = photoByPlayerId(name, clubs);
  return src ? { name: player?.name ?? name, clubs: player?.clubs ?? clubs, src } : null;
}

/** The photo kept under the player's own ID, found by any spelling the player map holds for him at that club. */
function photoByPlayerId(name: string, clubs: string[]) {
  const index = byId as { clubs: Record<string, string>; players: Record<string, Record<string, string>> };
  const found = new Set(clubs.map(club => index.clubs[key(correctFootballClubNames(club))]).flatMap(club => index.players[club]?.[key(name)] ?? []));
  if (found.size !== 1) return null;
  const [id, version] = [...found][0].split("/");
  return `/api/img/player/${id}/96?v=${version}`;
}
