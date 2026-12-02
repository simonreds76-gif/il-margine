import portraits from "../data/football-player-portraits.json";
import { correctFootballClubNames } from "./football-club-names";
import { foldNameText } from "./player-name-matching";

const key = (value: string) => foldNameText(value).toLowerCase().replace(/[^a-z0-9]/g, "");

/** Resolve editorial shorthand only within a verified club in this fixture. */
export function localFootballPortrait(name: string, clubs: string[]) {
  const player = key(name);
  const sides = new Set(clubs.map(club => key(correctFootballClubNames(club))));
  const matches = portraits.filter(row =>
    [row.name, ...row.aliases].some(alias => key(alias) === player) &&
    row.clubs.some(club => sides.has(key(club)))
  );
  return matches.length === 1 ? matches[0] : null;
}
