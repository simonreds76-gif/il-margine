import portraits from "../data/football-player-portraits.json";
import squads from "../data/football-squad-portraits.json";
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
  return player?.src ? { ...player, src: player.src } : null;
}
