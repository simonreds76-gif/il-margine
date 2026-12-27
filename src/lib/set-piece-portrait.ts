import { localFootballPortrait } from "@/lib/local-football-portrait";

/** The player's own photo: the saved file for his club, or the one kept under his player ID. The club badge is the last resort. */
export function setPiecePortrait(player: { id: string; name: string; photo?: string }, club: string, crest: string): string | null {
  return localFootballPortrait(player.name, [club])?.src ?? (player.photo ? `/api/img/player/${player.id}/96?v=${player.photo}` : crest || null);
}
