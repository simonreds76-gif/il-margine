import { footballArtwork } from "./football-identity-artwork";
import { localFootballPortrait } from "./local-football-portrait";
import { savedFootballPhoto } from "../components/fair-odds-lab/board-portraits";

export function labPlayerPortrait(name: string, club: string, kickoff: string, league: string, fallback?: string | null) {
  return footballArtwork({ kind: "player", name, clubs: [club], date: kickoff, league, size: 96 }) ??
    localFootballPortrait(name, [club])?.src ?? (savedFootballPhoto(fallback) ? fallback! : null);
}
