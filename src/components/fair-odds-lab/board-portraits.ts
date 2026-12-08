import clubFiles from "@/data/football-portrait-clubs.json";
import { foldNameText } from "@/lib/player-name-matching";
import { correctFootballClubNames } from "@/lib/football-club-names";
import type { DailyBoard } from "./daily-board-data";

export const savedFootballPhoto = (value?: string | null) =>
  /^\/players\/football\/[a-z0-9-]+-[a-f0-9]{12}\.webp$/.test(value ?? "");

const key = (s: string) => foldNameText(s).toLowerCase().replace(/[^a-z0-9]/g, "");
const files: Record<string, string> = clubFiles;
const loaded = new Map<string, Promise<Record<string, string>>>();

function clubPhotos(club: string) {
  const path = files[key(correctFootballClubNames(club))];
  if (!path) return {};
  const previous = loaded.get(path);
  if (previous) return previous;
  const pending = fetch(path, { signal: AbortSignal.timeout(4000) }).then(async response => {
    if (!response.ok) throw new Error("Club photos unavailable");
    return await response.json() as Record<string, string>;
  }).catch(() => {
    loaded.delete(path);
    return {};
  });
  loaded.set(path, pending);
  return pending;
}

/** Refreshes read one small static index per participating club and reuse it. */
export async function refreshedBoardPhotos(board: DailyBoard): Promise<DailyBoard> {
  const fixtures = await Promise.all(board.fixtures.map(async fixture => ({
    ...fixture,
    teams: await Promise.all(fixture.teams.map(async team => {
      const photos: Record<string, string> = await clubPhotos(team.name);
      return { ...team, players: team.players.map(player => {
        const file = photos[key(player.name)];
        const url = file && "/players/football/" + file;
        return savedFootballPhoto(url) ? { ...player, photoUrl: url } : player;
      }) };
    })),
  })));
  return { ...board, fixtures };
}
